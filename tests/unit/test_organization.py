"""Unit tests for organization.py (96-color map, naming, icons, Track Stacks)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.models import validate_project_plan
from logic_pro_agent.organization import (
    CATEGORY_DEFAULTS,
    CATEGORY_ORDER,
    LOGIC_96_COLORS,
    build_organization_manifest,
    category_rank,
    format_track_name,
    organization_warnings,
    resolve_color_index,
    resolve_icon,
    validate_organization,
)


class TestOrganization(unittest.TestCase):
    def test_96_color_palette_integrity(self) -> None:
        self.assertEqual(len(LOGIC_96_COLORS), 96)
        self.assertEqual([c["index"] for c in LOGIC_96_COLORS], list(range(96)))
        orange = resolve_color_index("orange")
        self.assertEqual(orange["shade"], "standard")
        self.assertTrue(orange["hex"].startswith("#"))
        dark_blue = resolve_color_index("dark_blue")
        self.assertEqual(dark_blue["row"], 0)
        by_idx = resolve_color_index(71)
        self.assertEqual(by_idx["index"], 71)
        by_hex = resolve_color_index("#E53030")
        self.assertIn(by_hex["index"], range(96))
        with self.assertRaises(ValueError):
            resolve_color_index(96)
        with self.assertRaises(ValueError):
            resolve_color_index("not_a_real_color")

    def test_icon_and_naming(self) -> None:
        plan = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "org-test",
                "tracks": [
                    {"id": "d", "name": "808 Kit", "category": "DRUMS", "icon": "drums"},
                    {"id": "b", "name": "[BS] Sub", "category": "BASS", "icon": 214},
                ],
            }
        )
        self.assertEqual(format_track_name(plan.tracks[0]), "[DR] 808 Kit")
        self.assertEqual(format_track_name(plan.tracks[1]), "[BS] Sub")
        self.assertEqual(format_track_name(plan.tracks[0], include_prefix=False), "808 Kit")
        self.assertEqual(resolve_icon("drums")["suggested_id"], 236)
        self.assertEqual(resolve_icon(214)["suggested_id"], 214)

    def test_stack_validation_detects_non_contiguous_and_duplicates(self) -> None:
        plan = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "stack-err",
                "stacks": [
                    {"name": "A", "kind": "summing", "track_ids": ["t1", "t3"]},
                    {"name": "B", "kind": "folder", "track_ids": ["t1"]},
                ],
                "tracks": [
                    {"id": "t1", "name": "T1"},
                    {"id": "t2", "name": "T2"},
                    {"id": "t3", "name": "T3"},
                ],
            }
        )
        errs = validate_organization(plan)
        self.assertTrue(any("contiguous" in e for e in errs))
        self.assertTrue(any("multiple stacks" in e for e in errs))

        manifest = build_organization_manifest(plan)
        self.assertEqual(manifest["palette_size"], 96)
        self.assertEqual(len(manifest["stacks"]), 2)
        self.assertEqual(manifest["stacks"][0]["direct_key_command_id"], "KCE_382_CreateSumStack")
        self.assertEqual(manifest["stacks"][1]["direct_key_command_id"], "KCE_381_CreateFoldStack")

    def test_category_order_completeness_and_rank(self) -> None:
        self.assertEqual(len(CATEGORY_ORDER), len(set(CATEGORY_ORDER)))
        self.assertEqual(set(CATEGORY_ORDER), set(CATEGORY_DEFAULTS.keys()))
        expected = (
            "DRUMS", "PERC", "BASS", "KEYS", "PIANO", "SYNTH", "PAD", "LEAD",
            "ARP", "GUITAR", "STRINGS", "BRASS", "WOODWIND", "VOCAL", "AUDIO",
            "MIDI", "FX", "BUS", "AUX", "MIX", "REFERENCE", "MASTER",
        )
        self.assertEqual(CATEGORY_ORDER, expected)
        self.assertEqual([category_rank(c) for c in CATEGORY_ORDER], list(range(len(CATEGORY_ORDER))))
        self.assertEqual(category_rank("drums"), 0)
        self.assertEqual(category_rank("  reference "), CATEGORY_ORDER.index("REFERENCE"))
        self.assertEqual(category_rank("UNKNOWN"), len(CATEGORY_ORDER))
        self.assertEqual(category_rank("custom_bus"), len(CATEGORY_ORDER))

    def test_reference_category_defaults_and_formatting(self) -> None:
        ref = CATEGORY_DEFAULTS["REFERENCE"]
        self.assertEqual(ref["prefix"], "REF")
        self.assertEqual(ref["icon"], "reference")
        ref_color = resolve_color_index(None, "REFERENCE")
        other_neutral_indices = {
            resolve_color_index(None, cat)["index"]
            for cat in ("BUS", "AUX", "MIX", "MASTER")
        }
        self.assertNotIn(ref_color["index"], other_neutral_indices)
        ref_icon = resolve_icon(None, "REFERENCE")
        self.assertEqual(ref_icon["key"], "reference")
        self.assertEqual(ref_icon["suggested_id"], 356)

        plan = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "ref-test",
                "tracks": [
                    {"id": "r1", "name": "Commercial Ref", "category": "REFERENCE", "kind": "audio"},
                    {"id": "r2", "name": "[REF] Mix Check", "category": "REFERENCE", "kind": "audio"},
                ],
            }
        )
        self.assertEqual(format_track_name(plan.tracks[0]), "[REF] Commercial Ref")
        self.assertEqual(format_track_name(plan.tracks[1]), "[REF] Mix Check")
        self.assertEqual(validate_organization(plan), [])

    def test_organization_warnings_hybrid_summing_stacks(self) -> None:
        hybrid_sw = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "hybrid-sw",
                "stacks": [
                    {"name": "Hybrid Bus", "kind": "summing", "track_ids": ["a1", "s1"]},
                ],
                "tracks": [
                    {"id": "a1", "name": "Guitar DI", "category": "GUITAR", "kind": "audio"},
                    {"id": "s1", "name": "Synth Lead", "category": "LEAD", "kind": "software_instrument"},
                ],
            }
        )
        self.assertEqual(validate_organization(hybrid_sw), [])
        warns_sw = organization_warnings(hybrid_sw)
        self.assertEqual(len(warns_sw), 1)
        self.assertIn("Hybrid Bus", warns_sw[0])
        self.assertIn("a1", warns_sw[0])
        self.assertIn("s1", warns_sw[0])
        manifest_sw = build_organization_manifest(hybrid_sw)
        self.assertEqual(manifest_sw["validation_errors"], [])
        self.assertEqual(manifest_sw["validation_warnings"], warns_sw)

        hybrid_ext = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "hybrid-ext",
                "stacks": [
                    {"name": "Ext Bus", "kind": "summing", "track_ids": ["a1", "m1"]},
                ],
                "tracks": [
                    {"id": "a1", "name": "HW Return", "category": "AUDIO", "kind": "audio"},
                    {"id": "m1", "name": "HW Synth", "category": "MIDI", "kind": "external_midi"},
                ],
            }
        )
        self.assertEqual(validate_organization(hybrid_ext), [])
        self.assertEqual(len(organization_warnings(hybrid_ext)), 1)

        safe_plans = [
            validate_project_plan(
                {
                    "schema_version": 1,
                    "project_name": "pure-sw",
                    "stacks": [{"name": "Keys", "kind": "summing", "track_ids": ["k1", "k2"]}],
                    "tracks": [
                        {"id": "k1", "name": "EP", "kind": "software_instrument"},
                        {"id": "k2", "name": "Pad", "kind": "software_instrument"},
                    ],
                }
            ),
            validate_project_plan(
                {
                    "schema_version": 1,
                    "project_name": "pure-audio",
                    "stacks": [{"name": "Vox", "kind": "summing", "track_ids": ["v1", "v2"]}],
                    "tracks": [
                        {"id": "v1", "name": "Lead", "kind": "audio"},
                        {"id": "v2", "name": "Double", "kind": "audio"},
                    ],
                }
            ),
            validate_project_plan(
                {
                    "schema_version": 1,
                    "project_name": "hybrid-folder",
                    "stacks": [{"name": "All", "kind": "folder", "track_ids": ["a1", "s1"]}],
                    "tracks": [
                        {"id": "a1", "name": "DI", "kind": "audio"},
                        {"id": "s1", "name": "Bass", "kind": "software_instrument"},
                    ],
                }
            ),
        ]
        for p in safe_plans:
            self.assertEqual(organization_warnings(p), [], p.project_name)


if __name__ == "__main__":
    unittest.main()
