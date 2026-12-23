"""Reels vertical video analysis, sync, loudness, crop, and collage helpers.

Core module uses Python 3 stdlib only. External binaries (`ffmpeg`, `ffprobe`)
are invoked via `subprocess.run([...])` with explicit missing-binary errors.
FFT cross-correlation optionally imports `numpy` lazily inside `estimate_offset_ms`.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Sequence

DEFAULT_SAMPLE_RATE = 48_000
DEFAULT_TARGET_LUFS = -14.0
DEFAULT_TRUE_PEAK_DBTP = -1.0
DEFAULT_LRA = 11.0
DEFAULT_FPS = 30
DEFAULT_SILENCE_FLOOR_DB = -60.0

COLLAGE_INPUT_COUNTS: dict[str, int] = {
    "2-up": 2,
    "3-up": 3,
    "2x2": 4,
}


class MissingBinaryError(RuntimeError):
    """Raised when a required external CLI (`ffmpeg`, `ffprobe`) is not on PATH."""


def require_binary(name: str) -> str:
    """Resolve ``name`` on PATH or raise :class:`MissingBinaryError`."""
    resolved = shutil.which(name)
    if not resolved:
        raise MissingBinaryError(
            f"Required binary '{name}' not found on PATH. "
            f"Install {name} using your system package manager and re-run."
        )
    return resolved


def parse_rate(rate_str: str) -> float:
    """Parse an ``ffprobe`` fractional rate string like ``'30000/1001'``."""
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        den_f = float(den)
        return float(num) / den_f if den_f else 0.0
    return float(rate_str)


# ---------------------------------------------------------------------------
# ffmpeg / ffprobe stderr parsers (pure functions for easy unit testing)
# ---------------------------------------------------------------------------


def parse_volumedetect(stderr: str) -> dict[str, float | None]:
    """Extract ``mean_volume_db`` and ``max_volume_db`` from ffmpeg ``volumedetect`` output."""

    def _grab(label: str) -> float | None:
        m = re.search(rf"{label}:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dB", stderr)
        if not m:
            return None
        val = m.group(1)
        if val == "-inf":
            return None
        return float(val)

    return {
        "mean_volume_db": _grab("mean_volume"),
        "max_volume_db": _grab("max_volume"),
    }


def parse_astats(stderr: str) -> dict[str, Any]:
    """Extract per-channel L/R RMS and peak dB from ffmpeg ``astats`` output."""
    channels: dict[int, dict[str, float | None]] = {}
    current_ch: int | None = None

    for line in stderr.splitlines():
        ch_match = re.search(r"Channel:\s*(\d+)", line)
        if ch_match:
            current_ch = int(ch_match.group(1))
            channels.setdefault(current_ch, {"rms_level_db": None, "peak_level_db": None})
            continue
        if re.search(r"\bOverall\b", line):
            current_ch = None
            continue
        if current_ch is None:
            continue
        rms_m = re.search(r"RMS level dB:\s*(-?(?:\d+(?:\.\d+)?|inf))", line)
        if rms_m:
            raw = rms_m.group(1)
            channels[current_ch]["rms_level_db"] = None if raw in ("-inf", "inf") else float(raw)
        peak_m = re.search(r"Peak level dB:\s*(-?(?:\d+(?:\.\d+)?|inf))", line)
        if peak_m:
            raw = peak_m.group(1)
            channels[current_ch]["peak_level_db"] = None if raw in ("-inf", "inf") else float(raw)

    left_rms = channels.get(1, {}).get("rms_level_db")
    right_rms = channels.get(2, {}).get("rms_level_db")
    lr_balance_db: float | None = None
    if left_rms is not None and right_rms is not None:
        lr_balance_db = round(left_rms - right_rms, 2)

    return {
        "channels": {str(k): v for k, v in sorted(channels.items())},
        "left_rms_db": left_rms,
        "right_rms_db": right_rms,
        "lr_balance_db": lr_balance_db,
    }


def parse_ebur128(stderr: str) -> dict[str, float | None]:
    """Extract Integrated LUFS, LRA, and True Peak dBTP from ffmpeg ``ebur128=peak=true``."""

    # Focus on the Summary block when present to avoid matching per-frame lines.
    summary_idx = stderr.rfind("Summary:")
    block = stderr[summary_idx:] if summary_idx != -1 else stderr

    def _grab_in_block(pattern: str) -> float | None:
        matches = re.findall(pattern, block)
        if not matches:
            return None
        raw = matches[-1]
        if raw in ("-inf", "inf"):
            return None
        return float(raw)

    return {
        "integrated_lufs": _grab_in_block(r"I:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*LUFS")
        if summary_idx != -1
        else None,
        "loudness_range_lu": _grab_in_block(r"LRA:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*LU")
        if summary_idx != -1
        else None,
        "true_peak_dbtp": _grab_in_block(r"Peak:\s*(-?(?:\d+(?:\.\d+)?|inf))\s*dBFS")
        if summary_idx != -1
        else None,
    }


def parse_loudnorm_json(stderr: str) -> dict[str, Any]:
    """Extract ``loudnorm`` pass-1 JSON object from ffmpeg stderr."""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, flags=re.DOTALL)
    if not matches:
        raise RuntimeError(f"Failed to parse loudnorm pass-1 JSON from stderr:\n{stderr[-800:]}")
    return json.loads(matches[-1])


# ---------------------------------------------------------------------------
# Take analyzer
# ---------------------------------------------------------------------------


def ffprobe_media(path: str | Path) -> dict[str, Any]:
    """Run ``ffprobe`` on ``path`` and return parsed format + streams JSON."""
    ffprobe = require_binary("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def probe_duration(path: str | Path) -> float:
    """Return media duration in seconds via ``ffprobe``."""
    ffprobe = require_binary("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def build_analyze_result(
    path: str | Path,
    probe: dict[str, Any],
    *,
    audio_stderr: str = "",
    silence_floor_db: float = DEFAULT_SILENCE_FLOOR_DB,
    lr_imbalance_warn_db: float = 3.0,
) -> dict[str, Any]:
    """Assemble structured take-analysis report from ``ffprobe`` JSON + ffmpeg stderr."""
    streams = probe.get("streams", [])
    fmt = probe.get("format", {})
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration_sec = round(float(fmt.get("duration", 0.0) or 0.0), 3)

    video: dict[str, Any] | None = None
    if v_stream:
        r_fps = parse_rate(str(v_stream.get("r_frame_rate", "0/1")))
        avg_fps = parse_rate(str(v_stream.get("avg_frame_rate", "0/1")))
        video = {
            "codec": v_stream.get("codec_name"),
            "pix_fmt": v_stream.get("pix_fmt"),
            "width": v_stream.get("width"),
            "height": v_stream.get("height"),
            "r_frame_rate": v_stream.get("r_frame_rate"),
            "avg_frame_rate": v_stream.get("avg_frame_rate"),
            "fps": round(avg_fps or r_fps, 3),
            "is_cfr": abs(r_fps - avg_fps) < 0.05 if (r_fps and avg_fps) else False,
        }

    audio: dict[str, Any] | None = None
    warnings: list[str] = []
    if a_stream:
        vol = parse_volumedetect(audio_stderr)
        astats = parse_astats(audio_stderr)
        ebu = parse_ebur128(audio_stderr)
        mean_db = vol["mean_volume_db"]
        max_db = vol["max_volume_db"]
        is_silent = (max_db is None) or (mean_db is None) or (max_db <= silence_floor_db)
        if is_silent:
            warnings.append(
                f"Audio appears silent (max_volume_db={max_db}, floor={silence_floor_db} dBFS)"
            )
        bal = astats["lr_balance_db"]
        if bal is not None and abs(bal) > lr_imbalance_warn_db:
            warnings.append(f"Stereo L/R imbalance detected ({bal:+.2f} dB)")
        audio = {
            "codec": a_stream.get("codec_name"),
            "sample_rate": int(a_stream.get("sample_rate", 0) or 0),
            "channels": int(a_stream.get("channels", 0) or 0),
            "volumedetect": vol,
            "astats": astats,
            "ebur128": ebu,
            "is_silent": is_silent,
            "silence_floor_db": silence_floor_db,
        }
    else:
        warnings.append("No audio stream present")

    return {
        "ok": True,
        "path": str(path),
        "duration_sec": duration_sec,
        "video": video,
        "audio": audio,
        "warnings": warnings,
    }


def analyze_take(
    path: str | Path,
    *,
    silence_floor_db: float = DEFAULT_SILENCE_FLOOR_DB,
) -> dict[str, Any]:
    """Analyze a video or audio take via ``ffprobe`` + ``ffmpeg`` audio filters."""
    probe = ffprobe_media(path)
    has_audio = any(s.get("codec_type") == "audio" for s in probe.get("streams", []))
    audio_stderr = ""
    if has_audio:
        ffmpeg = require_binary("ffmpeg")
        cmd = [
            ffmpeg,
            "-v",
            "info",
            "-i",
            str(path),
            "-vn",
            "-af",
            "volumedetect,astats=metadata=1:reset=0,ebur128=peak=true",
            "-f",
            "null",
            "-",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        audio_stderr = res.stderr
    return build_analyze_result(
        path,
        probe,
        audio_stderr=audio_stderr,
        silence_floor_db=silence_floor_db,
    )


# ---------------------------------------------------------------------------
# Audio-to-video FFT sync helper (optional numpy)
# ---------------------------------------------------------------------------


def _import_numpy() -> Any:
    try:
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional dependency 'numpy' is required for automatic FFT audio-to-video sync. "
            "Install numpy in your Python environment, or pass --offset-ms explicitly to bypass FFT."
        ) from exc
    return np


def extract_mono_f32(path: str | Path, sr: int = DEFAULT_SAMPLE_RATE) -> Any:
    """Decode audio stream to mono float32 numpy array via ``ffmpeg``."""
    np = _import_numpy()
    ffmpeg = require_binary("ffmpeg")
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "f32le",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, check=True)
    return np.frombuffer(res.stdout, dtype=np.float32).copy()


def estimate_offset_ms(
    video_scratch: Any,
    master: Any,
    sr: int = DEFAULT_SAMPLE_RATE,
) -> tuple[float, float]:
    """FFT cross-correlation (300-4000 Hz room-mic band weighted).

    Sign convention:
      ``estimated_offset_ms > 0`` => video scratch audio lags behind master audio.
    Returns ``(estimated_offset_ms, peak_to_rms_confidence)``.
    """
    np = _import_numpy()
    a = np.asarray(video_scratch, dtype=np.float64)
    b = np.asarray(master, dtype=np.float64)
    a = a - np.mean(a)
    b = b - np.mean(b)

    n_lin = len(a) + len(b) - 1
    n_fft = 1 << n_lin.bit_length()

    fa = np.fft.rfft(a, n=n_fft)
    fb = np.fft.rfft(b, n=n_fft)

    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    band = ((freqs >= 300.0) & (freqs <= 4000.0)).astype(np.float64)

    cc = np.fft.irfft(fa * np.conj(fb) * band, n=n_fft)
    peak_idx = int(np.argmax(cc))
    lag_samples = peak_idx if peak_idx < (n_fft // 2) else peak_idx - n_fft

    rms = float(np.sqrt(np.mean(cc * cc))) + 1e-12
    confidence = float(cc[peak_idx] / rms)
    return (lag_samples / sr) * 1000.0, confidence


# ---------------------------------------------------------------------------
# Filter & command builders (9:16 crop, collage, loudness swap/normalize)
# ---------------------------------------------------------------------------


def build_crop_9x16_filter(
    width: int = 1080,
    height: int = 1920,
    *,
    anchor: str = "center",
) -> str:
    """Return an ffmpeg video filter cropping/scaling any aspect ratio cleanly to WxH."""
    if anchor not in ("center", "top", "bottom", "left", "right"):
        raise ValueError(f"Unsupported anchor: {anchor!r}")
    crop_w = f"min(iw\\,ih*{width}/{height})"
    crop_h = f"min(ih\\,iw*{height}/{width})"
    if anchor == "left":
        x_expr, y_expr = "0", f"(ih-{crop_h})/2"
    elif anchor == "right":
        x_expr, y_expr = f"iw-{crop_w}", f"(ih-{crop_h})/2"
    elif anchor == "top":
        x_expr, y_expr = f"(iw-{crop_w})/2", "0"
    elif anchor == "bottom":
        x_expr, y_expr = f"(iw-{crop_w})/2", f"ih-{crop_h}"
    else:
        x_expr, y_expr = f"(iw-{crop_w})/2", f"(ih-{crop_h})/2"
    return f"crop={crop_w}:{crop_h}:{x_expr}:{y_expr},scale={width}:{height},setsar=1"


def build_loudnorm_pass1_cmd(
    audio_path: str | Path,
    *,
    offset_sec: float = 0.0,
    duration_sec: float | None = None,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    true_peak_dbtp: float = DEFAULT_TRUE_PEAK_DBTP,
    lra: float = DEFAULT_LRA,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build pass-1 EBU R128 ``loudnorm`` measurement command."""
    cmd = [ffmpeg_bin, "-v", "info"]
    if offset_sec > 0.0:
        cmd += ["-ss", f"{offset_sec:.6f}"]
    cmd += ["-i", str(audio_path)]
    if duration_sec is not None:
        cmd += ["-t", f"{duration_sec:.6f}"]
    cmd += [
        "-vn",
        "-af",
        f"loudnorm=I={target_lufs}:TP={true_peak_dbtp}:LRA={lra}:print_format=json",
        "-f",
        "null",
        "-",
    ]
    return cmd


def build_swap_normalize_cmd(
    video_path: str | Path,
    out_path: str | Path,
    *,
    audio_path: str | Path | None = None,
    offset_ms: float = 0.0,
    duration_sec: float | None = None,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    true_peak_dbtp: float = DEFAULT_TRUE_PEAK_DBTP,
    lra: float = DEFAULT_LRA,
    fps: int = DEFAULT_FPS,
    width: int = 1080,
    height: int = 1920,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    trim_pre_roll_sec: float = 0.0,
    loudnorm_stats: dict[str, Any] | None = None,
    encoder: str = "libx264",
    crf: int = 18,
    preset: str = "medium",
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build ffmpeg command to swap audio (optional), align via head-trim, crop 9:16, and loudnorm."""
    offset_sec = offset_ms / 1000.0
    video_trim = max(0.0, offset_sec) + max(0.0, trim_pre_roll_sec)
    audio_trim = max(0.0, -offset_sec) + max(0.0, trim_pre_roll_sec)

    if loudnorm_stats:
        ln_filter = (
            f"loudnorm=I={target_lufs}:TP={true_peak_dbtp}:LRA={lra}:"
            f"measured_I={loudnorm_stats['input_i']}:"
            f"measured_TP={loudnorm_stats['input_tp']}:"
            f"measured_LRA={loudnorm_stats['input_lra']}:"
            f"measured_thresh={loudnorm_stats['input_thresh']}:"
            f"offset={loudnorm_stats['target_offset']}:"
            f"linear=true:print_format=summary,"
            f"aresample={sample_rate}"
        )
    else:
        ln_filter = (
            f"loudnorm=I={target_lufs}:TP={true_peak_dbtp}:LRA={lra}:print_format=summary,"
            f"aresample={sample_rate}"
        )

    cmd = [ffmpeg_bin, "-y", "-v", "error"]
    if video_trim > 0.0:
        cmd += ["-ss", f"{video_trim:.6f}"]
    cmd += ["-i", str(video_path)]

    audio_input_idx = 0
    if audio_path is not None:
        if audio_trim > 0.0:
            cmd += ["-ss", f"{audio_trim:.6f}"]
        cmd += ["-i", str(audio_path)]
        audio_input_idx = 1

    if duration_sec is not None:
        cmd += ["-t", f"{duration_sec:.6f}"]

    vf = f"{build_crop_9x16_filter(width, height)},setpts=PTS-STARTPTS"
    af = f"{ln_filter},asetpts=PTS-STARTPTS"
    cmd += [
        "-filter_complex",
        f"[0:v]{vf}[v];[{audio_input_idx}:a]{af}[a]",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-fps_mode",
        "cfr",
        "-r",
        str(fps),
        "-c:v",
        encoder,
    ]
    if encoder == "libx264":
        cmd += ["-crf", str(crf), "-preset", preset]
    cmd += [
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-ar",
        str(sample_rate),
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    return cmd


def build_crop_cmd(
    input_path: str | Path,
    out_path: str | Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = DEFAULT_FPS,
    anchor: str = "center",
    encoder: str = "libx264",
    crf: int = 18,
    preset: str = "medium",
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build ffmpeg command to crop and scale a single clip to vertical 9:16 CFR."""
    vf = build_crop_9x16_filter(width, height, anchor=anchor)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-vf",
        vf,
        "-fps_mode",
        "cfr",
        "-r",
        str(fps),
        "-c:v",
        encoder,
    ]
    if encoder == "libx264":
        cmd += ["-crf", str(crf), "-preset", preset]
    cmd += [
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    return cmd


def build_collage_cmd(
    inputs: Sequence[str | Path],
    out_path: str | Path,
    *,
    layout: str = "2-up",
    width: int = 1080,
    height: int = 1920,
    fps: int = DEFAULT_FPS,
    audio_index: int = 0,
    encoder: str = "libx264",
    crf: int = 18,
    preset: str = "medium",
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build ffmpeg command for vertical 9:16 multi-angle collages (`2-up`, `3-up`, `2x2`)."""
    if layout not in COLLAGE_INPUT_COUNTS:
        raise ValueError(f"Unsupported layout {layout!r}; expected one of {tuple(COLLAGE_INPUT_COUNTS)}")
    expected = COLLAGE_INPUT_COUNTS[layout]
    if len(inputs) != expected:
        raise ValueError(f"Layout {layout!r} requires exactly {expected} inputs, got {len(inputs)}")
    if not (0 <= audio_index < len(inputs)):
        raise ValueError(f"audio_index {audio_index} out of range for {len(inputs)} inputs")
    if width % 2 != 0 or height % 2 != 0:
        raise ValueError(f"Collage dimensions must be even, got {width}x{height}")

    half_w = width // 2
    half_h = height // 2

    cmd = [ffmpeg_bin, "-y", "-v", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]

    if layout == "2-up":
        fc = (
            f"[0:v]{build_crop_9x16_filter(width, half_h)}[v0];"
            f"[1:v]{build_crop_9x16_filter(width, half_h)}[v1];"
            f"[v0][v1]vstack=inputs=2[v]"
        )
    elif layout == "3-up":
        fc = (
            f"[0:v]{build_crop_9x16_filter(width, half_h)}[top];"
            f"[1:v]{build_crop_9x16_filter(half_w, half_h)}[bl];"
            f"[2:v]{build_crop_9x16_filter(half_w, half_h)}[br];"
            f"[bl][br]hstack=inputs=2[bot];"
            f"[top][bot]vstack=inputs=2[v]"
        )
    else:  # 2x2
        fc = (
            f"[0:v]{build_crop_9x16_filter(half_w, half_h)}[tl];"
            f"[1:v]{build_crop_9x16_filter(half_w, half_h)}[tr];"
            f"[2:v]{build_crop_9x16_filter(half_w, half_h)}[bl];"
            f"[3:v]{build_crop_9x16_filter(half_w, half_h)}[br];"
            f"[tl][tr]hstack=inputs=2[top];"
            f"[bl][br]hstack=inputs=2[bot];"
            f"[top][bot]vstack=inputs=2[v]"
        )

    cmd += [
        "-filter_complex",
        fc,
        "-map",
        "[v]",
        "-map",
        f"{audio_index}:a?",
        "-shortest",
        "-fps_mode",
        "cfr",
        "-r",
        str(fps),
        "-c:v",
        encoder,
    ]
    if encoder == "libx264":
        cmd += ["-crf", str(crf), "-preset", preset]
    cmd += [
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-ar",
        str(DEFAULT_SAMPLE_RATE),
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    return cmd


# ---------------------------------------------------------------------------
# Runners (with dry-run support)
# ---------------------------------------------------------------------------


def sync_audio_video(
    video_path: str | Path,
    audio_path: str | Path,
    out_path: str | Path | None = None,
    *,
    offset_ms: float | None = None,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    true_peak_dbtp: float = DEFAULT_TRUE_PEAK_DBTP,
    fps: int = DEFAULT_FPS,
    trim_pre_roll_sec: float = 0.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Estimate offset (FFT unless ``offset_ms`` given) and optionally render synced MP4."""
    confidence: float | None = None
    if offset_ms is None:
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "sign_convention": "positive estimated_offset_ms means video scratch audio lags behind master audio",
                "note": "Pass --offset-ms to preview exact ffmpeg trim command in dry-run mode.",
            }
        v_mono = extract_mono_f32(video_path, DEFAULT_SAMPLE_RATE)
        a_mono = extract_mono_f32(audio_path, DEFAULT_SAMPLE_RATE)
        offset_ms, confidence = estimate_offset_ms(v_mono, a_mono, DEFAULT_SAMPLE_RATE)

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": dry_run,
        "sign_convention": "positive estimated_offset_ms means video scratch audio lags behind master audio",
        "estimated_offset_ms": round(float(offset_ms), 4),
        "confidence_peak_to_rms": round(confidence, 2) if confidence is not None else None,
        "target_lufs": target_lufs,
        "true_peak_dbtp": true_peak_dbtp,
        "fps": fps,
    }

    if out_path is None:
        return result

    return {
        **result,
        **swap_and_normalize(
            video_path,
            out_path,
            audio_path=audio_path,
            offset_ms=float(offset_ms),
            target_lufs=target_lufs,
            true_peak_dbtp=true_peak_dbtp,
            fps=fps,
            trim_pre_roll_sec=trim_pre_roll_sec,
            dry_run=dry_run,
        ),
    }


def swap_and_normalize(
    video_path: str | Path,
    out_path: str | Path,
    *,
    audio_path: str | Path | None = None,
    offset_ms: float = 0.0,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    true_peak_dbtp: float = DEFAULT_TRUE_PEAK_DBTP,
    lra: float = DEFAULT_LRA,
    fps: int = DEFAULT_FPS,
    width: int = 1080,
    height: int = 1920,
    trim_pre_roll_sec: float = 0.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run two-pass EBU R128 loudness normalization + optional audio swap."""
    audio_src = audio_path if audio_path is not None else video_path
    offset_sec = offset_ms / 1000.0
    video_trim = max(0.0, offset_sec) + max(0.0, trim_pre_roll_sec)
    audio_trim = max(0.0, -offset_sec) + max(0.0, trim_pre_roll_sec)

    if dry_run:
        p1_cmd = build_loudnorm_pass1_cmd(
            audio_src,
            offset_sec=audio_trim,
            target_lufs=target_lufs,
            true_peak_dbtp=true_peak_dbtp,
            lra=lra,
        )
        p2_cmd = build_swap_normalize_cmd(
            video_path,
            out_path,
            audio_path=audio_path,
            offset_ms=offset_ms,
            target_lufs=target_lufs,
            true_peak_dbtp=true_peak_dbtp,
            lra=lra,
            fps=fps,
            width=width,
            height=height,
            trim_pre_roll_sec=trim_pre_roll_sec,
        )
        return {
            "ok": True,
            "dry_run": True,
            "out": str(out_path),
            "video_trim_sec": round(video_trim, 6),
            "audio_trim_sec": round(audio_trim, 6),
            "pass1_cmd": p1_cmd,
            "pass2_cmd": p2_cmd,
        }

    ffmpeg = require_binary("ffmpeg")
    video_dur = probe_duration(video_path)
    audio_dur = probe_duration(audio_src)
    aligned_dur = min(video_dur - video_trim, audio_dur - audio_trim)
    if aligned_dur <= 0.1:
        raise ValueError(f"Aligned duration too short ({aligned_dur:.3f}s)")

    p1_cmd = build_loudnorm_pass1_cmd(
        audio_src,
        offset_sec=audio_trim,
        duration_sec=aligned_dur,
        target_lufs=target_lufs,
        true_peak_dbtp=true_peak_dbtp,
        lra=lra,
        ffmpeg_bin=ffmpeg,
    )
    p1_res = subprocess.run(p1_cmd, capture_output=True, text=True, check=True)
    ln1 = parse_loudnorm_json(p1_res.stderr)

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    p2_cmd = build_swap_normalize_cmd(
        video_path,
        out_p,
        audio_path=audio_path,
        offset_ms=offset_ms,
        duration_sec=aligned_dur,
        target_lufs=target_lufs,
        true_peak_dbtp=true_peak_dbtp,
        lra=lra,
        fps=fps,
        width=width,
        height=height,
        trim_pre_roll_sec=trim_pre_roll_sec,
        loudnorm_stats=ln1,
        ffmpeg_bin=ffmpeg,
    )
    subprocess.run(p2_cmd, capture_output=True, text=True, check=True)
    return {
        "ok": True,
        "dry_run": False,
        "out": str(out_p),
        "video_trim_sec": round(video_trim, 6),
        "audio_trim_sec": round(audio_trim, 6),
        "aligned_duration_sec": round(aligned_dur, 4),
        "loudnorm_pass1": ln1,
    }


def render_crop(
    input_path: str | Path,
    out_path: str | Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = DEFAULT_FPS,
    anchor: str = "center",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Crop a clip to vertical 9:16 CFR (or emit command in dry-run mode)."""
    ffmpeg_bin = "ffmpeg" if dry_run else require_binary("ffmpeg")
    cmd = build_crop_cmd(
        input_path,
        out_path,
        width=width,
        height=height,
        fps=fps,
        anchor=anchor,
        ffmpeg_bin=ffmpeg_bin,
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "out": str(out_path), "cmd": cmd}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return {"ok": True, "dry_run": False, "out": str(out_path), "cmd": cmd}


def render_collage(
    inputs: Sequence[str | Path],
    out_path: str | Path,
    *,
    layout: str = "2-up",
    width: int = 1080,
    height: int = 1920,
    fps: int = DEFAULT_FPS,
    audio_index: int = 0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Render a vertical 9:16 collage (`2-up`, `3-up`, `2x2`) or emit command in dry-run mode."""
    ffmpeg_bin = "ffmpeg" if dry_run else require_binary("ffmpeg")
    cmd = build_collage_cmd(
        inputs,
        out_path,
        layout=layout,
        width=width,
        height=height,
        fps=fps,
        audio_index=audio_index,
        ffmpeg_bin=ffmpeg_bin,
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "layout": layout, "out": str(out_path), "cmd": cmd}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return {"ok": True, "dry_run": False, "layout": layout, "out": str(out_path), "cmd": cmd}
