"""Headless verification tests for Swift bridges and AppleScript lifecycle helper."""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build-swift.sh"
AU_INSPECTOR = REPO_ROOT / "build" / "au-inspector"
LOGIC_AX = REPO_ROOT / "build" / "logic-ax"
LOGIC_OPEN_AS = REPO_ROOT / "scripts" / "logic-open.applescript"

REQUIRED_UNIT_KEYS = {
    "type",
    "subtype",
    "manufacturer",
    "type_code",
    "subtype_code",
    "manufacturer_code",
    "name",
    "manufacturer_name",
    "plugin_name",
    "version",
    "is_v3",
    "sandbox_safe",
}


class SwiftToolsTestCase(unittest.TestCase):
    """Builds Swift binaries once and validates CLI/JSON contracts."""

    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            [str(BUILD_SCRIPT)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0:
            raise AssertionError(
                f"build-swift.sh failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
            )
        assert AU_INSPECTOR.is_file() and os.access(AU_INSPECTOR, os.X_OK)
        assert LOGIC_AX.is_file() and os.access(LOGIC_AX, os.X_OK)

        list_proc = subprocess.run(
            [str(AU_INSPECTOR), "list"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        cls.au_list = json.loads(list_proc.stdout)
        cls.au_triples = {
            (u["type"], u["subtype"], u["manufacturer"])
            for u in cls.au_list["units"]
        }

    def _run(self, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def test_au_inspector_list_schema_and_counts(self) -> None:
        data = self.au_list
        self.assertIsInstance(data.get("count"), int)
        self.assertIsInstance(data.get("units"), list)
        self.assertEqual(data["count"], len(data["units"]))
        self.assertGreater(data["count"], 0)
        for unit in data["units"]:
            self.assertTrue(REQUIRED_UNIT_KEYS.issubset(unit.keys()), f"Missing keys in {unit}")
            self.assertEqual(len(unit["type"]), 4)
            self.assertEqual(len(unit["subtype"]), 4)
            self.assertEqual(len(unit["manufacturer"]), 4)

    def test_au_inspector_list_type_filters_partition_total(self) -> None:
        total = 0
        for au_type in ("aumu", "aufx", "aumf", "aumi"):
            proc = self._run([str(AU_INSPECTOR), "list", "--type", au_type])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["count"], len(payload["units"]))
            for unit in payload["units"]:
                self.assertEqual(unit["type"], au_type)
            total += payload["count"]
        self.assertEqual(total, self.au_list["count"])

    def test_au_inspector_list_invalid_type_fails(self) -> None:
        proc = self._run([str(AU_INSPECTOR), "list", "--type", "vst3"])
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertIn("error", payload)

    def test_au_inspector_inspect_apple_dynamics_processor(self) -> None:
        triple = ("aufx", "dcmp", "appl")
        if triple not in self.au_triples:
            self.skipTest("AUDynamicsProcessor not available on host")
        proc = self._run([
            str(AU_INSPECTOR),
            "inspect",
            "--type", triple[0],
            "--subtype", triple[1],
            "--manufacturer", triple[2],
        ])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIsNone(payload["error"])
        self.assertEqual(payload["unit"]["subtype"], "dcmp")
        self.assertGreater(len(payload["factory_presets"]), 0)
        self.assertGreater(len(payload["parameters"]), 0)
        for p in payload["parameters"]:
            self.assertIn("id", p)
            self.assertIn("name", p)
            self.assertIn("min", p)
            self.assertIn("max", p)
            self.assertIn("default", p)
            self.assertIn("unit", p)

    def test_au_inspector_inspect_open_source_aus_if_installed(self) -> None:
        candidates = [
            ("aumu", "Dexd", "DGSB"),  # Dexed
            ("aumu", "SgXT", "VmbA"),  # Surge XT
        ]
        found_any = False
        for au_type, sub, mfr in candidates:
            if (au_type, sub, mfr) not in self.au_triples:
                continue
            found_any = True
            proc = self._run([
                str(AU_INSPECTOR),
                "inspect",
                "--type", au_type,
                "--subtype", sub,
                "--manufacturer", mfr,
            ], timeout=45)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIsNone(payload["error"])
            self.assertGreater(len(payload["parameters"]), 0)
        if not found_any:
            self.skipTest("Neither Dexed nor Surge XT installed")

    def test_au_inspector_inspect_missing_au_returns_error_json(self) -> None:
        proc = self._run([
            str(AU_INSPECTOR),
            "inspect",
            "--type", "aumu",
            "--subtype", "ZZZZ",
            "--manufacturer", "NOPE",
        ])
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertIsNotNone(payload.get("error"))

    def test_au_inspector_export_preset_and_plutil_lint(self) -> None:
        targets = [
            ("aufx", "dcmp", "appl", "AUDynamicsProcessor", 0),
            ("aumu", "Dexd", "DGSB", "Dexed", 0),
            ("aumu", "SgXT", "VmbA", "SurgeXT", 0),
        ]
        exported = 0
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            for au_type, sub, mfr, label, preset_num in targets:
                if (au_type, sub, mfr) not in self.au_triples:
                    continue
                out_file = tmp_path / f"{label}.aupreset"
                proc = self._run([
                    str(AU_INSPECTOR),
                    "export-preset",
                    "--type", au_type,
                    "--subtype", sub,
                    "--manufacturer", mfr,
                    "--preset-number", str(preset_num),
                    "--name", f"{label} Test",
                    "--out", str(out_file),
                ], timeout=45)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                result = json.loads(proc.stdout)
                self.assertTrue(result["ok"])
                self.assertTrue(out_file.is_file())
                self.assertGreater(result["bytes"], 0)
                self.assertEqual(out_file.stat().st_size, result["bytes"])

                lint = self._run(["/usr/bin/plutil", "-lint", str(out_file)])
                self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
                self.assertIn("OK", lint.stdout)

                with out_file.open("rb") as fh:
                    plist = plistlib.load(fh)
                for key in ("type", "subtype", "manufacturer", "version", "name", "data"):
                    self.assertIn(key, plist, f"Missing '{key}' in {label}.aupreset")
                self.assertEqual(plist["name"], f"{label} Test")
                exported += 1
        self.assertGreater(exported, 0, "Expected at least one AU preset export test")

    def test_logic_ax_check_permissions_contract(self) -> None:
        proc = self._run([str(LOGIC_AX), "--check-permissions"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        for key in (
            "accessibility_trusted",
            "post_event_access",
            "logic_running",
            "logic_pid",
            "logic_bundle_id",
            "logic_version",
            "remediation",
        ):
            self.assertIn(key, payload)
        self.assertIsInstance(payload["accessibility_trusted"], bool)
        self.assertIsInstance(payload["post_event_access"], bool)
        self.assertIsInstance(payload["logic_running"], bool)
        self.assertEqual(payload["logic_bundle_id"], "com.apple.logic10")

    def test_logic_ax_dry_run_valid_and_invalid_plans(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            plan_path = Path(tmpdir) / "ax_plan.json"
            plan = {
                "steps": [
                    {"action": "activate"},
                    {"action": "create_tracks", "count": 2, "kind": "software_instrument"},
                    {"action": "import_midi", "path": "/tmp/demo.mid"},
                    {"action": "select_track", "name": "Bass - Sub", "track_index": 1},
                    {"action": "load_patch", "au_type": "logic_builtin", "menu_path": ["Drum Machine Designer"]},
                    {"action": "goto_bar", "bar": 5},
                    {"action": "split_at_playhead"},
                    {"action": "rename_track", "name": "Bass - Sub"},
                    {"action": "color_track", "color": "blue"},
                    {"action": "create_track_stack", "kind": "summing"},
                    {"action": "save_project", "title_contains": "demo"},
                    {"action": "close_project", "title_contains": "demo", "discard_changes": True, "timeout_ms": 5000},
                ]
            }
            plan_path.write_text(json.dumps(plan), encoding="utf-8")

            proc = self._run([str(LOGIC_AX), "--dry-run", "--plan", str(plan_path)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["step_count"], len(plan["steps"]))
            self.assertEqual(len(payload["steps"]), len(plan["steps"]))

            bad_path = Path(tmpdir) / "bad_plan.json"
            bad_path.write_text(json.dumps({"steps": [{"action": "bogus"}]}), encoding="utf-8")
            bad_proc = self._run([str(LOGIC_AX), "--dry-run", "--plan", str(bad_path)])
            self.assertNotEqual(bad_proc.returncode, 0)
            bad_payload = json.loads(bad_proc.stdout)
            self.assertIn("error", bad_payload)

    def test_logic_ax_tcc_gate_when_untrusted(self) -> None:
        perm = json.loads(self._run([str(LOGIC_AX), "--check-permissions"]).stdout)
        if perm["accessibility_trusted"]:
            self.skipTest("Accessibility is granted; untrusted exit-2 gate not exercised here")

        inspect_proc = self._run([str(LOGIC_AX), "--inspect-ui"])
        self.assertEqual(inspect_proc.returncode, 2, inspect_proc.stdout + inspect_proc.stderr)
        inspect_json = json.loads(inspect_proc.stdout)
        self.assertEqual(inspect_json["error"], "accessibility_not_trusted")
        self.assertTrue(inspect_json["remediation"])

        with tempfile.TemporaryDirectory() as tmpdir:
            plan_path = Path(tmpdir) / "ax_plan.json"
            plan_path.write_text(json.dumps({"steps": [{"action": "activate"}]}), encoding="utf-8")
            exec_proc = self._run([str(LOGIC_AX), "--execute", "--plan", str(plan_path)])
            self.assertEqual(exec_proc.returncode, 2, exec_proc.stdout + exec_proc.stderr)
            exec_json = json.loads(exec_proc.stdout)
            self.assertEqual(exec_json["error"], "accessibility_not_trusted")
            self.assertTrue(exec_json["remediation"])

    def test_au_inspector_links_cleanup_symbols(self) -> None:
        proc = self._run(["/usr/bin/nm", "-u", str(AU_INSPECTOR)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("_AudioComponentInstanceDispose", proc.stdout)
        self.assertIn("_AudioUnitUninitialize", proc.stdout)

    def test_logic_ax_conflicting_modes_rejected(self) -> None:
        proc = self._run([str(LOGIC_AX), "--check-permissions", "--execute"])
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["error"], "conflicting_modes")

    def test_logic_ax_unknown_flag_and_missing_plan_value_rejected(self) -> None:
        proc = self._run([str(LOGIC_AX), "--bogus-flag"])
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["error"], "unknown_flag")

        proc_plan = self._run([str(LOGIC_AX), "--dry-run", "--plan", "--execute"])
        self.assertEqual(proc_plan.returncode, 1)
        payload_plan = json.loads(proc_plan.stdout)
        self.assertEqual(payload_plan["error"], "conflicting_modes")

    def test_au_inspector_unknown_and_missing_flag_values_rejected(self) -> None:
        proc_unk = self._run([str(AU_INSPECTOR), "list", "--bogus"])
        self.assertEqual(proc_unk.returncode, 1)
        self.assertIn("Unknown flag", json.loads(proc_unk.stdout)["error"])

        proc_val = self._run([str(AU_INSPECTOR), "inspect", "--type", "--subtype", "dcmp"])
        self.assertEqual(proc_val.returncode, 1)
        self.assertIn("requires a value", json.loads(proc_val.stdout)["error"])

    def test_logic_ax_open_project_rejects_non_logicx_on_execute(self) -> None:
        perm = json.loads(self._run([str(LOGIC_AX), "--check-permissions"]).stdout)
        if not perm["accessibility_trusted"]:
            self.skipTest("Accessibility not granted")
        with tempfile.TemporaryDirectory() as tmpdir:
            txt_path = Path(tmpdir) / "not_a_project.txt"
            txt_path.write_text("hi", encoding="utf-8")
            plan_path = Path(tmpdir) / "ax_plan.json"
            plan_path.write_text(
                json.dumps({"steps": [{"action": "open_project", "path": str(txt_path)}]}),
                encoding="utf-8",
            )
            proc = self._run([str(LOGIC_AX), "--execute", "--plan", str(plan_path)])
            self.assertEqual(proc.returncode, 1)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])
            self.assertIn(".logicx", payload["results"][0]["detail"])

    def test_logic_open_applescript_compiles(self) -> None:
        self.assertTrue(LOGIC_OPEN_AS.is_file())
        if not Path("/Applications/Logic Pro.app").is_dir():
            self.skipTest("Logic Pro.app not installed; osacompile requires com.apple.logic10")
        with tempfile.TemporaryDirectory() as tmpdir:
            out_scpt = Path(tmpdir) / "logic-open.scpt"
            proc = self._run(["/usr/bin/osacompile", "-o", str(out_scpt), str(LOGIC_OPEN_AS)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(out_scpt.is_file())


if __name__ == "__main__":
    unittest.main()
