"""Unit tests for organization.py (96-color map, naming, icons, Track Stacks)."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.models import validate_project_plan
from logic_pro_agent.organization import (
    LOGIC_96_COLORS,
    build_organization_manifest,
    format_track_name,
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


if __name__ == "__main__":
    unittest.main()
