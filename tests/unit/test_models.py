"""Unit tests for models.py ProjectPlan validation."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.models import PlanValidationError, validate_project_plan


def _sample_plan_dict() -> dict:
    return {
        "schema_version": 1,
        "project_name": "synthwave-sketch",
        "bpm": 118.0,
        "time_signature": [4, 4],
        "key": "A",
        "mode": "minor",
        "sample_rate": 48000,
        "template": "minimal.logicx",
        "markers": [
            {"bar": 1, "name": "Intro"},
            {"bar": 5, "name": "Drop"},
        ],
        "stacks": [
            {
                "name": "Rhythm Section",
                "kind": "summing",
                "color": "orange",
                "category": "DRUMS",
                "track_ids": ["drums", "bass"],
            }
        ],
        "tracks": [
            {
                "id": "drums",
                "name": "Drums - 808",
                "category": "DRUMS",
                "kind": "software_instrument",
                "midi_channel": 10,
                "color": "orange",
                "icon": "drums",
                "plugin": {"query": "Surge XT", "type": "aumu", "preset_name": "Untitled"},
                "pattern": {
                    "bars": 4,
                    "drum_grid": {
                        "steps_per_bar": 16,
                        "hits": {"36": "x...x...x...x..."},
                    },
                },
            },
            {
                "id": "bass",
                "name": "Bass - Sub",
                "category": "BASS",
                "kind": "software_instrument",
                "midi_channel": 1,
                "color": "blue",
                "icon": "bass",
                "pattern": {"bars": 4},
            },
        ],
    }


class TestModels(unittest.TestCase):
    def test_valid_plan_round_trip(self) -> None:
        raw = _sample_plan_dict()
        plan = validate_project_plan(raw)
        self.assertEqual(plan.project_name, "synthwave-sketch")
        self.assertEqual(plan.bpm, 118.0)
        self.assertEqual(plan.time_signature, (4, 4))
        self.assertEqual(len(plan.tracks), 2)
        self.assertEqual(len(plan.stacks), 1)
        d = plan.to_dict()
        self.assertEqual(d["schema_version"], 1)
        self.assertEqual(d["time_signature"], [4, 4])

    def test_invalid_schema_version(self) -> None:
        for bad_sv in (2, True, False, "1"):
            raw = _sample_plan_dict()
            raw["schema_version"] = bad_sv
            with self.assertRaises(PlanValidationError):
                validate_project_plan(raw)

    def test_bool_color_icon_and_dot_project_name_rejected(self) -> None:
        raw = _sample_plan_dict()
        raw["project_name"] = "."
        with self.assertRaises(PlanValidationError):
            validate_project_plan(raw)
        raw = _sample_plan_dict()
        raw["tracks"][0]["color"] = True
        raw["tracks"][0]["icon"] = False
        with self.assertRaises(PlanValidationError) as ctx:
            validate_project_plan(raw)
        self.assertGreaterEqual(len(ctx.exception.errors), 2)

    def test_duplicate_track_ids_rejected(self) -> None:
        raw = _sample_plan_dict()
        raw["tracks"][1]["id"] = "drums"
        with self.assertRaises(PlanValidationError) as ctx:
            validate_project_plan(raw)
        self.assertTrue(any("duplicate" in e for e in ctx.exception.errors))

    def test_unknown_stack_track_id_rejected(self) -> None:
        raw = _sample_plan_dict()
        raw["stacks"][0]["track_ids"].append("missing")
        with self.assertRaises(PlanValidationError) as ctx:
            validate_project_plan(raw)
        self.assertTrue(any("missing" in e for e in ctx.exception.errors))

    def test_bad_midi_channel_and_time_sig(self) -> None:
        raw = _sample_plan_dict()
        raw["time_signature"] = [3, 3]
        raw["tracks"][0]["midi_channel"] = 17
        with self.assertRaises(PlanValidationError) as ctx:
            validate_project_plan(raw)
        self.assertGreaterEqual(len(ctx.exception.errors), 2)

    def test_path_traversal_in_project_name_rejected(self) -> None:
        for bad in ("../escape", "a/b", "a\\b", "bad\x00name", "bad\nname"):
            raw = _sample_plan_dict()
            raw["project_name"] = bad
            with self.assertRaises(PlanValidationError, msg=f"expected rejection for {bad!r}"):
                validate_project_plan(raw)

    def test_path_traversal_in_track_id_rejected(self) -> None:
        for bad in ("../escape", "a/b", "a\\b", ".", "id\x00x", "id\rx"):
            raw = _sample_plan_dict()
            raw["tracks"][0]["id"] = bad
            with self.assertRaises(PlanValidationError, msg=f"expected rejection for {bad!r}"):
                validate_project_plan(raw)

    def test_build_ax_plan_emits_audio_create_and_aufx_inserts(self) -> None:
        from logic_pro_agent.driver import build_ax_plan
        from logic_pro_agent.organization import build_organization_manifest

        raw = {
            "schema_version": 1,
            "project_name": "fx-plan",
            "template": "minimal.logicx",
            "tracks": [
                {
                    "id": "vox",
                    "name": "Lead Vox",
                    "category": "VOCAL",
                    "kind": "audio",
                    "plugin": {
                        "query": "",
                        "type": "aufx",
                        "inserts": [{"query": "AUDynamicsProcessor", "type": "aufx"}],
                    },
                }
            ],
        }
        plan = validate_project_plan(raw)
        org = build_organization_manifest(plan)
        resolutions = [
            {
                "track_id": "vox",
                "resolved": False,
                "inserts": [
                    {
                        "slot_index": 0,
                        "resolved": True,
                        "selected": {
                            "name": "Apple: AUDynamicsProcessor",
                            "plugin_name": "AUDynamicsProcessor",
                            "manufacturer_name": "Apple",
                            "type": "aufx",
                            "subtype": "dcmp",
                            "manufacturer": "appl",
                        },
                    }
                ],
            }
        ]
        ax_plan = build_ax_plan(
            plan,
            logicx_path="/tmp/fx-plan.logicx",
            midi_path="/tmp/fx-plan.mid",
            organization=org,
            plugin_resolutions=resolutions,
            preset_paths={"vox__fx0": "/tmp/dyn.aupreset"},
        )
        actions = [s["action"] for s in ax_plan["steps"]]
        self.assertNotIn("import_midi", actions)
        self.assertIn("create_tracks", actions)
        fx_steps = [s for s in ax_plan["steps"] if s["action"] == "load_patch"]
        self.assertEqual(len(fx_steps), 1)
        self.assertEqual(fx_steps[0]["au_type"], "aufx")
        self.assertEqual(fx_steps[0]["slot_index"], 0)
        self.assertEqual(fx_steps[0]["aupreset_path"], "/tmp/dyn.aupreset")


if __name__ == "__main__":
    unittest.main()
