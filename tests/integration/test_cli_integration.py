"""Integration tests: end-to-end CLI, Quickstart.logicx read-only inspect, scaffold, and apply dry-run."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_CLI = REPO_ROOT / "bin" / "logic-agent"
sys.path.insert(0, str(REPO_ROOT / "src"))

from logic_pro_agent.midi import inspect_smf
from logic_pro_agent.project import LOGIC_QUICKSTART_TEMPLATE, inspect_logicx


def _write_plan(path: Path) -> Path:
    plan = {
        "schema_version": 1,
        "project_name": "integration-sketch",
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
                "plugin": {"query": "AUSampler.vst3", "type": "aumu"},
                "pattern": {
                    "bars": 4,
                    "drum_grid": {
                        "steps_per_bar": 16,
                        "hits": {
                            "36": "x...x...x...x...",
                            "38": "....x.......x...",
                            "42": "x.x.x.x.x.x.x.x.",
                        },
                    },
                },
            },
            {
                "id": "bass",
                "name": "Bass - FM",
                "category": "BASS",
                "kind": "software_instrument",
                "midi_channel": 1,
                "color": "blue",
                "icon": "bass",
                "plugin": {"query": "DLSMusicDevice", "type": "aumu"},
                "pattern": {
                    "bars": 4,
                    "notes": [
                        {"note": "A2", "bar": 1, "beat": 1, "duration": 2.0, "velocity": 105},
                        {"note": "F2", "bar": 2, "beat": 1, "duration": 2.0, "velocity": 105},
                        {"note": "G2", "bar": 3, "beat": 1, "duration": 2.0, "velocity": 105},
                        {"note": "E2", "bar": 4, "beat": 1, "duration": 2.0, "velocity": 105},
                    ],
                },
            },
        ],
    }
    path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return path


class TestCLIIntegration(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(BIN_CLI), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_doctor_json(self) -> None:
        proc = self._run("doctor", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("logic_pro", data)
        self.assertIn("tools", data)
        self.assertIn("templates", data)

    def test_inspect_quickstart_readonly(self) -> None:
        if not LOGIC_QUICKSTART_TEMPLATE.is_dir():
            self.skipTest("Logic Pro Quickstart.logicx not present")
        proc = self._run("inspect", str(LOGIC_QUICKSTART_TEMPLATE), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["project_data"]["exact_eof"])
        self.assertEqual(data["project_data"]["format_version"], 199122)
        self.assertEqual(data["metadata"]["Version"], 4)
        self.assertEqual(data["project_data"]["tag_counts"].get("ktSU"), 1)

    def test_plugins_list_and_resolve_vst(self) -> None:
        proc = self._run("plugins", "list", "--type", "aumu", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertGreater(data["count"], 0)

        res = self._run("plugins", "resolve", "AUDynamicsProcessor.vst3", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        rdata = json.loads(res.stdout)
        self.assertTrue(rdata["resolved"])
        self.assertTrue(rdata["vst_detected"])
        self.assertIn("VST/VST3", rdata["explanation"])
        self.assertEqual(rdata["selected"]["manufacturer"], "appl")

    def test_midi_compile_and_inspect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = _write_plan(Path(tmp) / "plan.json")
            out_mid = Path(tmp) / "out.mid"
            proc = self._run("midi", "compile", str(plan_path), "--out", str(out_mid), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out_mid.is_file())
            ins = self._run("midi", "inspect", str(out_mid), "--json")
            self.assertEqual(ins.returncode, 0, ins.stderr)
            info = json.loads(ins.stdout)
            self.assertEqual(info["format"], 1)
            self.assertEqual(info["track_count"], 3)
            self.assertEqual(info["tempos"][0]["bpm"], 118.0)

    def test_plan_scaffold_and_apply_dry_run(self) -> None:
        if not LOGIC_QUICKSTART_TEMPLATE.is_dir() and not (REPO_ROOT / "templates" / "minimal.logicx").is_dir():
            self.skipTest("No template .logicx available")
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = _write_plan(Path(tmp) / "plan.json")
            plan_proc = self._run("plan", str(plan_path), "--json")
            self.assertEqual(plan_proc.returncode, 0, plan_proc.stderr)
            plan_data = json.loads(plan_proc.stdout)
            self.assertGreater(plan_data["ax_plan"]["step_count"], 5)

            out_dir = Path(tmp) / "staging"
            scaf_proc = self._run("scaffold", str(plan_path), "--out-dir", str(out_dir), "--json")
            self.assertEqual(scaf_proc.returncode, 0, scaf_proc.stderr)
            scaf = json.loads(scaf_proc.stdout)
            self.assertTrue(scaf["ok"])
            self.assertTrue(scaf["clone"]["project_data_unchanged"])
            self.assertEqual(scaf["organization_errors"], [])
            self.assertTrue(Path(scaf["logicx_path"]).is_dir())
            self.assertTrue(Path(scaf["midi_path"]).is_file())
            self.assertTrue(Path(scaf["organization_path"]).is_file())
            self.assertTrue(Path(scaf["ax_plan_path"]).is_file())

            # Verify staged .logicx passes read-only inspection
            inspected = inspect_logicx(scaf["logicx_path"])
            self.assertTrue(inspected["project_data"]["exact_eof"])
            self.assertEqual(inspected["transients_present"], [])

            # Verify staged .mid is valid SMF Type 1
            mid_info = inspect_smf(scaf["midi_path"])
            self.assertEqual(mid_info["format"], 1)
            self.assertEqual(mid_info["markers"][0]["name"], "Intro")

            # Run apply --dry-run (works with or without compiled build/logic-ax)
            app_dir = Path(tmp) / "apply_out"
            app_proc = self._run("apply", str(plan_path), "--out-dir", str(app_dir), "--dry-run", "--json")
            self.assertEqual(app_proc.returncode, 0, app_proc.stderr)
            app_data = json.loads(app_proc.stdout)
            self.assertTrue(app_data["ok"])
            self.assertEqual(app_data["mode"], "dry-run")
            self.assertTrue(app_data["ax"]["dry_run"])

    def test_scaffold_reports_missing_and_invalid_aupreset(self) -> None:
        if not LOGIC_QUICKSTART_TEMPLATE.is_dir() and not (REPO_ROOT / "templates" / "minimal.logicx").is_dir():
            self.skipTest("No template .logicx available")
        with tempfile.TemporaryDirectory() as tmp:
            bad_preset = Path(tmp) / "bad.aupreset"
            bad_preset.write_text("not a plist", encoding="utf-8")
            missing_preset = Path(tmp) / "nonexistent.aupreset"
            plan = {
                "schema_version": 1,
                "project_name": "preset-check",
                "tracks": [
                    {
                        "id": "t_missing",
                        "name": "Missing",
                        "plugin": {"query": "DLSMusicDevice", "type": "aumu", "aupreset_path": str(missing_preset)},
                    },
                    {
                        "id": "t_bad",
                        "name": "Bad",
                        "plugin": {"query": "DLSMusicDevice", "type": "aumu", "aupreset_path": str(bad_preset)},
                    },
                ],
            }
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            out_dir = Path(tmp) / "out"
            proc = self._run("scaffold", str(plan_path), "--out-dir", str(out_dir), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertEqual(res["staged_presets"], {})
            reports = {r["track_id"]: r for r in res["preset_reports"]}
            self.assertFalse(reports["t_missing"]["valid"])
            self.assertFalse(reports["t_bad"]["valid"])


    def test_music_producer_agent_alias(self) -> None:
        alias = REPO_ROOT / "bin" / "music-producer-agent"
        proc = subprocess.run([str(alias), "doctor", "--json"], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("logic_pro", data)


if __name__ == "__main__":
    unittest.main()
