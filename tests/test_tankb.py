"""Portable unit & integration tests for logic_pro_agent.tankb (AC-1..AC-6)."""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_CLI = REPO_ROOT / "bin" / "music-producer-agent"
TANKB_MODULE_PATH = REPO_ROOT / "src" / "logic_pro_agent" / "tankb.py"
sys.path.insert(0, str(REPO_ROOT / "src"))

from logic_pro_agent.tankb import (
    JIELI_PID_COMPOSITE,
    JIELI_VID,
    TANKB_AMP_GEN_A,
    TANKB_AMP_GEN_B,
    TANKB_CAB_GEN_A,
    TANKB_CAB_GEN_B,
    TANKB_IR_BIT_DEPTH,
    TANKB_IR_CHANNELS,
    TANKB_IR_SAMPLE_RATE,
    TANKB_IR_SAMPLES,
    TANKB_MOD_ZONES,
    TANKB_SPACE_ZONES,
    check_backing_tracks,
    convert_ir_wav,
    detect_tankb_hardware,
    parse_coreaudio_devices,
    parse_ioreg_usb,
    pc_to_slot,
    render_bank_cheatsheet,
    send_midi_pc,
    slot_to_pc,
    validate_bank_map,
    validate_ir_wav,
)


def _write_synthetic_wav(
    path: Path,
    *,
    sample_rate: int = 44100,
    bit_depth: int = 24,
    channels: int = 1,
    frames: int = 1024,
    audio_format: int = 1,
    amplitude: float = 0.5,
) -> Path:
    """Write a synthetic RIFF/WAVE file using pure Python stdlib."""
    bytes_per_sample = bit_depth // 8
    block_align = channels * bytes_per_sample
    byte_rate = sample_rate * block_align

    data = bytearray()
    for i in range(frames):
        val_norm = amplitude * math.exp(-i / max(1.0, frames / 6.0)) * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)
        for _ in range(channels):
            if audio_format == 3 and bit_depth == 32:
                data.extend(struct.pack("<f", float(val_norm)))
            elif bit_depth == 24:
                s = max(-8388607, min(8388607, int(round(val_norm * 8388607))))
                if s < 0:
                    s += 1 << 24
                data.extend(bytes((s & 0xFF, (s >> 8) & 0xFF, (s >> 16) & 0xFF)))
            elif bit_depth == 16:
                s = max(-32767, min(32767, int(round(val_norm * 32767))))
                data.extend(struct.pack("<h", s))
            elif bit_depth == 32:
                s = max(-2147483647, min(2147483647, int(round(val_norm * 2147483647))))
                data.extend(struct.pack("<i", s))
            else:
                raise ValueError(f"Unsupported synthetic format: fmt={audio_format} bits={bit_depth}")

    fmt_chunk = struct.pack(
        "<HHIIHH", audio_format, channels, sample_rate, byte_rate, block_align, bit_depth
    )
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk + b"data" + struct.pack("<I", len(data)) + bytes(data)
    raw = b"RIFF" + struct.pack("<I", len(body)) + body
    path.write_bytes(raw)
    return path


def _make_valid_bank_map() -> dict:
    banks = []
    for b in range(1, 10):
        slots = []
        for p in ("A", "B", "C", "D"):
            slot_id = f"{b}{p}"
            if b <= 2:
                slots.append(
                    {
                        "slot": slot_id,
                        "name": f"Test Patch {slot_id}",
                        "led_rgb": {"label": "Blue", "hex": "#2563EB"},
                        "amp_type": ((b + ord(p)) % 9) + 1,
                        "gen_a_amp_name": TANKB_AMP_GEN_A[((b + ord(p)) % 9) + 1],
                        "custom_ir_slot": 1 if p != "B" else 0,
                        "custom_ir_file": "01_test.wav" if p != "B" else None,
                        "knobs": {
                            "NOISE_GATE": {"clock": "8 o'clock", "approx_pct": 10},
                            "COMP": {
                                "enabled": True,
                                "ATTACK": {"clock": "11 o'clock", "approx_pct": 40},
                                "SUSTAIN": {"clock": "12 o'clock", "approx_pct": 50},
                            },
                            "AMP": {
                                "TYPE": ((b + ord(p)) % 9) + 1,
                                "GAIN": {"clock": "11 o'clock", "approx_pct": 40},
                                "TREBLE": {"clock": "12 o'clock", "approx_pct": 50},
                                "MIDDLE": {"clock": "12 o'clock", "approx_pct": 50},
                                "BASS": {"clock": "12 o'clock", "approx_pct": 50},
                                "VOLUME": {"clock": "1 o'clock", "approx_pct": 60},
                            },
                            "MOD": {
                                "zone": "Chorus" if p == "C" else "OFF",
                                "MOD_FX1": {"clock": "10 o'clock", "approx_pct": 35},
                                "MOD_FX2": {"clock": "9 o'clock", "approx_pct": 40},
                            },
                            "SPACE": {
                                "zone": "Delay+Reverb" if p == "D" else "OFF",
                                "SPACE_MIX": {"clock": "2 o'clock", "approx_pct": 25},
                                "SPACE_TIME": {"clock": "1 o'clock", "approx_pct": 55},
                            },
                            "IR_CAB": 1 if p != "B" else 0,
                        },
                        "backing_tracks": ["01_72bpm_test.mp3"],
                    }
                )
            else:
                slots.append({"slot": slot_id, "status": "empty_template", "label": f"User {slot_id}"})
        banks.append({"bank": b, "theme": f"Bank {b}", "slots": slots})
    return {
        "schema_version": 1,
        "device": "M-VAVE TANK-B (Bass)",
        "gen_b_cab_reference": {str(k): v for k, v in TANKB_CAB_GEN_B.items()},
        "banks": banks,
    }


FAKE_SERIAL = "9999888877776666"
FAKE_IOREG = f"""\
+-o USB Composite Device@00100000  <class IOUSBHostDevice, id 0x10000b821, registered, matched, active>
  | {{
  |   "USB Vendor Name" = "Jieli Technology"
  |   "USB Product Name" = "USB Composite Device"
  |   "USB Serial Number" = "{FAKE_SERIAL}"
  |   "kUSBSerialNumberString" = "{FAKE_SERIAL}"
  |   "idVendor" = {JIELI_VID}
  |   "idProduct" = {JIELI_PID_COMPOSITE}
  |   "bcdDevice" = 256
  |   "UsbLinkSpeed" = 12000000
  |   "UsbDeviceSignature" = <4a4c55c7000139393939383838383737373736363636000000010100010200010300>
  |   "UsbExclusiveOwner" = "pid 1234, MIDIServer"
  | }}
  +-o USB-Audio@0  <class IOUSBHostInterface, id 0x10000b827>
  | {{
  |   "bInterfaceNumber" = 0
  |   "kUSBString" = "USB-Audio"
  |   "bInterfaceClass" = 1
  |   "bInterfaceSubClass" = 1
  |   "bInterfaceProtocol" = 0
  |   "bNumEndpoints" = 0
  | }}
  +-o IOUSBHostInterface@4  <class IOUSBHostInterface, id 0x10000b830>
  | {{
  |   "bInterfaceNumber" = 4
  |   "bInterfaceClass" = 1
  |   "bInterfaceSubClass" = 3
  |   "bInterfaceProtocol" = 0
  |   "bNumEndpoints" = 2
  |   "UsbExclusiveOwner" = "pid 1234, MIDIServer"
  | }}
"""

FAKE_AUDIO_JSON = json.dumps(
    {
        "SPAudioDataType": [
            {
                "_items": [
                    {
                        "_name": "USB-Audio",
                        "coreaudio_device_manufacturer": "Jieli Technology",
                        "coreaudio_device_output": 2,
                        "coreaudio_device_srate": 44100,
                        "coreaudio_device_transport": "coreaudio_device_type_usb",
                    },
                    {
                        "_name": "USB-Audio",
                        "coreaudio_device_manufacturer": "Jieli Technology",
                        "coreaudio_device_input": 2,
                        "coreaudio_device_srate": 44100,
                        "coreaudio_device_transport": "coreaudio_device_type_usb",
                    },
                ]
            }
        ]
    }
)


class TestTankBModule(unittest.TestCase):
    def test_ac1_stdlib_only_imports(self) -> None:
        source = TANKB_MODULE_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(TANKB_MODULE_PATH))
        stdlib = set(sys.stdlib_module_names)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    self.assertIn(root, stdlib, f"Non-stdlib import: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    continue
                if node.module:
                    root = node.module.split(".", 1)[0]
                    self.assertIn(root, stdlib, f"Non-stdlib import-from: {node.module}")

    def test_constants_gen_a_gen_b(self) -> None:
        self.assertEqual(JIELI_VID, 0x4C4A)
        self.assertEqual(JIELI_PID_COMPOSITE, 0xC755)
        self.assertEqual((TANKB_IR_SAMPLE_RATE, TANKB_IR_BIT_DEPTH, TANKB_IR_CHANNELS, TANKB_IR_SAMPLES), (44100, 24, 1, 1024))
        self.assertIn("8DgXu_BS", TANKB_AMP_GEN_A[8])
        self.assertEqual(len(TANKB_AMP_GEN_A), 9)
        self.assertEqual(len(TANKB_AMP_GEN_B), 9)
        self.assertEqual(len(TANKB_CAB_GEN_A), 9)
        self.assertEqual(len(TANKB_CAB_GEN_B), 9)
        self.assertEqual(TANKB_MOD_ZONES, ("OFF", "CHORUS", "PHASER", "PITCH"))
        self.assertEqual(TANKB_SPACE_ZONES, ("OFF", "DELAY", "REVERB", "DELAY+REVERB"))

    def test_ac2_slot_pc_round_trip_and_bounds(self) -> None:
        seen = []
        for pc in range(36):
            slot = pc_to_slot(pc)
            self.assertEqual(slot_to_pc(slot), pc)
            seen.append(slot)
        self.assertEqual(seen[0], "1A")
        self.assertEqual(seen[-1], "9D")
        self.assertEqual(len(set(seen)), 36)
        self.assertEqual(slot_to_pc("1a"), 0)
        self.assertEqual(slot_to_pc(" 9d "), 35)

        for bad_slot in ("0A", "10A", "1E", "A1", "", "11A"):
            with self.assertRaises(ValueError, msg=bad_slot):
                slot_to_pc(bad_slot)
        for bad_pc in (-1, 36, 100, True, False, "0"):
            with self.assertRaises(ValueError, msg=str(bad_pc)):
                pc_to_slot(bad_pc)  # type: ignore[arg-type]

    def test_ac3_validate_ir_wav_valid_and_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ok_wav = _write_synthetic_wav(td / "ok.wav")
            res = validate_ir_wav(ok_wav)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["sample_rate"], 44100)
            self.assertEqual(res["bit_depth"], 24)
            self.assertEqual(res["channels"], 1)
            self.assertEqual(res["frame_count"], 1024)
            self.assertEqual(res["clip_count"], 0)
            self.assertIsNotNone(res["peak_dbfs"])

            for name, kwargs in (
                ("sr48k.wav", {"sample_rate": 48000}),
                ("bit16.wav", {"bit_depth": 16}),
                ("stereo.wav", {"channels": 2}),
                ("len2048.wav", {"frames": 2048}),
                ("float32.wav", {"bit_depth": 32, "audio_format": 3}),
            ):
                bad = _write_synthetic_wav(td / name, **kwargs)
                bad_res = validate_ir_wav(bad)
                self.assertFalse(bad_res["ok"], f"{name} should fail: {bad_res}")
                self.assertTrue(bad_res["errors"])

            # Batch directory validation (mix of valid + invalid)
            dir_res = validate_ir_wav(td)
            self.assertTrue(dir_res["is_dir"])
            self.assertFalse(dir_res["ok"])
            self.assertEqual(dir_res["passed"], 1)
            self.assertEqual(dir_res["failed"], 5)

    def test_ac4_convert_ir_wav_and_refuse_overwrite(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            src = _write_synthetic_wav(
                td / "src_48k_f32_stereo.wav",
                sample_rate=48000,
                bit_depth=32,
                channels=2,
                frames=4096,
                audio_format=3,
            )
            with self.assertRaises(ValueError):
                convert_ir_wav(src, src)

            out = td / "converted.wav"
            res = convert_ir_wav(src, out, trim_db=-3.0)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["validation"]["ok"])
            self.assertEqual(res["validation"]["sample_rate"], 44100)
            self.assertEqual(res["validation"]["bit_depth"], 24)
            self.assertEqual(res["validation"]["channels"], 1)
            self.assertEqual(res["validation"]["frame_count"], 1024)

    def test_ac5_validate_and_render_bank_map(self) -> None:
        valid = _make_valid_bank_map()
        res = validate_bank_map(valid)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["slot_count"], 36)
        self.assertEqual(res["populated_count"], 8)
        self.assertEqual(res["empty_count"], 28)

        md = render_bank_cheatsheet(valid)
        self.assertIn("# M-VAVE TANK-B", md)
        self.assertIn("**1A**", md)
        self.assertIn("User Song Slot Tracker", md)
        self.assertIn("Gen A AMP Quick Ref", md)
        self.assertIn("Gen B AMP Quick Ref", md)

        # Reject Tank-G tokens
        for token in ("tremolo", "room", "spring", "cloud"):
            bad = _make_valid_bank_map()
            bad["banks"][0]["slots"][0]["knobs"]["SPACE"]["zone"] = token.title()
            r = validate_bank_map(bad)
            self.assertFalse(r["ok"], token)
            self.assertTrue(any(token in e.lower() for e in r["errors"]), r["errors"])

        # Reject TYPE=10
        bad_type = _make_valid_bank_map()
        bad_type["banks"][0]["slots"][0]["amp_type"] = 10
        bad_type["banks"][0]["slots"][0]["knobs"]["AMP"]["TYPE"] = 10
        r_type = validate_bank_map(bad_type)
        self.assertFalse(r_type["ok"])
        self.assertTrue(any("1..9" in e for e in r_type["errors"]), r_type["errors"])

        # Reject IR=9
        bad_ir = _make_valid_bank_map()
        bad_ir["banks"][0]["slots"][0]["custom_ir_slot"] = 9
        bad_ir["banks"][0]["slots"][0]["knobs"]["IR_CAB"] = 9
        r_ir = validate_bank_map(bad_ir)
        self.assertFalse(r_ir["ok"])
        self.assertTrue(any("0..8" in e for e in r_ir["errors"]), r_ir["errors"])

        # Reject missing slot
        missing = _make_valid_bank_map()
        missing["banks"][8]["slots"].pop()
        r_miss = validate_bank_map(missing)
        self.assertFalse(r_miss["ok"])
        self.assertIn("9D", r_miss["missing_slots"])

    def test_ac6_detect_hardware_redacts_serial_and_ci_portable(self) -> None:
        # Mocked Tank-B present + M-Flasher present
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            fake_mefcs = td / "M-EFCS.app"
            fake_mefcs.mkdir()
            fake_mflasher = td / "M-Flasher.app"
            fake_mflasher.mkdir()
            fake_midi = {
                "devices": [
                    {"uid": 100, "name": "USB Composite Device", "manufacturer": "Jieli Technology", "offline": False},
                    {"uid": 200, "name": "USB Composite Device", "manufacturer": "Jieli Technology", "offline": True},
                ]
            }
            report = detect_tankb_hardware(
                ioreg_stdout=FAKE_IOREG,
                audio_stdout=FAKE_AUDIO_JSON,
                midi_list_data=fake_midi,
                mefcs_path=fake_mefcs,
                mflasher_path=fake_mflasher,
                bridge_path=td / "nonexistent-bridge",
            )
            serialized = json.dumps(report)
            self.assertNotIn(FAKE_SERIAL, serialized)
            self.assertNotIn("3939393938383838", serialized)
            self.assertTrue(report["tankb_detected"])
            self.assertEqual(report["usb_devices"][0]["vid_pid"], "4c4a:c755")
            self.assertFalse(report["usb_devices"][0]["has_hid"])
            self.assertTrue(report["usb_devices"][0]["midi_interface_present"])
            self.assertTrue(report["usb_devices"][0]["serial_redacted"].startswith("[REDACTED:"))
            self.assertEqual(len(report["coreaudio_devices"]), 2)
            self.assertEqual(report["midi_bridge"]["offline_jieli_count"], 1)
            self.assertEqual(len(report["midi_bridge"]["online_jieli_devices"]), 1)
            self.assertTrue(report["apps"]["m_efcs"]["installed"])
            self.assertTrue(report["apps"]["m_flasher"]["installed"])
            self.assertFalse(report["apps"]["m_flasher"]["compatible_with_tankb"])
            self.assertTrue(any("M-Flasher.app" in w for w in report["warnings"]))

            # CI-portable empty host case
            empty_report = detect_tankb_hardware(
                ioreg_stdout="",
                audio_stdout="",
                midi_list_data={"devices": []},
                mefcs_path=td / "no-mefcs",
                mflasher_path=td / "no-mflasher",
                bridge_path=td / "no-bridge",
            )
            self.assertTrue(empty_report["ok"])
            self.assertFalse(empty_report["tankb_detected"])
            self.assertEqual(empty_report["usb_devices"], [])

    def test_parse_helpers(self) -> None:
        self.assertEqual(len(parse_ioreg_usb(FAKE_IOREG)), 1)
        self.assertEqual(len(parse_coreaudio_devices(FAKE_AUDIO_JSON)), 2)
        self.assertEqual(parse_coreaudio_devices("not-json"), [])

    def test_check_backing_tracks_mocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "good.mp3").write_bytes(b"")
            (td / "loud.mp3").write_bytes(b"")

            def fake_analyze(path: Path) -> dict:
                if path.name == "good.mp3":
                    return {
                        "duration_sec": 60.0,
                        "audio": {
                            "codec": "mp3",
                            "sample_rate": 44100,
                            "channels": 2,
                            "is_silent": False,
                            "volumedetect": {"max_volume_db": -1.5},
                            "ebur128": {"integrated_lufs": -14.0, "true_peak_dbtp": -1.2},
                        },
                        "warnings": [],
                    }
                return {
                    "duration_sec": 60.0,
                    "audio": {
                        "codec": "mp3",
                        "sample_rate": 48000,
                        "channels": 1,
                        "is_silent": False,
                        "volumedetect": {"max_volume_db": 0.0},
                        "ebur128": {"integrated_lufs": -9.0, "true_peak_dbtp": -0.2},
                    },
                    "warnings": [],
                }

            with patch("logic_pro_agent.tankb.analyze_take", side_effect=fake_analyze):
                res = check_backing_tracks(td)
            self.assertFalse(res["ok"])
            self.assertEqual(res["passed"], 1)
            self.assertEqual(res["failed"], 1)
            self.assertEqual(len(res["files"][1]["issues"]), 4)

    def test_send_midi_pc_safety_gates(self) -> None:
        dry = send_midi_pc("2C", channel=3, execute=False)
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["program"], 6)
        self.assertEqual(dry["bytes_hex"], ["C2", "06"])

        no_uid = send_midi_pc("1A", device_uid=None, execute=True)
        self.assertFalse(no_uid["ok"])
        self.assertEqual(no_uid["error"], "missing_uid")
        self.assertEqual(no_uid["exit_code"], 1)

        missing_bridge = send_midi_pc(
            "1A",
            device_uid=12345,
            execute=True,
            bridge_path=Path("/nonexistent/midi-bridge"),
        )
        self.assertFalse(missing_bridge["ok"])
        self.assertEqual(missing_bridge["error"], "midi_bridge_missing")
        self.assertEqual(missing_bridge["exit_code"], 127)

    def test_cli_tankb_commands(self) -> None:
        r_pc = subprocess.run(
            [str(BIN_CLI), "tankb", "midi-pc", "--slot", "1A", "--channel", "1", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(r_pc.returncode, 0, r_pc.stderr)
        pc_data = json.loads(r_pc.stdout)
        self.assertTrue(pc_data["dry_run"])
        self.assertEqual(pc_data["bytes_hex"], ["C0", "00"])

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            bm_path = td / "bank_map.json"
            bm_path.write_text(json.dumps(_make_valid_bank_map()), encoding="utf-8")
            cs_path = td / "cheatsheet.md"

            r_val = subprocess.run(
                [str(BIN_CLI), "tankb", "bank-map", "validate", str(bm_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_val.returncode, 0, r_val.stderr)
            self.assertTrue(json.loads(r_val.stdout)["ok"])

            r_ren = subprocess.run(
                [str(BIN_CLI), "tankb", "bank-map", "render", str(bm_path), "--out", str(cs_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_ren.returncode, 0, r_ren.stderr)
            self.assertTrue(cs_path.is_file())
            self.assertIn("Test Patch 1A", cs_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
