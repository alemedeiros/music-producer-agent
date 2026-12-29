"""Headless verification tests for swift/midi-bridge.swift (AC-7)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build-swift.sh"
MIDI_BRIDGE = REPO_ROOT / "build" / "midi-bridge"
MIDI_BRIDGE_SRC = REPO_ROOT / "swift" / "midi-bridge.swift"


class TestMidiBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not (MIDI_BRIDGE.is_file() and os.access(MIDI_BRIDGE, os.X_OK)):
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
        assert MIDI_BRIDGE.is_file() and os.access(MIDI_BRIDGE, os.X_OK)

    def _run(self, *args: str, timeout: int = 15) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(MIDI_BRIDGE), *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def test_help_exits_zero(self) -> None:
        proc = self._run("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("midi-bridge", proc.stdout)

    def test_list_json_schema(self) -> None:
        proc = self._run("list", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        for key in ("device_count", "source_count", "destination_count", "devices", "sources", "destinations"):
            self.assertIn(key, data)
        self.assertEqual(data["device_count"], len(data["devices"]))
        for dev in data["devices"]:
            for k in ("uid", "name", "manufacturer", "model", "offline", "entities"):
                self.assertIn(k, dev)

    def test_pc_dry_run_default_and_bytes(self) -> None:
        proc = self._run("pc", "--channel", "1", "--program", "0", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["dry_run"])
        self.assertFalse(data["executed"])
        self.assertEqual(data["bytes"], [0xC0, 0])
        self.assertEqual(data["bytes_hex"], ["C0", "00"])

        proc2 = self._run("pc", "--channel", "16", "--program", "35", "--json")
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        data2 = json.loads(proc2.stdout)
        self.assertEqual(data2["bytes"], [0xCF, 35])
        self.assertEqual(data2["bytes_hex"], ["CF", "23"])

    def test_pc_execute_refuses_missing_and_non_matching_uid(self) -> None:
        # Missing --uid
        r_miss = self._run("pc", "--channel", "1", "--program", "0", "--execute", "--json")
        self.assertEqual(r_miss.returncode, 1, r_miss.stdout)
        self.assertEqual(json.loads(r_miss.stdout)["error"], "missing_uid")

        # Non-matching --uid
        r_bad = self._run("pc", "--uid", "2147483001", "--channel", "1", "--program", "0", "--execute", "--json")
        self.assertEqual(r_bad.returncode, 1, r_bad.stdout)
        self.assertEqual(json.loads(r_bad.stdout)["error"], "uid_not_found")

    def test_pc_execute_refuses_offline_uid_if_present(self) -> None:
        data = json.loads(self._run("list", "--json").stdout)
        offline_dest = next((d for d in data["destinations"] if d.get("offline")), None)
        if offline_dest is None:
            self.skipTest("No offline CoreMIDI destination present on host")
        r_off = self._run(
            "pc",
            "--uid",
            str(offline_dest["uid"]),
            "--channel",
            "1",
            "--program",
            "0",
            "--execute",
            "--json",
        )
        self.assertEqual(r_off.returncode, 1, r_off.stdout)
        self.assertEqual(json.loads(r_off.stdout)["error"], "device_offline")

    def test_invalid_args_exit_one(self) -> None:
        for bad_args in (
            ("pc", "--channel", "0", "--program", "0"),
            ("pc", "--channel", "17", "--program", "0"),
            ("pc", "--channel", "1", "--program", "36"),
            ("pc", "--channel", "1", "--program", "-1"),
            ("monitor", "--seconds", "1"),
            ("bogus",),
            ("list", "--bogus"),
        ):
            proc = self._run(*bad_args)
            self.assertEqual(proc.returncode, 1, f"{bad_args}: {proc.stdout}")
            self.assertFalse(json.loads(proc.stdout)["ok"])

    def test_no_sysex_ble_ota_write_paths_in_source(self) -> None:
        src = MIDI_BRIDGE_SRC.read_text(encoding="utf-8")
        # Strip comments so safety comments don't trigger false positives
        code_only = re.sub(r"//.*", "", src)
        for forbidden in (
            "CoreBluetooth",
            "CBPeripheral",
            "IOKit",
            "IOUSB",
            "MIDISendSysex",
            "0xF0",
            "ae00",
            "ae01",
            "ae02",
        ):
            self.assertNotIn(forbidden, code_only, f"Forbidden token in midi-bridge.swift: {forbidden}")


if __name__ == "__main__":
    unittest.main()
