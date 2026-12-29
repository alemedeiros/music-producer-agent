"""M-VAVE TANK-B (Bass) headless automation helpers (pure Python 3 stdlib).

Covers:
- Hardware discovery (USB `0x4C4A:0xC755` via `ioreg`, CoreAudio via
  `system_profiler SPAudioDataType`, CoreMIDI via optional `build/midi-bridge`,
  `M-EFCS.app` detection, and `M-Flasher.app` safety warning) with mandatory
  USB serial & signature redaction.
- Slot <-> Program Change conversion (`1A`..`9D` <-> `0..35`).
- Pure-stdlib RIFF/WAVE PCM24 IR validation (`44.1 kHz / 24-bit / mono / 1024`)
  and `ffmpeg` IR conversion (never overwrites source).
- `preset_bank_map.json` validation (36 slots, `TYPE 1..9`, `IR 0..8`, Tank-B
  `MOD`/`SPACE` zones, rejects Tank-G tokens) and Markdown cheat-sheet renderer.
- Backing-track QA reusing `reels.py` (`ffprobe` + `volumedetect`/`ebur128`).
- Dry-run-default `midi-pc` / read-only `midi-list` & `midi-monitor` wrappers
  around `build/midi-bridge`. ZERO SysEx/OTA/BLE/firmware write code paths.
"""

from __future__ import annotations

import hashlib
import json
import math
import plistlib
from pathlib import Path
import platform
import re
import struct
import subprocess
from typing import Any, Mapping, Sequence

from .reels import MissingBinaryError, analyze_take, ffprobe_media, require_binary

# ---------------------------------------------------------------------------
# Hardware & format constants (verified for M-VAVE TANK-B Bass)
# ---------------------------------------------------------------------------

JIELI_VID = 0x4C4A
JIELI_PID_COMPOSITE = 0xC755

TANKB_IR_SAMPLE_RATE = 44100
TANKB_IR_BIT_DEPTH = 24
TANKB_IR_CHANNELS = 1
TANKB_IR_SAMPLES = 1024

TANKB_BANKS = 9
TANKB_PATCHES: tuple[str, ...] = ("A", "B", "C", "D")
TANKB_TOTAL_SLOTS = TANKB_BANKS * len(TANKB_PATCHES)

# Generation A: official "TANK-B NEW PRESET" (TANK-B_en.pdf, AM4 / V100 line)
TANKB_AMP_GEN_A: dict[int, str] = {
    1: "1AgDb750_BS (Aguilar DB750)",
    2: "2ApSVT_BS (AMPEG SVT400T)",
    3: "3FenRum_BS (Fender Rumble100)",
    4: "4MarkLm_BS (Markbass LittleMark250)",
    5: "5OrgAd_BS (Orange AD200B)",
    6: "6PjBuddy_BS (Phil Jones Bass Buddy)",
    7: "7Tc21Vt_BS (Tech21 VT Bass 500)",
    8: "8DgXu_BS (Darkglass X Ultra)",
    9: "9Mar50_BS (Marshall 50 Bass)",
}

# Generation B: original manual (TANK-B-Z.pdf p. 6, early factory bank)
TANKB_AMP_GEN_B: dict[int, str] = {
    1: "Alembic F-1X 686",
    2: "Markbass TA501 w412",
    3: "TR-TradClean-Scoop",
    4: "G800K",
    5: "ADA Bass Tube",
    6: "AMP BH420B HEAD",
    7: "GK Backline 600",
    8: "Markbass LMV Flat",
    9: "Sansamp RBI",
}

TANKB_CAB_GEN_A: dict[int, str] = {
    0: "OFF (Direct / DI)",
    1: "1Agula410 (Aguilar DB 410 / SM57)",
    2: "2AmpgSVT410 (8x10 Ampeg Heritage SVT-810HLF / U87)",
    3: "3DavEendD410 (Eden David 410 / MD421)",
    4: "4DgD210C (Darkglass DG210C / U87)",
    5: "5FdBman410 (Fender Bassman 410 / SM57)",
    6: "6GKRB410 (GK 410RBH 410 / U87)",
    7: "7MbSubway210 (MesaBoogie Subway 210 / SM57)",
    8: "8OgOBC212 (Orange OBC212 / M160)",
}

TANKB_CAB_GEN_B: dict[int, str] = {
    0: "IR CAB OFF",
    1: "Jensen 10 4050 (4x10)",
    2: "Studio 22 441 Edge (4x10)",
    3: "Ampeg SVT-410HE (4x10)",
    4: "Aguilar DIS25 (4x10)",
    5: "TP5 PV 421 (4x10)",
    6: "EDEN E300 (4x10)",
    7: "Work 15 4050 (4x10)",
    8: "Fender Bassman (4x10)",
}

TANKB_MOD_ZONES: tuple[str, ...] = ("OFF", "CHORUS", "PHASER", "PITCH")
TANKB_SPACE_ZONES: tuple[str, ...] = ("OFF", "DELAY", "REVERB", "DELAY+REVERB")

# Tank-G guitar-only tokens rejected in Tank-B bank maps
TANKG_FORBIDDEN_TOKENS: tuple[str, ...] = ("tremolo", "room", "spring", "cloud")
_TANKG_TOKEN_RE = re.compile(
    r"\b(" + "|".join(re.escape(tok) for tok in TANKG_FORBIDDEN_TOKENS) + r")\b",
    flags=re.IGNORECASE,
)

_SLOT_RE = re.compile(r"^([1-9])([A-D])$")
_BACKING_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a"}
_AUDIO_PCM_FORMAT = 1
_PCM24_FULL_SCALE = (1 << 23) - 1  # 8_388_607


# ---------------------------------------------------------------------------
# Slot <-> Program Change conversion
# ---------------------------------------------------------------------------


def slot_to_pc(slot: str) -> int:
    """Convert a Tank-B bank slot (``'1A'``..``'9D'``) to MIDI Program Change ``0..35``."""
    if not isinstance(slot, str):
        raise ValueError(f"Slot must be a string like '1A', got {slot!r}")
    norm = slot.strip().upper()
    m = _SLOT_RE.match(norm)
    if not m:
        raise ValueError(
            f"Invalid Tank-B slot {slot!r}; expected bank 1-{TANKB_BANKS} and patch A-D (e.g. '1A'..'9D')"
        )
    bank_idx = int(m.group(1)) - 1
    patch_idx = TANKB_PATCHES.index(m.group(2))
    return bank_idx * len(TANKB_PATCHES) + patch_idx


def pc_to_slot(pc: int) -> str:
    """Convert a MIDI Program Change ``0..35`` to a Tank-B bank slot (``'1A'``..``'9D'``)."""
    if isinstance(pc, bool) or not isinstance(pc, int) or not (0 <= pc < TANKB_TOTAL_SLOTS):
        raise ValueError(
            f"Invalid Tank-B Program Change {pc!r}; expected integer 0..{TANKB_TOTAL_SLOTS - 1}"
        )
    bank = (pc // len(TANKB_PATCHES)) + 1
    patch = TANKB_PATCHES[pc % len(TANKB_PATCHES)]
    return f"{bank}{patch}"


# ---------------------------------------------------------------------------
# Hardware & software discovery (strictly read-only, serial-redacted)
# ---------------------------------------------------------------------------


def redact_serial(serial: str | None) -> str | None:
    """Return a non-reversible redacted tag for a raw USB serial number."""
    if not serial:
        return None
    digest = hashlib.sha256(serial.encode("utf-8")).hexdigest()[:8]
    return f"[REDACTED:{digest}]"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _midi_bridge_path() -> Path:
    return _repo_root() / "build" / "midi-bridge"


def parse_ioreg_usb(
    stdout: str,
    *,
    vid: int = JIELI_VID,
    pid: int = JIELI_PID_COMPOSITE,
) -> list[dict[str, Any]]:
    """Parse ``ioreg -r -c IOUSBHostDevice -l -w 0`` output for matching USB devices.

    Raw serial numbers and raw ``UsbDeviceSignature`` blobs (which embed the
    serial in hex) are stripped and replaced with redacted hashes.
    """
    blocks = re.split(r"(?=\+-o\s+)", stdout)
    devices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def _flush() -> None:
        if current is None:
            return
        if current.get("id_vendor") == vid and current.get("id_product") == pid:
            devices.append(current)

    for block in blocks:
        header_m = re.match(r"\+-o\s+([^<\n]+?)\s+<class\s+([^,>]+)", block)
        if not header_m:
            continue
        node_name = header_m.group(1).strip()
        node_class = header_m.group(2).strip()

        if node_class == "IOUSBHostDevice":
            _flush()

            def _str_prop(key: str) -> str | None:
                m = re.search(rf'"{re.escape(key)}"\s*=\s*"([^"]*)"', block)
                return m.group(1) if m else None

            def _int_prop(key: str) -> int | None:
                m = re.search(rf'"{re.escape(key)}"\s*=\s*(\d+)', block)
                return int(m.group(1)) if m else None

            raw_serial = _str_prop("USB Serial Number") or _str_prop("kUSBSerialNumberString")
            id_vendor = _int_prop("idVendor")
            id_product = _int_prop("idProduct")
            bcd_device = _int_prop("bcdDevice")
            link_speed = _int_prop("UsbLinkSpeed")

            # Check interface triples in UsbDeviceSignature suffix without exposing raw bytes
            has_hid = False
            midi_iface = False
            sig_m = re.search(r'"UsbDeviceSignature"\s*=\s*<([0-9a-fA-F]+)>', block)
            if sig_m:
                sig_hex = sig_m.group(1).lower()
                # Signature ends with 3-byte interface class/subclass/protocol triples after 000000
                tail = sig_hex.split("000000", 1)[-1] if "000000" in sig_hex else ""
                triples = [tail[i : i + 6] for i in range(0, len(tail) - (len(tail) % 6), 6)]
                if any(t.startswith("03") for t in triples):
                    has_hid = True
                if "010300" in triples:
                    midi_iface = True

            current = {
                "node": node_name,
                "vendor_name": _str_prop("USB Vendor Name") or _str_prop("kUSBVendorString"),
                "product_name": _str_prop("USB Product Name") or _str_prop("kUSBProductString"),
                "id_vendor": id_vendor,
                "id_product": id_product,
                "vid_pid": (
                    f"{id_vendor:04x}:{id_product:04x}"
                    if id_vendor is not None and id_product is not None
                    else None
                ),
                "bcd_device": f"0x{bcd_device:04x}" if bcd_device is not None else None,
                "usb_link_speed_bps": link_speed,
                "serial_redacted": redact_serial(raw_serial),
                "usb_exclusive_owner": _str_prop("UsbExclusiveOwner"),
                "has_hid": has_hid,
                "midi_interface_present": midi_iface,
                "interfaces": [],
            }
        elif node_class == "IOUSBHostInterface" and current is not None:
            def _iface_int(key: str) -> int | None:
                m = re.search(rf'"{re.escape(key)}"\s*=\s*(\d+)', block)
                return int(m.group(1)) if m else None

            def _iface_str(key: str) -> str | None:
                m = re.search(rf'"{re.escape(key)}"\s*=\s*"([^"]*)"', block)
                return m.group(1) if m else None

            cls_val = _iface_int("bInterfaceClass")
            sub_val = _iface_int("bInterfaceSubClass")
            proto_val = _iface_int("bInterfaceProtocol")
            if cls_val == 3:
                current["has_hid"] = True
            if cls_val == 1 and sub_val == 3:
                current["midi_interface_present"] = True
            current["interfaces"].append(
                {
                    "number": _iface_int("bInterfaceNumber"),
                    "label": _iface_str("kUSBString"),
                    "class": cls_val,
                    "subclass": sub_val,
                    "protocol": proto_val,
                    "endpoints": _iface_int("bNumEndpoints"),
                    "exclusive_owner": _iface_str("UsbExclusiveOwner"),
                }
            )

    _flush()
    return devices


def parse_coreaudio_devices(stdout: str, *, manufacturer: str = "Jieli") -> list[dict[str, Any]]:
    """Parse ``system_profiler SPAudioDataType -json`` output for matching USB audio devices."""
    if not stdout.strip():
        return []
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return []

    found: list[dict[str, Any]] = []
    mfg_lower = manufacturer.lower()
    for section in data.get("SPAudioDataType", []):
        for item in section.get("_items", []):
            mfg = str(item.get("coreaudio_device_manufacturer", ""))
            name = str(item.get("_name", ""))
            if mfg_lower not in mfg.lower() and "usb-audio" not in name.lower():
                continue
            direction = []
            channels: dict[str, int] = {}
            if "coreaudio_device_input" in item:
                direction.append("input")
                channels["input"] = int(item["coreaudio_device_input"])
            if "coreaudio_device_output" in item:
                direction.append("output")
                channels["output"] = int(item["coreaudio_device_output"])
            found.append(
                {
                    "name": name,
                    "manufacturer": mfg,
                    "direction": "+".join(direction) if direction else "unknown",
                    "channels": channels,
                    "sample_rate": int(item.get("coreaudio_device_srate", 0) or 0),
                    "transport": item.get("coreaudio_device_transport"),
                    "is_default_input": item.get("coreaudio_default_audio_input_device") == "spaudio_yes",
                    "is_default_output": item.get("coreaudio_default_audio_output_device") == "spaudio_yes",
                }
            )
    return found


def _read_app_version(app_path: Path) -> str | None:
    plist_path = app_path / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return None
    try:
        with plist_path.open("rb") as fh:
            info = plistlib.load(fh)
        ver = info.get("CFBundleShortVersionString") or info.get("CFBundleVersion")
        return str(ver) if ver is not None else None
    except Exception:
        return None


def detect_tankb_hardware(
    *,
    ioreg_stdout: str | None = None,
    audio_stdout: str | None = None,
    midi_list_data: dict[str, Any] | None = None,
    mefcs_path: Path | None = None,
    mflasher_path: Path | None = None,
    bridge_path: Path | None = None,
) -> dict[str, Any]:
    """Inspect USB, CoreAudio, CoreMIDI, and companion apps for M-VAVE TANK-B.

    Strictly read-only. Exits cleanly (never raises on missing hardware) so it
    is CI-portable on hosts without a Tank-B attached. Raw USB serial numbers
    and raw ``UsbDeviceSignature`` values are never emitted.
    """
    is_macos = platform.system() == "Darwin"
    warnings: list[str] = []

    if ioreg_stdout is None and is_macos:
        try:
            proc = subprocess.run(
                ["/usr/sbin/ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w", "0"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            ioreg_stdout = proc.stdout if proc.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            ioreg_stdout = ""
    usb_devices = parse_ioreg_usb(ioreg_stdout or "")

    if audio_stdout is None and is_macos:
        try:
            proc = subprocess.run(
                ["/usr/sbin/system_profiler", "SPAudioDataType", "-json"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            audio_stdout = proc.stdout if proc.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            audio_stdout = ""
    audio_devices = parse_coreaudio_devices(audio_stdout or "")

    if len(usb_devices) > 1:
        warnings.append(
            f"Multiple USB 0x{JIELI_VID:04x}:0x{JIELI_PID_COMPOSITE:04x} devices detected "
            f"({len(usb_devices)}). PID is shared across M-VAVE Jieli pedals; specify --uid explicitly."
        )
    if any(d.get("has_hid") for d in usb_devices):
        warnings.append("Unexpected USB-HID interface detected on composite device.")

    bridge = bridge_path if bridge_path is not None else _midi_bridge_path()
    bridge_built = bridge.is_file() and bridge.stat().st_mode & 0o111 != 0
    if midi_list_data is None and bridge_built:
        try:
            proc = subprocess.run(
                [str(bridge), "list", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                midi_list_data = json.loads(proc.stdout)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            midi_list_data = None

    online_jieli_midi: list[dict[str, Any]] = []
    offline_jieli_midi: list[dict[str, Any]] = []
    if isinstance(midi_list_data, dict):
        for dev in midi_list_data.get("devices", []):
            mfg = str(dev.get("manufacturer") or "")
            name = str(dev.get("name") or "")
            if "jieli" in mfg.lower() or "usb composite device" in name.lower():
                if dev.get("offline"):
                    offline_jieli_midi.append(dev)
                else:
                    online_jieli_midi.append(dev)
        if len(online_jieli_midi) > 1:
            warnings.append(
                f"Multiple online Jieli CoreMIDI devices ({len(online_jieli_midi)}); "
                "pass explicit --uid to midi-pc or midi-monitor."
            )
        if offline_jieli_midi:
            warnings.append(
                f"{len(offline_jieli_midi)} stale offline Jieli CoreMIDI device(s) ignored; "
                "tools filter offline == false."
            )

    mefcs = mefcs_path if mefcs_path is not None else Path("/Applications/M-EFCS.app")
    mefcs_installed = mefcs.is_dir()
    mefcs_info: dict[str, Any] = {
        "installed": mefcs_installed,
        "path": str(mefcs),
        "version": _read_app_version(mefcs) if mefcs_installed else None,
    }

    mflasher = mflasher_path if mflasher_path is not None else Path("/Applications/M-Flasher.app")
    mflasher_installed = mflasher.is_dir()
    mflasher_info: dict[str, Any] = {
        "installed": mflasher_installed,
        "path": str(mflasher),
        "compatible_with_tankb": False,
        "warning": None,
    }
    if mflasher_installed:
        msg = (
            "M-Flasher.app is installed but is NOT compatible with Tank-B "
            "(FM-1 / SMK-37 Pro / Elite only). MUST NOT use on Tank-B."
        )
        mflasher_info["warning"] = msg
        warnings.append(msg)

    return {
        "ok": True,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "target_usb_id": {
            "vid": f"0x{JIELI_VID:04x}",
            "pid": f"0x{JIELI_PID_COMPOSITE:04x}",
            "note": "PID shared across multiple M-VAVE Jieli pedals; never auto-send SysEx/writes.",
        },
        "tankb_detected": bool(usb_devices or online_jieli_midi),
        "usb_devices": usb_devices,
        "coreaudio_devices": audio_devices,
        "midi_bridge": {
            "built": bool(bridge_built),
            "path": str(bridge),
            "online_jieli_devices": online_jieli_midi,
            "offline_jieli_count": len(offline_jieli_midi),
        },
        "apps": {
            "m_efcs": mefcs_info,
            "m_flasher": mflasher_info,
        },
        "safety": {
            "sysex_writes_enabled": False,
            "ota_writes_enabled": False,
            "firmware_flash_enabled": False,
            "midi_pc_default_mode": "dry-run",
        },
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Pure-stdlib RIFF/WAVE IR validation & ffmpeg conversion
# ---------------------------------------------------------------------------


def _dbfs(linear: float) -> float | None:
    if linear <= 0.0:
        return None
    return round(20.0 * math.log10(linear), 2)


def _unpack_pcm_samples(data: bytes, bit_depth: int) -> tuple[int, int, float, int]:
    """Return ``(peak_abs, peak_index, rms_norm, clip_count)`` for integer PCM."""
    width = bit_depth // 8
    if width not in (1, 2, 3, 4) or len(data) < width:
        return 0, 0, 0.0, 0

    full_scale = float((1 << (bit_depth - 1)) - 1) if bit_depth > 8 else 127.0
    n_samples = len(data) // width
    peak_abs = 0
    peak_idx = 0
    sum_sq = 0.0
    clip_count = 0

    if width == 3:
        clip_thresh = _PCM24_FULL_SCALE
        for idx in range(n_samples):
            off = idx * 3
            val = data[off] | (data[off + 1] << 8) | (data[off + 2] << 16)
            if val & 0x800000:
                val -= 0x1000000
            av = -val if val < 0 else val
            if av > peak_abs:
                peak_abs = av
                peak_idx = idx
            if av >= clip_thresh:
                clip_count += 1
            norm = val / full_scale
            sum_sq += norm * norm
    elif width == 2:
        clip_thresh = 32767
        for idx, (val,) in enumerate(struct.iter_unpack("<h", data[: n_samples * 2])):
            av = -val if val < 0 else val
            if av > peak_abs:
                peak_abs = av
                peak_idx = idx
            if av >= clip_thresh:
                clip_count += 1
            norm = val / full_scale
            sum_sq += norm * norm
    elif width == 1:
        clip_thresh = 127
        for idx, b in enumerate(data[:n_samples]):
            val = b - 128
            av = -val if val < 0 else val
            if av > peak_abs:
                peak_abs = av
                peak_idx = idx
            if av >= clip_thresh:
                clip_count += 1
            norm = val / full_scale
            sum_sq += norm * norm
    else:  # width == 4 (int32)
        clip_thresh = (1 << 31) - 1
        for idx, (val,) in enumerate(struct.iter_unpack("<i", data[: n_samples * 4])):
            av = -val if val < 0 else val
            if av > peak_abs:
                peak_abs = av
                peak_idx = idx
            if av >= clip_thresh:
                clip_count += 1
            norm = val / full_scale
            sum_sq += norm * norm

    rms_norm = math.sqrt(sum_sq / n_samples) if n_samples else 0.0
    return peak_abs, peak_idx, rms_norm, clip_count


def _parse_riff_wav_file(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"Not a valid RIFF/WAVE file: {path}")

    pos = 12
    fmt_info: dict[str, int] | None = None
    data_bytes = b""
    extra_chunks: list[str] = []

    while pos + 8 <= len(raw):
        chunk_id = raw[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", raw, pos + 4)[0]
        payload_start = pos + 8
        payload_end = payload_start + chunk_size
        if payload_end > len(raw):
            raise ValueError(f"Truncated RIFF chunk {chunk_id!r} in {path}")
        payload = raw[payload_start:payload_end]

        if chunk_id == b"fmt ":
            if chunk_size < 16:
                raise ValueError(f"Invalid fmt chunk size ({chunk_size}) in {path}")
            audio_format, channels, sample_rate, byte_rate, block_align, bits_per_sample = (
                struct.unpack_from("<HHIIHH", payload, 0)
            )
            # Handle WAVE_FORMAT_EXTENSIBLE (0xFFFE) subformat if present
            effective_format = audio_format
            if audio_format == 0xFFFE and chunk_size >= 40:
                effective_format = struct.unpack_from("<H", payload, 24)[0]
            fmt_info = {
                "audio_format": audio_format,
                "effective_format": effective_format,
                "channels": channels,
                "sample_rate": sample_rate,
                "byte_rate": byte_rate,
                "block_align": block_align,
                "bit_depth": bits_per_sample,
            }
        elif chunk_id == b"data":
            data_bytes = payload
        else:
            extra_chunks.append(chunk_id.decode("ascii", errors="replace"))

        pos = payload_end + (chunk_size & 1)

    if fmt_info is None:
        raise ValueError(f"Missing 'fmt ' chunk in {path}")

    block_align = fmt_info["block_align"] or (fmt_info["channels"] * max(1, fmt_info["bit_depth"] // 8))
    frame_count = len(data_bytes) // block_align if block_align else 0
    return {
        "file_bytes": len(raw),
        "data_bytes": len(data_bytes),
        "extra_chunks": extra_chunks,
        **fmt_info,
        "frame_count": frame_count,
        "data": data_bytes,
    }


def _validate_single_ir(path: Path, *, use_ffprobe_fallback: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not path.is_file():
        return {
            "ok": False,
            "path": str(path),
            "errors": [f"File not found: {path}"],
            "warnings": [],
        }

    try:
        info = _parse_riff_wav_file(path)
    except ValueError as exc:
        if use_ffprobe_fallback:
            try:
                probe = ffprobe_media(path)
                stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
                if not stream:
                    raise ValueError("No audio stream in ffprobe output")
                sr = int(stream.get("sample_rate", 0) or 0)
                ch = int(stream.get("channels", 0) or 0)
                bits = int(stream.get("bits_per_sample", 0) or stream.get("bits_per_raw_sample", 0) or 0)
                frames = int(stream.get("duration_ts", 0) or 0)
                codec = str(stream.get("codec_name", ""))
                if codec != "pcm_s24le":
                    errors.append(f"Expected codec pcm_s24le, got {codec!r}")
                if sr != TANKB_IR_SAMPLE_RATE:
                    errors.append(f"Expected sample rate {TANKB_IR_SAMPLE_RATE} Hz, got {sr} Hz")
                if bits != TANKB_IR_BIT_DEPTH:
                    errors.append(f"Expected bit depth {TANKB_IR_BIT_DEPTH}-bit, got {bits}-bit")
                if ch != TANKB_IR_CHANNELS:
                    errors.append(f"Expected {TANKB_IR_CHANNELS} channel (mono), got {ch}")
                if frames != TANKB_IR_SAMPLES:
                    errors.append(f"Expected {TANKB_IR_SAMPLES} frames, got {frames}")
                return {
                    "ok": len(errors) == 0,
                    "path": str(path),
                    "parser": "ffprobe",
                    "sample_rate": sr,
                    "bit_depth": bits,
                    "channels": ch,
                    "frame_count": frames,
                    "errors": errors,
                    "warnings": warnings,
                }
            except (MissingBinaryError, ValueError, subprocess.SubprocessError) as fb_exc:
                return {
                    "ok": False,
                    "path": str(path),
                    "parser": "stdlib+ffprobe",
                    "errors": [str(exc), f"ffprobe fallback failed: {fb_exc}"],
                    "warnings": [],
                }
        return {
            "ok": False,
            "path": str(path),
            "parser": "stdlib",
            "errors": [str(exc)],
            "warnings": [],
        }

    eff_fmt = info["effective_format"]
    if eff_fmt != _AUDIO_PCM_FORMAT:
        fmt_label = "IEEE float" if eff_fmt == 3 else f"format={eff_fmt}"
        errors.append(f"Expected uncompressed integer PCM (format=1), got {fmt_label}")
    if info["sample_rate"] != TANKB_IR_SAMPLE_RATE:
        errors.append(f"Expected sample rate {TANKB_IR_SAMPLE_RATE} Hz, got {info['sample_rate']} Hz")
    if info["bit_depth"] != TANKB_IR_BIT_DEPTH:
        errors.append(f"Expected bit depth {TANKB_IR_BIT_DEPTH}-bit, got {info['bit_depth']}-bit")
    if info["channels"] != TANKB_IR_CHANNELS:
        errors.append(f"Expected {TANKB_IR_CHANNELS} channel (mono), got {info['channels']}")
    if info["frame_count"] != TANKB_IR_SAMPLES:
        errors.append(f"Expected {TANKB_IR_SAMPLES} samples, got {info['frame_count']}")

    peak_abs = 0
    peak_idx = 0
    peak_dbfs: float | None = None
    rms_dbfs: float | None = None
    clip_count = 0

    if eff_fmt == _AUDIO_PCM_FORMAT and info["bit_depth"] in (8, 16, 24, 32):
        peak_abs, peak_idx, rms_norm, clip_count = _unpack_pcm_samples(
            info["data"], info["bit_depth"]
        )
        full_scale = float((1 << (info["bit_depth"] - 1)) - 1) if info["bit_depth"] > 8 else 127.0
        peak_dbfs = _dbfs(peak_abs / full_scale)
        rms_dbfs = _dbfs(rms_norm)
        if clip_count > 0:
            warnings.append(f"{clip_count} clipped sample(s) reaching full scale")
        if peak_abs == 0:
            warnings.append("IR appears silent (all samples are zero)")

    return {
        "ok": len(errors) == 0,
        "path": str(path),
        "parser": "stdlib",
        "file_bytes": info["file_bytes"],
        "data_bytes": info["data_bytes"],
        "audio_format": info["audio_format"],
        "sample_rate": info["sample_rate"],
        "bit_depth": info["bit_depth"],
        "channels": info["channels"],
        "frame_count": info["frame_count"],
        "duration_ms": round((info["frame_count"] / info["sample_rate"]) * 1000.0, 3)
        if info["sample_rate"]
        else 0.0,
        "peak_abs": peak_abs,
        "peak_sample_index": peak_idx,
        "peak_dbfs": peak_dbfs,
        "rms_dbfs": rms_dbfs,
        "clip_count": clip_count,
        "extra_chunks": info["extra_chunks"],
        "errors": errors,
        "warnings": warnings,
    }


def validate_ir_wav(
    path: str | Path,
    *,
    use_ffprobe_fallback: bool = False,
) -> dict[str, Any]:
    """Validate a single IR ``.wav`` file or batch-validate a directory of ``*.wav`` files."""
    target = Path(path).expanduser()
    if target.is_dir():
        wavs = sorted(p for p in target.iterdir() if p.is_file() and p.suffix.lower() == ".wav")
        results = [_validate_single_ir(p, use_ffprobe_fallback=use_ffprobe_fallback) for p in wavs]
        passed = sum(1 for r in results if r["ok"])
        failed = len(results) - passed
        return {
            "ok": bool(results) and failed == 0,
            "path": str(target),
            "is_dir": True,
            "count": len(results),
            "passed": passed,
            "failed": failed,
            "spec": {
                "sample_rate": TANKB_IR_SAMPLE_RATE,
                "bit_depth": TANKB_IR_BIT_DEPTH,
                "channels": TANKB_IR_CHANNELS,
                "samples": TANKB_IR_SAMPLES,
            },
            "files": results,
        }
    return _validate_single_ir(target, use_ffprobe_fallback=use_ffprobe_fallback)


def convert_ir_wav(
    src: str | Path,
    out: str | Path,
    *,
    trim_db: float = 0.0,
    pad_or_trim: bool = True,
) -> dict[str, Any]:
    """Convert any audio ``.wav`` to strict Tank-B IR format via ``ffmpeg``.

    Refuses to overwrite ``src`` in place. Post-validates the written output.
    """
    src_p = Path(src).expanduser()
    out_p = Path(out).expanduser()
    if not src_p.is_file():
        raise FileNotFoundError(f"Source IR file not found: {src_p}")
    if src_p.resolve() == out_p.resolve():
        raise ValueError(f"Refusing to overwrite source IR in place: {src_p}")

    ffmpeg = require_binary("ffmpeg")
    filters: list[str] = [f"aresample={TANKB_IR_SAMPLE_RATE}"]
    if trim_db != 0.0:
        filters.append(f"volume={trim_db}dB")
    if pad_or_trim:
        filters.append(f"apad=whole_len={TANKB_IR_SAMPLES}")
        filters.append(f"atrim=end_sample={TANKB_IR_SAMPLES}")

    out_p.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(src_p),
        "-ac",
        str(TANKB_IR_CHANNELS),
        "-ar",
        str(TANKB_IR_SAMPLE_RATE),
        "-af",
        ",".join(filters),
        "-c:a",
        "pcm_s24le",
        "-fflags",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        str(out_p),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg IR conversion failed ({proc.returncode}): {proc.stderr.strip()}")

    validation = _validate_single_ir(out_p)
    return {
        "ok": validation["ok"],
        "src": str(src_p),
        "out": str(out_p),
        "trim_db": trim_db,
        "pad_or_trim": pad_or_trim,
        "cmd": cmd,
        "validation": validation,
    }


# ---------------------------------------------------------------------------
# preset_bank_map.json validation & cheat-sheet rendering
# ---------------------------------------------------------------------------


def _scan_tankg_tokens(obj: Any, path_prefix: str, errors: list[str]) -> None:
    if isinstance(obj, str):
        m = _TANKG_TOKEN_RE.search(obj)
        if m:
            errors.append(
                f"{path_prefix}: contains Tank-G token {m.group(0)!r} (not valid for Tank-B)"
            )
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            key_str = str(k)
            m = _TANKG_TOKEN_RE.search(key_str)
            if m:
                errors.append(
                    f"{path_prefix}.{key_str}: key contains Tank-G token {m.group(0)!r}"
                )
            _scan_tankg_tokens(v, f"{path_prefix}.{key_str}", errors)
    elif isinstance(obj, Sequence) and not isinstance(obj, (bytes, bytearray)):
        for idx, item in enumerate(obj):
            _scan_tankg_tokens(item, f"{path_prefix}[{idx}]", errors)


def _check_approx_pct(val: Any, label: str, errors: list[str]) -> None:
    if not isinstance(val, Mapping) or "approx_pct" not in val:
        return
    pct = val["approx_pct"]
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not (0 <= pct <= 100):
        errors.append(f"{label}.approx_pct must be within 0..100, got {pct!r}")


def validate_bank_map(path_or_data: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    """Validate a Tank-B ``preset_bank_map.json`` file path or parsed dict."""
    if isinstance(path_or_data, (str, Path)):
        p = Path(path_or_data).expanduser()
        data = json.loads(p.read_text(encoding="utf-8"))
        source = str(p)
    else:
        data = path_or_data
        source = "<dict>"

    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, Mapping):
        return {
            "ok": False,
            "source": source,
            "slot_count": 0,
            "errors": ["Root value must be a JSON object"],
            "warnings": [],
        }

    banks = data.get("banks")
    if not isinstance(banks, list):
        return {
            "ok": False,
            "source": source,
            "slot_count": 0,
            "errors": ["Missing or invalid 'banks' array"],
            "warnings": [],
        }

    expected_slots = {pc_to_slot(pc) for pc in range(TANKB_TOTAL_SLOTS)}
    seen_slots: list[str] = []
    duplicate_slots: list[str] = []
    populated_count = 0
    empty_count = 0

    for b_idx, bank in enumerate(banks):
        if not isinstance(bank, Mapping):
            errors.append(f"banks[{b_idx}] must be an object")
            continue
        slots = bank.get("slots")
        if not isinstance(slots, list):
            errors.append(f"banks[{b_idx}].slots must be an array")
            continue

        for s_idx, slot_obj in enumerate(slots):
            prefix = f"banks[{b_idx}].slots[{s_idx}]"
            if not isinstance(slot_obj, Mapping):
                errors.append(f"{prefix} must be an object")
                continue

            raw_slot = slot_obj.get("slot")
            if not isinstance(raw_slot, str) or not _SLOT_RE.match(raw_slot.strip().upper()):
                errors.append(f"{prefix}: invalid slot {raw_slot!r} (expected '1A'..'9D')")
                continue
            slot_id = raw_slot.strip().upper()
            prefix = f"slot {slot_id}"
            if slot_id in seen_slots:
                duplicate_slots.append(slot_id)
                errors.append(f"{prefix}: duplicate slot definition")
            seen_slots.append(slot_id)

            # Reject Tank-G tokens in slot names, labels, and knob structures
            for field in ("name", "label", "notes", "study_goal"):
                if field in slot_obj:
                    _scan_tankg_tokens(slot_obj[field], f"{prefix}.{field}", errors)

            if slot_obj.get("status") == "empty_template":
                empty_count += 1
                continue

            populated_count += 1
            amp_type = slot_obj.get("amp_type")
            if amp_type is not None:
                if isinstance(amp_type, bool) or not isinstance(amp_type, int) or not (1 <= amp_type <= 9):
                    errors.append(f"{prefix}: amp_type must be integer 1..9, got {amp_type!r}")

            ir_slot = slot_obj.get("custom_ir_slot")
            if ir_slot is not None:
                if isinstance(ir_slot, bool) or not isinstance(ir_slot, int) or not (0 <= ir_slot <= 8):
                    errors.append(f"{prefix}: custom_ir_slot must be integer 0..8, got {ir_slot!r}")

            knobs = slot_obj.get("knobs")
            if isinstance(knobs, Mapping):
                _scan_tankg_tokens(knobs, f"{prefix}.knobs", errors)
                _check_approx_pct(knobs.get("NOISE_GATE"), f"{prefix}.knobs.NOISE_GATE", errors)

                comp = knobs.get("COMP")
                if isinstance(comp, Mapping):
                    _check_approx_pct(comp.get("ATTACK"), f"{prefix}.knobs.COMP.ATTACK", errors)
                    _check_approx_pct(comp.get("SUSTAIN"), f"{prefix}.knobs.COMP.SUSTAIN", errors)

                amp = knobs.get("AMP")
                if isinstance(amp, Mapping):
                    k_type = amp.get("TYPE")
                    if k_type is not None:
                        if isinstance(k_type, bool) or not isinstance(k_type, int) or not (1 <= k_type <= 9):
                            errors.append(f"{prefix}: knobs.AMP.TYPE must be integer 1..9, got {k_type!r}")
                        elif amp_type is not None and k_type != amp_type:
                            errors.append(
                                f"{prefix}: knobs.AMP.TYPE ({k_type}) != amp_type ({amp_type})"
                            )
                    for eq_key in ("GAIN", "TREBLE", "MIDDLE", "BASS", "VOLUME"):
                        _check_approx_pct(amp.get(eq_key), f"{prefix}.knobs.AMP.{eq_key}", errors)

                k_ir = knobs.get("IR_CAB")
                if k_ir is not None:
                    if isinstance(k_ir, bool) or not isinstance(k_ir, int) or not (0 <= k_ir <= 8):
                        errors.append(f"{prefix}: knobs.IR_CAB must be integer 0..8, got {k_ir!r}")
                    elif ir_slot is not None and k_ir != ir_slot:
                        errors.append(
                            f"{prefix}: knobs.IR_CAB ({k_ir}) != custom_ir_slot ({ir_slot})"
                        )

                mod = knobs.get("MOD")
                if isinstance(mod, Mapping):
                    zone = str(mod.get("zone", "")).strip().upper()
                    if zone not in TANKB_MOD_ZONES:
                        errors.append(
                            f"{prefix}: knobs.MOD.zone {mod.get('zone')!r} invalid; "
                            f"expected one of {TANKB_MOD_ZONES}"
                        )
                    _check_approx_pct(mod.get("MOD_FX1"), f"{prefix}.knobs.MOD.MOD_FX1", errors)
                    _check_approx_pct(mod.get("MOD_FX2"), f"{prefix}.knobs.MOD.MOD_FX2", errors)

                space = knobs.get("SPACE")
                if isinstance(space, Mapping):
                    zone = str(space.get("zone", "")).strip().upper()
                    if zone not in TANKB_SPACE_ZONES:
                        errors.append(
                            f"{prefix}: knobs.SPACE.zone {space.get('zone')!r} invalid; "
                            f"expected one of {TANKB_SPACE_ZONES}"
                        )
                    _check_approx_pct(space.get("SPACE_MIX"), f"{prefix}.knobs.SPACE.SPACE_MIX", errors)
                    _check_approx_pct(space.get("SPACE_TIME"), f"{prefix}.knobs.SPACE.SPACE_TIME", errors)
            elif knobs is not None:
                errors.append(f"{prefix}: knobs must be an object")

    missing_slots = sorted(expected_slots - set(seen_slots), key=slot_to_pc)
    if missing_slots:
        errors.append(f"Missing {len(missing_slots)} slot(s): {', '.join(missing_slots)}")

    # Warn if top-level gen_b_cab_reference is present but out of sync
    if "gen_b_cab_reference" in data and not isinstance(data["gen_b_cab_reference"], Mapping):
        warnings.append("gen_b_cab_reference should be an object keyed '0'..'8'")

    return {
        "ok": len(errors) == 0,
        "source": source,
        "slot_count": len(seen_slots),
        "populated_count": populated_count,
        "empty_count": empty_count,
        "missing_slots": missing_slots,
        "duplicate_slots": sorted(set(duplicate_slots), key=slot_to_pc),
        "errors": errors,
        "warnings": warnings,
    }


def _short_clock(knob: Any) -> str:
    if not isinstance(knob, Mapping):
        return "-"
    clk = str(knob.get("clock", ""))
    m = re.match(r"(\d+)\s+o'clock", clk)
    if m:
        return m.group(1)
    return clk or "-"


def render_bank_cheatsheet(bank_map: Mapping[str, Any]) -> str:
    """Render a deterministic Markdown cheat sheet from a Tank-B bank map dict."""
    lines = [
        "# M-VAVE TANK-B — 1-Page Bank Cheat Sheet",
        "",
        "> **Clock-face disclaimer**: Tank-B `M-EFCS` numeric knob scales (`0–100` vs `0–127`) are "
        "**UNVERIFIED** on hardware (`TANK-B-Z.pdf`). Dial by ear from the clock positions below; "
        "discrete selectors are `TYPE 1–9` and `IR CAB 0–8`. Confirm **Gen A** vs **Gen B** AMP/CAB "
        "bank in `M-EFCS` before matching slot names.",
        "",
        "## Footswitch Combos & Warnings (`TANK-B-Z.pdf`)",
        "| Combo | Action | Note |",
        "|---|---|---|",
        "| `Tap A / B / C / D` | **PRESET**: load/toggle patch · **LIVE**: `A`=SPACE, `B`=MOD, `C`=AMP, `D`=COMP | Active preset LED shows custom RGB |",
        "| `Tap A + B` / `C + D` | `BANK−` / `BANK+` (`1`–`9`) | Tap `A–D` to load target bank |",
        "| `Hold A / B / C / D` | Save / overwrite target slot | LED blinks fast when saved |",
        "| `Tap B + C` | Toggle **PRESET ↔ LIVE** (also exits Tuner) | Flashing knob LED in LIVE = moved |",
        "| `Hold B + C` (`~2 s`) | **TUNER** (`A = 440 Hz`, output muted) | `MASTER` LED turns off |",
        "| `Hold B + C` (`~3 s`) | **Bluetooth ON/OFF** | **`BT` & `USB` bypass `MASTER` knob** |",
        "",
        "**No Tank-B Looper / No GND-LIFT / No Aux In.** `MOD` = `Chorus` / `Phaser` / `Pitch` (gap = OFF). "
        "`SPACE` = `Delay` / `Reverb` / `Delay+Reverb` (gap = OFF).",
        "",
    ]

    curated_rows: list[str] = []
    empty_grid: dict[int, dict[str, str]] = {}

    for bank in bank_map.get("banks", []):
        bank_num = int(bank.get("bank", 0) or 0)
        for slot_obj in bank.get("slots", []):
            slot_id = str(slot_obj.get("slot", "")).upper()
            if slot_obj.get("status") == "empty_template":
                empty_grid.setdefault(bank_num, {})[slot_id[-1]] = str(slot_obj.get("label", ""))
                continue
            name = str(slot_obj.get("name", ""))
            led = (slot_obj.get("led_rgb") or {}).get("label", "-")
            amp_type = slot_obj.get("amp_type")
            amp_name = str(slot_obj.get("gen_a_amp_name") or TANKB_AMP_GEN_A.get(int(amp_type or 0), "")).split(" (", 1)[0]
            ir_slot = slot_obj.get("custom_ir_slot")
            ir_file = slot_obj.get("custom_ir_file")
            ir_label = f"`{ir_slot}` OFF" if not ir_slot else f"`{ir_slot}` `{Path(str(ir_file or '')).stem}`"
            knobs = slot_obj.get("knobs") or {}
            comp = knobs.get("COMP") or {}
            comp_str = f"{_short_clock(comp.get('ATTACK'))}/{_short_clock(comp.get('SUSTAIN'))}" if comp.get("enabled") else "OFF"
            mod = knobs.get("MOD") or {}
            mod_zone = str(mod.get("zone", "OFF"))
            mod_str = "OFF" if mod_zone.upper() == "OFF" else f"{mod_zone} ({_short_clock(mod.get('MOD_FX1'))}/{_short_clock(mod.get('MOD_FX2'))})"
            space = knobs.get("SPACE") or {}
            space_zone = str(space.get("zone", "OFF"))
            space_str = (
                "OFF"
                if space_zone.upper() == "OFF"
                else f"{space_zone.replace('Delay+Reverb', 'Del+Rev')} ({_short_clock(space.get('SPACE_MIX'))}/{_short_clock(space.get('SPACE_TIME'))})"
            )
            tracks = ", ".join(f"`{Path(str(t)).stem}`" for t in (slot_obj.get("backing_tracks") or [])) or "-"
            curated_rows.append(
                f"| **{slot_id}** | {name} | {led} | `{amp_type}` `{amp_name}` | {ir_label} | {comp_str} | {mod_str} | {space_str} | {tracks} |"
            )

    if curated_rows:
        lines.extend(
            [
                f"## Curated Presets ({len(curated_rows)} Slots)",
                "| Slot | Name | LED | Gen A AMP (`TYPE`) | IR Slot | COMP (A/S) | MOD | SPACE | Backing Tracks |",
                "|---|---|---|---|---|---|---|---|---|",
                *curated_rows,
                "",
            ]
        )

    if empty_grid:
        lines.extend(
            [
                "## User Song Slot Tracker",
                "| Bank | `A` | `B` | `C` | `D` |",
                "|---|---|---|---|---|",
            ]
        )
        for bank_num in sorted(empty_grid):
            cols = [empty_grid[bank_num].get(p, "") for p in TANKB_PATCHES]
            lines.append(f"| **{bank_num}** | " + " | ".join(cols) + " |")
        lines.append("")

    gen_a_summary = " · ".join(f"`{k}` {v.split(' (', 1)[0]}" for k, v in sorted(TANKB_AMP_GEN_A.items()))
    gen_b_summary = " · ".join(f"`{k}` {v}" for k, v in sorted(TANKB_AMP_GEN_B.items()))
    lines.extend(
        [
            "## Gen A AMP Quick Ref (`TANK-B_en.pdf`, AM4 / V100)",
            gen_a_summary,
            "",
            "## Gen B AMP Quick Ref (`TANK-B-Z.pdf` p. 6 — original bank only)",
            gen_b_summary,
            "",
        ]
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Backing-track QA (reuses reels.py)
# ---------------------------------------------------------------------------


def check_backing_tracks(
    directory: str | Path,
    *,
    target_sr: int = TANKB_IR_SAMPLE_RATE,
    target_channels: int = 2,
    max_tp_dbtp: float = -1.0,
) -> dict[str, Any]:
    """Audit audio backing tracks in ``directory`` via ``reels.analyze_take``."""
    target = Path(directory).expanduser()
    if not target.is_dir():
        raise FileNotFoundError(f"Backing tracks directory not found: {target}")

    files = sorted(
        p for p in target.iterdir() if p.is_file() and p.suffix.lower() in _BACKING_EXTENSIONS
    )
    results: list[dict[str, Any]] = []
    passed = 0

    for f in files:
        analysis = analyze_take(f)
        audio = analysis.get("audio") or {}
        sr = int(audio.get("sample_rate", 0) or 0)
        ch = int(audio.get("channels", 0) or 0)
        ebu = audio.get("ebur128") or {}
        vol = audio.get("volumedetect") or {}
        tp = ebu.get("true_peak_dbtp")
        max_db = vol.get("max_volume_db")
        lufs = ebu.get("integrated_lufs")
        is_silent = bool(audio.get("is_silent", False))

        issues: list[str] = []
        if not audio:
            issues.append("No audio stream found")
        else:
            if sr != target_sr:
                issues.append(f"Sample rate {sr} Hz != target {target_sr} Hz")
            if ch != target_channels:
                issues.append(f"Channel count {ch} != target {target_channels} (stereo)")
            if is_silent:
                issues.append("Track appears silent")
            if tp is not None and tp > max_tp_dbtp:
                issues.append(f"True peak {tp:.2f} dBTP > {max_tp_dbtp:.2f} dBTP")
            if max_db is not None and max_db >= 0.0:
                issues.append(f"Sample peak clipping detected (max_volume_db={max_db:.2f} dBFS)")

        file_ok = len(issues) == 0
        if file_ok:
            passed += 1
        results.append(
            {
                "ok": file_ok,
                "path": str(f),
                "name": f.name,
                "duration_sec": analysis.get("duration_sec"),
                "codec": audio.get("codec"),
                "sample_rate": sr,
                "channels": ch,
                "integrated_lufs": lufs,
                "true_peak_dbtp": tp,
                "max_volume_db": max_db,
                "is_silent": is_silent,
                "issues": issues,
                "warnings": analysis.get("warnings", []),
            }
        )

    failed = len(results) - passed
    return {
        "ok": bool(results) and failed == 0,
        "directory": str(target),
        "count": len(results),
        "passed": passed,
        "failed": failed,
        "criteria": {
            "sample_rate": target_sr,
            "channels": target_channels,
            "max_true_peak_dbtp": max_tp_dbtp,
        },
        "files": results,
    }


# ---------------------------------------------------------------------------
# CoreMIDI bridge wrappers (dry-run default, zero SysEx/OTA writes)
# ---------------------------------------------------------------------------


def _run_bridge(
    args: Sequence[str],
    *,
    bridge_path: Path | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    bridge = bridge_path if bridge_path is not None else _midi_bridge_path()
    if not bridge.is_file():
        return {
            "ok": False,
            "error": "midi_bridge_missing",
            "detail": f"{bridge} not compiled. Run ./scripts/build-swift.sh first.",
            "exit_code": 127,
        }
    proc = subprocess.run(
        [str(bridge), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    payload: dict[str, Any]
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
            payload = parsed if isinstance(parsed, dict) else {"raw": parsed}
        except json.JSONDecodeError:
            payload = {"ok": proc.returncode == 0, "stdout": proc.stdout.strip()}
    else:
        payload = {"ok": proc.returncode == 0}
    if proc.stderr.strip() and "stderr" not in payload:
        payload["stderr"] = proc.stderr.strip()
    payload["exit_code"] = proc.returncode
    return payload


def list_midi_ports(*, bridge_path: Path | None = None) -> dict[str, Any]:
    """Enumerate CoreMIDI devices/sources/destinations via ``build/midi-bridge list``."""
    return _run_bridge(["list", "--json"], bridge_path=bridge_path, timeout=15.0)


def monitor_midi(
    uid: int,
    *,
    seconds: int = 15,
    bridge_path: Path | None = None,
) -> dict[str, Any]:
    """Read-only incoming MIDI/SysEx capture via ``build/midi-bridge monitor``."""
    if isinstance(uid, bool) or not isinstance(uid, int):
        raise ValueError(f"uid must be an integer, got {uid!r}")
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
        raise ValueError(f"seconds must be a positive integer, got {seconds!r}")
    return _run_bridge(
        ["monitor", "--uid", str(uid), "--seconds", str(seconds), "--json"],
        bridge_path=bridge_path,
        timeout=float(seconds) + 15.0,
    )


def send_midi_pc(
    slot: str,
    *,
    device_uid: int | None = None,
    channel: int = 1,
    execute: bool = False,
    bridge_path: Path | None = None,
) -> dict[str, Any]:
    """Send (or dry-run) a single 2-byte MIDI Program Change for Tank-B slot ``1A``..``9D``.

    Defaults to ``execute=False`` (dry-run). When ``execute=True``, requires an
    explicit integer ``device_uid`` and compiled ``build/midi-bridge`` (exit 127
    if missing). Never sends SysEx or OTA commands.
    """
    program = slot_to_pc(slot)
    norm_slot = pc_to_slot(program)
    if isinstance(channel, bool) or not isinstance(channel, int) or not (1 <= channel <= 16):
        raise ValueError(f"MIDI channel must be integer 1..16, got {channel!r}")

    status_byte = 0xC0 | (channel - 1)
    pc_bytes = [status_byte, program]
    bytes_hex = [f"{b:02X}" for b in pc_bytes]

    if not execute:
        return {
            "ok": True,
            "dry_run": True,
            "executed": False,
            "slot": norm_slot,
            "channel": channel,
            "program": program,
            "device_uid": device_uid,
            "bytes": pc_bytes,
            "bytes_hex": bytes_hex,
            "note": "Dry-run only. Pass explicit --uid <id> and --execute to transmit 2-byte PC.",
            "exit_code": 0,
        }

    if device_uid is None or isinstance(device_uid, bool) or not isinstance(device_uid, int):
        return {
            "ok": False,
            "dry_run": False,
            "executed": False,
            "error": "missing_uid",
            "detail": "Refusing --execute without explicit --uid <id> (PID 0x4c4a:0xc755 is shared across pedals).",
            "slot": norm_slot,
            "channel": channel,
            "program": program,
            "exit_code": 1,
        }

    bridge = bridge_path if bridge_path is not None else _midi_bridge_path()
    if not bridge.is_file():
        return {
            "ok": False,
            "dry_run": False,
            "executed": False,
            "error": "midi_bridge_missing",
            "detail": f"{bridge} not compiled. Run ./scripts/build-swift.sh first.",
            "exit_code": 127,
        }

    return _run_bridge(
        [
            "pc",
            "--uid",
            str(device_uid),
            "--channel",
            str(channel),
            "--program",
            str(program),
            "--execute",
            "--json",
        ],
        bridge_path=bridge,
        timeout=15.0,
    )
