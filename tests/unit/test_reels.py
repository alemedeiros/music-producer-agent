"""Unit tests for reels.py (take analysis parsers, sync, loudness, 9:16 crop & collages)."""

from __future__ import annotations

import builtins
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_CLI = REPO_ROOT / "bin" / "music-producer-agent"
sys.path.insert(0, str(REPO_ROOT / "src"))

from logic_pro_agent.reels import (
    MissingBinaryError,
    build_analyze_result,
    build_collage_cmd,
    build_crop_9x16_filter,
    build_crop_cmd,
    build_swap_normalize_cmd,
    estimate_offset_ms,
    parse_astats,
    parse_ebur128,
    parse_loudnorm_json,
    parse_rate,
    parse_volumedetect,
    require_binary,
)

SAMPLE_AUDIO_STDERR = """\
[Parsed_volumedetect_0 @ 0x1] mean_volume: -18.4 dB
[Parsed_volumedetect_0 @ 0x1] max_volume: -2.1 dB
[Parsed_astats_1 @ 0x2] Channel: 1
[Parsed_astats_1 @ 0x2] Peak level dB: -2.100000
[Parsed_astats_1 @ 0x2] RMS level dB: -18.200000
[Parsed_astats_1 @ 0x2] Channel: 2
[Parsed_astats_1 @ 0x2] Peak level dB: -2.500000
[Parsed_astats_1 @ 0x2] RMS level dB: -18.600000
[Parsed_astats_1 @ 0x2] Overall
[Parsed_astats_1 @ 0x2] Peak level dB: -2.100000
[Parsed_ebur128_2 @ 0x3] t: 1.0  M: -20.0 S: -20.0 I: -20.0 LUFS
[Parsed_ebur128_2 @ 0x3] Summary:

  Integrated loudness:
    I:         -14.3 LUFS
    Threshold: -24.5 LUFS

  Loudness range:
    LRA:         6.8 LU
    Threshold: -34.5 LUFS
    LRA low:   -18.1 LUFS
    LRA high:  -11.3 LUFS

  True peak:
    Peak:       -1.2 dBFS
"""

SAMPLE_LOUDNORM_STDERR = """\
[Parsed_loudnorm_0 @ 0x9]
{
    "input_i" : "-18.10",
    "input_tp" : "-2.40",
    "input_lra" : "7.50",
    "input_thresh" : "-28.30",
    "output_i" : "-14.00",
    "output_tp" : "-1.00",
    "output_lra" : "7.20",
    "output_thresh" : "-24.20",
    "normalization_type" : "dynamic",
    "target_offset" : "0.10"
}
"""


class TestReelsParsers(unittest.TestCase):
    def test_parse_rate(self) -> None:
        self.assertAlmostEqual(parse_rate("30000/1001"), 29.9700299, places=4)
        self.assertEqual(parse_rate("30"), 30.0)
        self.assertEqual(parse_rate("0/0"), 0.0)

    def test_parse_volumedetect_astats_ebur128(self) -> None:
        vol = parse_volumedetect(SAMPLE_AUDIO_STDERR)
        self.assertEqual(vol["mean_volume_db"], -18.4)
        self.assertEqual(vol["max_volume_db"], -2.1)

        astats = parse_astats(SAMPLE_AUDIO_STDERR)
        self.assertEqual(astats["left_rms_db"], -18.2)
        self.assertEqual(astats["right_rms_db"], -18.6)
        self.assertEqual(astats["lr_balance_db"], 0.4)

        ebu = parse_ebur128(SAMPLE_AUDIO_STDERR)
        self.assertEqual(ebu["integrated_lufs"], -14.3)
        self.assertEqual(ebu["loudness_range_lu"], 6.8)
        self.assertEqual(ebu["true_peak_dbtp"], -1.2)

    def test_parse_loudnorm_json(self) -> None:
        ln = parse_loudnorm_json(SAMPLE_LOUDNORM_STDERR)
        self.assertEqual(ln["input_i"], "-18.10")
        self.assertEqual(ln["target_offset"], "0.10")
        with self.assertRaises(RuntimeError):
            parse_loudnorm_json("no json here")

    def test_build_analyze_result_healthy_and_warnings(self) -> None:
        probe = {
            "format": {"duration": "12.5"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "pix_fmt": "yuv420p",
                    "width": 1080,
                    "height": 1920,
                    "r_frame_rate": "30/1",
                    "avg_frame_rate": "30/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "48000",
                    "channels": 2,
                },
            ],
        }
        report = build_analyze_result("take.mp4", probe, audio_stderr=SAMPLE_AUDIO_STDERR)
        self.assertTrue(report["ok"])
        self.assertEqual(report["duration_sec"], 12.5)
        self.assertTrue(report["video"]["is_cfr"])
        self.assertFalse(report["audio"]["is_silent"])
        self.assertEqual(report["warnings"], [])

        silent_stderr = """\
mean_volume: -91.0 dB
max_volume: -72.0 dB
Channel: 1
RMS level dB: -75.0
Channel: 2
RMS level dB: -82.5
Overall
"""
        warn_report = build_analyze_result("silent.mp4", probe, audio_stderr=silent_stderr)
        self.assertTrue(warn_report["audio"]["is_silent"])
        self.assertEqual(len(warn_report["warnings"]), 2)

    def test_missing_binary_raises_explicit_error(self) -> None:
        with self.assertRaises(MissingBinaryError):
            require_binary("definitely-not-a-real-binary-xyz")


class TestReelsCommands(unittest.TestCase):
    def test_crop_filter_and_cmd(self) -> None:
        vf = build_crop_9x16_filter(1080, 1920, anchor="center")
        self.assertIn("scale=1080:1920", vf)
        self.assertIn("setsar=1", vf)
        cmd = build_crop_cmd("in.mp4", "out.mp4", fps=30)
        self.assertIn("-fps_mode", cmd)
        self.assertIn("cfr", cmd)
        with self.assertRaises(ValueError):
            build_crop_9x16_filter(anchor="diagonal")

    def test_collage_layouts_and_validation(self) -> None:
        c2 = build_collage_cmd(["a.mp4", "b.mp4"], "duo.mp4", layout="2-up")
        self.assertIn("vstack=inputs=2", " ".join(c2))
        c3 = build_collage_cmd(["a.mp4", "b.mp4", "c.mp4"], "trio.mp4", layout="3-up")
        joined3 = " ".join(c3)
        self.assertIn("scale=1080:960", joined3)
        self.assertIn("scale=540:960", joined3)
        self.assertIn("hstack=inputs=2", joined3)
        self.assertIn("vstack=inputs=2", joined3)
        c4 = build_collage_cmd(["a.mp4", "b.mp4", "c.mp4", "d.mp4"], "quad.mp4", layout="2x2")
        self.assertEqual(" ".join(c4).count("scale=540:960"), 4)

        with self.assertRaises(ValueError):
            build_collage_cmd(["a.mp4"], "bad.mp4", layout="2-up")
        with self.assertRaises(ValueError):
            build_collage_cmd(["a.mp4", "b.mp4"], "bad.mp4", layout="4x4")

    def test_swap_normalize_offset_sign_convention(self) -> None:
        ln = parse_loudnorm_json(SAMPLE_LOUDNORM_STDERR)
        # Positive offset => video lags behind master => trim video head
        pos_cmd = build_swap_normalize_cmd(
            "cam.mp4",
            "out.mp4",
            audio_path="master.wav",
            offset_ms=125.0,
            loudnorm_stats=ln,
        )
        cam_idx = pos_cmd.index("cam.mp4")
        self.assertEqual(pos_cmd[cam_idx - 3 : cam_idx], ["-ss", "0.125000", "-i"])
        self.assertIn("loudnorm=I=-14.0:TP=-1.0:LRA=11.0:", " ".join(pos_cmd))

        # Negative offset => audio lags behind video => trim audio head
        neg_cmd = build_swap_normalize_cmd(
            "cam.mp4",
            "out.mp4",
            audio_path="master.wav",
            offset_ms=-250.0,
        )
        wav_idx = neg_cmd.index("master.wav")
        self.assertEqual(neg_cmd[wav_idx - 3 : wav_idx], ["-ss", "0.250000", "-i"])

    def test_estimate_offset_missing_numpy_guidance(self) -> None:
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "numpy":
                raise ImportError("mocked missing numpy")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=fake_import):
            with self.assertRaises(RuntimeError) as ctx:
                estimate_offset_ms([0.0, 1.0], [0.0, 1.0])
        self.assertIn("numpy", str(ctx.exception))
        self.assertIn("--offset-ms", str(ctx.exception))

    def test_estimate_offset_accuracy_when_numpy_available(self) -> None:
        try:
            import numpy as np  # type: ignore[import-not-found]
        except ImportError:
            self.skipTest("optional numpy not installed")

        sr = 48_000
        t = np.arange(sr, dtype=np.float64) / sr
        burst = np.sin(2.0 * math.pi * 1000.0 * t) * np.exp(-((t - 0.25) / 0.01) ** 2)
        lag_samples = int(0.050 * sr)  # +50.0 ms video lag
        video_scratch = np.zeros_like(burst)
        video_scratch[lag_samples:] = burst[:-lag_samples]
        est_ms, conf = estimate_offset_ms(video_scratch, burst, sr=sr)
        self.assertAlmostEqual(est_ms, 50.0, delta=0.5)
        self.assertGreater(conf, 5.0)


class TestReelsCLI(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(BIN_CLI), *args], capture_output=True, text=True, check=False)

    def test_cli_dry_run_commands(self) -> None:
        r_sync = self._run(
            "reels", "sync",
            "--video", "cam.mp4",
            "--audio", "master.wav",
            "--out", "synced.mp4",
            "--offset-ms", "120.0",
            "--dry-run", "--json",
        )
        self.assertEqual(r_sync.returncode, 0, r_sync.stderr)
        sdata = json.loads(r_sync.stdout)
        self.assertTrue(sdata["dry_run"])
        self.assertEqual(sdata["estimated_offset_ms"], 120.0)
        self.assertEqual(sdata["video_trim_sec"], 0.12)

        r_crop = self._run("reels", "crop", "--input", "wide.mp4", "--out", "vert.mp4", "--dry-run", "--json")
        self.assertEqual(r_crop.returncode, 0, r_crop.stderr)
        self.assertIn("scale=1080:1920", " ".join(json.loads(r_crop.stdout)["cmd"]))

        r_col = self._run(
            "reels", "collage",
            "--layout", "3-up",
            "--inputs", "a.mp4", "b.mp4", "c.mp4",
            "--out", "trio.mp4",
            "--dry-run", "--json",
        )
        self.assertEqual(r_col.returncode, 0, r_col.stderr)
        self.assertEqual(json.loads(r_col.stdout)["layout"], "3-up")


if __name__ == "__main__":
    unittest.main()
