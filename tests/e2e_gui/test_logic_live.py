"""Human-gated live Logic Pro E2E GUI tests.

Skips cleanly with remediation instructions when macOS Accessibility (TCC)
is not granted. Never touches ~/Music/Logic/ and never quits Logic Pro.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from logic_pro_agent.driver import scaffold_project  # noqa: E402
from logic_pro_agent.models import validate_project_plan  # noqa: E402
from logic_pro_agent.project import LOGIC_QUICKSTART_TEMPLATE, walk_project_data_chunks  # noqa: E402

BUILD_SCRIPT = REPO_ROOT / "scripts" / "build-swift.sh"
LOGIC_AX = REPO_ROOT / "build" / "logic-ax"
TEMPLATE_CANDIDATES = (
    LOGIC_QUICKSTART_TEMPLATE,
)
SAMPLE_MIDI = REPO_ROOT / "tests" / "fixtures" / "sample_drums_bass.mid"
SAMPLE_PLAN = REPO_ROOT / "tests" / "fixtures" / "sample_plan.json"


def _check_permissions() -> dict:
    if not LOGIC_AX.is_file():
        subprocess.run([str(BUILD_SCRIPT)], cwd=REPO_ROOT, check=True, capture_output=True, text=True)
    proc = subprocess.run(
        [str(LOGIC_AX), "--check-permissions"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    return json.loads(proc.stdout)


class LogicProLiveE2ETestCase(unittest.TestCase):
    """Runs an isolated Logic Pro E2E workflow in a tempdir when TCC allows."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.perms = _check_permissions()
        if not cls.perms.get("accessibility_trusted"):
            remediation = cls.perms.get(
                "remediation",
                "Grant Accessibility permission in System Settings > Privacy & Security > Accessibility.",
            )
            raise unittest.SkipTest(f"Accessibility not trusted. Remediation: {remediation}")

    def test_inspect_ui_returns_windows_and_menus(self) -> None:
        if not self.perms.get("logic_running"):
            self.skipTest("Logic Pro is not currently running")
        proc = subprocess.run(
            [str(LOGIC_AX), "--inspect-ui"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        ui = json.loads(proc.stdout)
        self.assertTrue(ui["logic_running"])
        self.assertIsInstance(ui["menus"], list)
        self.assertGreater(len(ui["menus"]), 0)

    def test_temp_project_open_and_save_workflow(self) -> None:
        template = next((p for p in TEMPLATE_CANDIDATES if p.is_dir()), None)
        if template is None:
            self.skipTest("No minimal .logicx template fixture found")

        tmp_path = Path(tempfile.mkdtemp(prefix="logic-e2e-"))
        project_stem = f"e2e-smoke-{os.getpid()}"
        project_dir = tmp_path / f"{project_stem}.logicx"
        try:
            shutil.copytree(template, project_dir)

            plan_steps: list[dict] = [
                {"action": "open_project", "path": str(project_dir)},
                {"action": "wait_for_window", "title_contains": project_stem, "timeout_ms": 15000},
                {"action": "wait", "ms": 500},
            ]
            if SAMPLE_MIDI.is_file():
                staged_mid = tmp_path / "sample_drums_bass.mid"
                shutil.copy2(SAMPLE_MIDI, staged_mid)
                # Keep dry-run coverage for MIDI step; execute only safe open/save/close here.
            plan_steps.extend(
                [
                    {"action": "save_project", "title_contains": project_stem},
                    {"action": "wait", "ms": 500},
                    {
                        "action": "close_project",
                        "title_contains": project_stem,
                        "timeout_ms": 8000,
                    },
                ]
            )

            plan_path = tmp_path / "ax_plan.json"
            plan_path.write_text(json.dumps({"steps": plan_steps}), encoding="utf-8")

            dry = subprocess.run(
                [str(LOGIC_AX), "--dry-run", "--plan", str(plan_path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)

            exe = subprocess.run(
                [str(LOGIC_AX), "--execute", "--plan", str(plan_path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            self.assertEqual(exe.returncode, 0, exe.stdout + exe.stderr)
            result = json.loads(exe.stdout)
            self.assertTrue(result["ok"])

            metadata = project_dir / "Alternatives" / "000" / "MetaData.plist"
            self.assertTrue(metadata.is_file())
            with metadata.open("rb") as fh:
                plist = plistlib.load(fh)
            self.assertIn("BeatsPerMinute", plist)
        finally:
            close_plan = tmp_path / "ax_close_cleanup.json"
            close_plan.write_text(
                json.dumps(
                    {
                        "steps": [
                            {
                                "action": "close_project",
                                "title_contains": project_stem,
                                "discard_changes": True,
                                "timeout_ms": 5000,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            subprocess.run(
                [str(LOGIC_AX), "--execute", "--plan", str(close_plan)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            for attempt in range(10):
                try:
                    shutil.rmtree(tmp_path)
                    break
                except OSError:
                    if attempt == 9:
                        raise
                    time.sleep(0.25)

    def test_full_multitrack_midi_au_org_stack_workflow(self) -> None:
        if not SAMPLE_PLAN.is_file():
            self.skipTest("sample_plan.json fixture not found")
        if not self.perms.get("logic_running"):
            self.skipTest("Logic Pro is not currently running")

        raw = json.loads(SAMPLE_PLAN.read_text(encoding="utf-8"))
        project_stem = f"e2e-full-{os.getpid()}"
        raw["project_name"] = project_stem
        plan = validate_project_plan(raw)

        tmp_path = Path(tempfile.mkdtemp(prefix="logic-e2e-full-"))
        try:
            staged = scaffold_project(
                plan,
                tmp_path,
                close_after_save=True,
                repo_root=REPO_ROOT,
            )
            self.assertTrue(staged["ok"])
            ax_plan_path = Path(staged["ax_plan_path"])
            ax_data = json.loads(ax_plan_path.read_text(encoding="utf-8"))

            # Exercise create_tracks live right after wait_for_tracks
            create_step = {
                "id": "smoke_create_track",
                "action": "create_tracks",
                "kind": "software_instrument",
                "count": 1,
            }
            ax_data["steps"].insert(3, create_step)
            ax_data["step_count"] = len(ax_data["steps"])
            ax_plan_path.write_text(json.dumps(ax_data, indent=2), encoding="utf-8")

            exe = subprocess.run(
                [str(LOGIC_AX), "--execute", "--plan", str(ax_plan_path)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            self.assertEqual(exe.returncode, 0, exe.stdout + exe.stderr)
            result = json.loads(exe.stdout)
            self.assertTrue(result["ok"], result)

            logicx_path = Path(staged["logicx_path"])
            metadata = logicx_path / "Alternatives" / "000" / "MetaData.plist"
            self.assertTrue(metadata.is_file())
            with metadata.open("rb") as fh:
                plist = plistlib.load(fh)
            self.assertEqual(plist.get("BeatsPerMinute"), 118.0)

            project_data = logicx_path / "Alternatives" / "000" / "ProjectData"
            chunk_walk = walk_project_data_chunks(project_data)
            self.assertTrue(chunk_walk["exact_eof"])
        finally:
            close_plan = tmp_path / "ax_close_cleanup.json"
            close_plan.write_text(
                json.dumps(
                    {
                        "steps": [
                            {
                                "action": "close_project",
                                "title_contains": project_stem,
                                "discard_changes": True,
                                "timeout_ms": 5000,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            subprocess.run(
                [str(LOGIC_AX), "--execute", "--plan", str(close_plan)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            for attempt in range(10):
                try:
                    shutil.rmtree(tmp_path)
                    break
                except OSError:
                    if attempt == 9:
                        raise
                    time.sleep(0.25)

    def test_aufx_insert_and_aupreset_load(self) -> None:
        if not LOGIC_QUICKSTART_TEMPLATE.is_dir():
            self.skipTest("Logic Pro Quickstart.logicx not present")
        from logic_pro_agent.driver import apply_plan
        from logic_pro_agent.models import validate_project_plan
        from logic_pro_agent.plugins import export_aupreset

        tmpdir = tempfile.mkdtemp(prefix="lpa-e2e-fx-")
        tmp_path = Path(tmpdir)
        project_stem = "e2e-fx-preset"
        try:
            preset_path = tmp_path / "dyn.aupreset"
            exp = export_aupreset(
                query="AUDynamicsProcessor",
                out_path=preset_path,
                au_type="aufx",
                preset_number=0,
                name="E2EDynPreset",
            )
            self.assertTrue(exp["ok"], exp)

            raw_plan = {
                "schema_version": 1,
                "project_name": project_stem,
                "bpm": 120.0,
                "template": "minimal.logicx",
                "tracks": [
                    {
                        "id": "bass",
                        "name": "Sub Bass",
                        "category": "BASS",
                        "kind": "software_instrument",
                        "midi_channel": 1,
                        "color": "blue",
                        "plugin": {
                            "query": "DLSMusicDevice",
                            "type": "aumu",
                            "inserts": [
                                {
                                    "query": "AUDynamicsProcessor",
                                    "type": "aufx",
                                    "aupreset_path": str(preset_path),
                                }
                            ],
                        },
                        "pattern": {
                            "bars": 2,
                            "notes": [
                                {"pitch": "C2", "start_beats": 0.0, "duration": 1.0, "velocity": 100}
                            ],
                        },
                    }
                ],
            }
            plan = validate_project_plan(raw_plan)
            res = apply_plan(plan, tmp_path / "out", dry_run=False, execute=True)
            self.assertTrue(res["ok"], json.dumps(res, indent=2))
            self.assertEqual(res["exit_code"], 0)
            fx_step = next(
                s for s in res["ax"]["results"] if "AUDynamicsProcessor" in s.get("detail", "")
            )
            self.assertIn("preset 'bass__fx0_dyn.aupreset'", fx_step["detail"])
        finally:
            close_plan = tmp_path / "ax_close_cleanup.json"
            close_plan.write_text(
                json.dumps(
                    {
                        "steps": [
                            {
                                "action": "close_project",
                                "title_contains": project_stem,
                                "discard_changes": True,
                                "timeout_ms": 5000,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            subprocess.run(
                [str(LOGIC_AX), "--execute", "--plan", str(close_plan)],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            for attempt in range(10):
                try:
                    shutil.rmtree(tmp_path)
                    break
                except OSError:
                    if attempt == 9:
                        raise
                    time.sleep(0.25)


if __name__ == "__main__":
    unittest.main()
