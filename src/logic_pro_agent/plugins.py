"""Audio Unit discovery, VST->AU resolution, .aupreset builder/validator, and .patch/.cst staging."""

from __future__ import annotations

import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
from typing import Any

from .models import VALID_AU_TYPES
from .project import _assert_not_protected_path, default_repo_root

REQUIRED_AUPRESET_KEYS: tuple[str, ...] = ("type", "subtype", "manufacturer", "version", "name", "data")

_AUVAL_LINE_RE = re.compile(
    r"^\s*(aumu|aufx|aumf|aumi)\s+(.{4})\s+(.{4})\s+-\s+(.+?):\s+(.+?)\s*$"
)
_VST_DIR_PATHS: tuple[Path, ...] = (
    Path("/Library/Audio/Plug-Ins/VST"),
    Path("/Library/Audio/Plug-Ins/VST3"),
    Path.home() / "Library/Audio/Plug-Ins/VST",
    Path.home() / "Library/Audio/Plug-Ins/VST3",
)
_AU_DIR_PATHS: tuple[Path, ...] = (
    Path("/Library/Audio/Plug-Ins/Components"),
    Path.home() / "Library/Audio/Plug-Ins/Components",
)


def fourcc_to_int(code: str) -> int:
    """Convert a 4-character ASCII FourCC (OSType) to big-endian uint32."""
    raw = code.encode("ascii")
    if len(raw) != 4:
        raise ValueError(f"FourCC must be exactly 4 ASCII characters, got {code!r}")
    return int.from_bytes(raw, "big", signed=False)


def int_to_fourcc(value: int) -> str:
    """Convert a big-endian uint32 OSType integer to a 4-character ASCII string."""
    return int(value).to_bytes(4, "big", signed=False).decode("ascii", errors="replace")


def default_au_inspector_path(repo_root: Path | None = None) -> Path:
    root = repo_root or default_repo_root()
    return root / "build" / "au-inspector"


def _parse_auval_output(output: str, type_filter: str | None = None) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    for line in output.splitlines():
        m = _AUVAL_LINE_RE.match(line)
        if not m:
            continue
        au_type, subtype, manufacturer, mfr_name, plugin_name = m.groups()
        if type_filter and au_type != type_filter:
            continue
        units.append(
            {
                "type": au_type,
                "subtype": subtype,
                "manufacturer": manufacturer,
                "type_code": fourcc_to_int(au_type),
                "subtype_code": fourcc_to_int(subtype),
                "manufacturer_code": fourcc_to_int(manufacturer),
                "name": f"{mfr_name.strip()}: {plugin_name.strip()}",
                "manufacturer_name": mfr_name.strip(),
                "plugin_name": plugin_name.strip(),
                "version": None,
                "is_v3": False,
                "sandbox_safe": False,
            }
        )
    return units


def list_audio_units(
    *,
    au_type: str | None = None,
    query: str | None = None,
    inspector_bin: Path | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """List installed Audio Units using build/au-inspector or falling back to `auval -a`."""
    if au_type is not None and au_type not in VALID_AU_TYPES:
        raise ValueError(f"invalid AU type {au_type!r}; expected one of {sorted(VALID_AU_TYPES)}")

    binary = inspector_bin or default_au_inspector_path()
    source = "au-inspector"
    units: list[dict[str, Any]] = []

    if binary.is_file():
        cmd = [str(binary), "list"]
        if au_type:
            cmd.extend(["--type", au_type])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
                units = list(payload.get("units", []))
            except (json.JSONDecodeError, AttributeError):
                source = "auval-fallback"
        else:
            source = "auval-fallback"
    else:
        source = "auval-fallback"

    if source == "auval-fallback":
        proc = subprocess.run(
            ["/usr/bin/auval", "-a"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        units = _parse_auval_output(proc.stdout + "\n" + proc.stderr, type_filter=au_type)

    if query:
        q = query.strip().lower()
        units = [
            u
            for u in units
            if q in str(u.get("name", "")).lower()
            or q in str(u.get("plugin_name", "")).lower()
            or q in str(u.get("manufacturer_name", "")).lower()
            or q == str(u.get("subtype", "")).strip().lower()
        ]

    return {
        "source": source,
        "count": len(units),
        "units": units,
    }


def _strip_plugin_ext(query: str) -> tuple[str, str | None]:
    q = query.strip()
    lower = q.lower()
    for ext, fmt in (
        (".vst3", "VST3"),
        (".vst", "VST2"),
        (".component", "AUv2"),
        (".appex", "AUv3"),
    ):
        if lower.endswith(ext):
            return q[: -len(ext)].strip(), fmt
    if re.search(r"\bvst3\b", lower):
        return re.sub(r"\bvst3\b", "", q, flags=re.IGNORECASE).strip(), "VST3"
    if re.search(r"\bvst2?\b", lower):
        return re.sub(r"\bvst2?\b", "", q, flags=re.IGNORECASE).strip(), "VST"
    return q, None


def _installed_vst_names(stem_lower: str) -> list[str]:
    matches: list[str] = []
    for base in _VST_DIR_PATHS:
        if not base.is_dir():
            continue
        for entry in base.iterdir():
            if entry.suffix.lower() in (".vst", ".vst3") and stem_lower in entry.stem.lower():
                matches.append(entry.name)
    return sorted(set(matches))


def resolve_plugin(
    query: str,
    *,
    au_type: str | None = None,
    catalog: list[dict[str, Any]] | None = None,
    inspector_bin: Path | None = None,
) -> dict[str, Any]:
    """Resolve a plugin name to an installed AU, explaining VST/VST3 incompatibility if relevant."""
    clean_query, detected_fmt = _strip_plugin_ext(query)
    if catalog is None:
        catalog = list_audio_units(au_type=au_type, inspector_bin=inspector_bin)["units"]
    elif au_type:
        catalog = [u for u in catalog if u.get("type") == au_type]

    ql = clean_query.lower()
    exact: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for u in catalog:
        pname = str(u.get("plugin_name", "")).lower()
        fname = str(u.get("name", "")).lower()
        if ql and (pname == ql or fname == ql or str(u.get("subtype", "")).strip().lower() == ql):
            exact.append(u)
        elif ql and (ql in pname or ql in fname):
            partial.append(u)

    candidates = exact or partial
    vst_hits = _installed_vst_names(ql) if ql else []
    is_vst_query = detected_fmt in ("VST", "VST2", "VST3")

    explanation: str | None = None
    if is_vst_query or (not candidates and vst_hits):
        if candidates:
            explanation = (
                f"Logic Pro 13.0.1 does NOT support VST/VST3 plugins ({detected_fmt or 'VST'}). "
                f"Use the installed Audio Unit equivalent: {candidates[0]['name']} "
                f"({candidates[0]['type']} {candidates[0]['subtype']} {candidates[0]['manufacturer']})."
            )
        else:
            explanation = (
                f"Logic Pro 13.0.1 does NOT support VST/VST3 plugins ({detected_fmt or 'VST'}). "
                f"Only AUv2 (.component) and AUv3 (.appex) are supported. No matching AU found for {clean_query!r}."
            )
    elif not candidates:
        explanation = f"No installed Audio Unit matched query {query!r}."

    return {
        "query": query,
        "normalized_query": clean_query,
        "resolved": bool(candidates),
        "vst_detected": is_vst_query or bool(vst_hits),
        "vst_matches": vst_hits,
        "selected": candidates[0] if candidates else None,
        "candidates": candidates,
        "explanation": explanation,
    }


def build_aupreset_plist(
    *,
    type_4cc: str,
    subtype_4cc: str,
    manufacturer_4cc: str,
    name: str,
    data_bytes: bytes,
    version: int = 0,
    extra: dict[str, Any] | None = None,
) -> bytes:
    """Build a valid XML .aupreset property list matching AudioToolbox ClassInfo schema."""
    payload: dict[str, Any] = {
        "type": fourcc_to_int(type_4cc),
        "subtype": fourcc_to_int(subtype_4cc),
        "manufacturer": fourcc_to_int(manufacturer_4cc),
        "version": int(version),
        "name": str(name),
        "data": bytes(data_bytes),
    }
    if extra:
        for k, v in extra.items():
            if k not in payload:
                payload[k] = v
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)


def write_aupreset(
    out_path: str | Path,
    *,
    type_4cc: str,
    subtype_4cc: str,
    manufacturer_4cc: str,
    name: str,
    data_bytes: bytes,
    version: int = 0,
    extra: dict[str, Any] | None = None,
) -> int:
    """Write an XML .aupreset plist file and return bytes written."""
    p = Path(out_path)
    _assert_not_protected_path(p)
    raw = build_aupreset_plist(
        type_4cc=type_4cc,
        subtype_4cc=subtype_4cc,
        manufacturer_4cc=manufacturer_4cc,
        name=name,
        data_bytes=data_bytes,
        version=version,
        extra=extra,
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    return len(raw)


def validate_aupreset(path: str | Path) -> dict[str, Any]:
    """Validate an XML .aupreset plist against core AudioToolbox keys."""
    p = Path(path)
    errors: list[str] = []
    if not p.is_file():
        return {"valid": False, "path": str(p), "errors": ["file not found"]}
    raw = p.read_bytes()
    is_xml = raw.lstrip().startswith(b"<?xml")
    try:
        parsed = plistlib.loads(raw)
    except Exception as exc:
        return {"valid": False, "path": str(p), "errors": [f"invalid plist: {exc}"]}
    if not isinstance(parsed, dict):
        return {"valid": False, "path": str(p), "errors": ["root plist value must be a dict"]}
    if not is_xml:
        errors.append("expected XML plist format (not binary bplist00)")

    for k in REQUIRED_AUPRESET_KEYS:
        if k not in parsed:
            errors.append(f"missing required key: {k!r}")

    for k in ("type", "subtype", "manufacturer", "version"):
        if k in parsed and (not isinstance(parsed[k], int) or isinstance(parsed[k], bool)):
            errors.append(f"key {k!r} must be an integer")

    if "name" in parsed and not isinstance(parsed["name"], str):
        errors.append("key 'name' must be a string")
    if "data" in parsed and not isinstance(parsed["data"], (bytes, bytearray)):
        errors.append("key 'data' must be binary <data>")

    fourccs: dict[str, str] = {}
    if not errors:
        fourccs = {
            "type": int_to_fourcc(parsed["type"]),
            "subtype": int_to_fourcc(parsed["subtype"]),
            "manufacturer": int_to_fourcc(parsed["manufacturer"]),
        }
        if fourccs["type"] not in VALID_AU_TYPES:
            errors.append(f"unexpected AU type FourCC: {fourccs['type']!r}")

    return {
        "valid": not errors,
        "path": str(p),
        "bytes": len(raw),
        "name": parsed.get("name"),
        "version": parsed.get("version"),
        "fourccs": fourccs,
        "data_bytes": len(parsed["data"]) if isinstance(parsed.get("data"), (bytes, bytearray)) else 0,
        "extra_keys": sorted(k for k in parsed.keys() if k not in REQUIRED_AUPRESET_KEYS),
        "errors": errors,
    }


def export_aupreset(
    *,
    query: str,
    out_path: str | Path,
    au_type: str | None = None,
    preset_number: int | None = None,
    name: str | None = None,
    inspector_bin: Path | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Export an AU preset via build/au-inspector."""
    resolved = resolve_plugin(query, au_type=au_type, inspector_bin=inspector_bin)
    if not resolved["resolved"]:
        return {"ok": False, "error": resolved["explanation"], "resolution": resolved}
    unit = resolved["selected"]
    binary = inspector_bin or default_au_inspector_path()
    if not binary.is_file():
        return {
            "ok": False,
            "error": (
                f"build/au-inspector is not compiled ({binary}). "
                "Run ./scripts/build-swift.sh first."
            ),
            "resolution": resolved,
        }
    out = Path(out_path)
    _assert_not_protected_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(binary),
        "export-preset",
        "--type", unit["type"],
        "--subtype", unit["subtype"],
        "--manufacturer", unit["manufacturer"],
        "--out", str(out),
    ]
    if preset_number is not None:
        cmd.extend(["--preset-number", str(preset_number)])
    if name is not None:
        cmd.extend(["--name", name])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        return {
            "ok": False,
            "error": proc.stderr.strip() or proc.stdout.strip() or f"au-inspector exited {proc.returncode}",
            "unit": unit,
        }
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "error": f"invalid JSON from au-inspector: {exc}",
            "raw_stdout": proc.stdout.strip(),
            "unit": unit,
        }
    result["unit"] = unit
    if out.is_file():
        result["validation"] = validate_aupreset(out)
    return result


def _validate_filename_component(name: str, field_name: str = "new_name") -> str:
    if (
        not name.strip()
        or "/" in name
        or "\\" in name
        or ".." in name
        or name.strip() == "."
        or any(ch in name for ch in ("\x00", "\r", "\n"))
    ):
        raise ValueError(
            f"{field_name} must be a single filename without path separators, relative segments, or control characters: {name!r}"
        )
    return name


def stage_patch_bundle(
    src_patch: str | Path,
    dst_dir: str | Path,
    *,
    new_name: str | None = None,
    channel_name: str | None = None,
    color_index: int | None = None,
    icon_id: int | None = None,
) -> dict[str, Any]:
    """Copy a .patch bundle into a staging directory and optionally update data.plist metadata only."""
    src = Path(src_patch)
    if not src.is_dir() or src.suffix != ".patch":
        raise ValueError(f"expected .patch bundle directory: {src}")
    if new_name is not None:
        _validate_filename_component(new_name, "new_name")
        target_name = new_name if new_name.endswith(".patch") else f"{new_name}.patch"
    else:
        target_name = src.name
    dst_root = Path(dst_dir).resolve()
    dst = dst_root / target_name
    if not dst.resolve().is_relative_to(dst_root):
        raise ValueError(f"target path escapes staging directory: {dst}")
    _assert_not_protected_path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)

    data_plist_path = dst / "data.plist"
    updated_meta = False
    if data_plist_path.is_file() and any(x is not None for x in (channel_name, color_index, icon_id)):
        dp = plistlib.loads(data_plist_path.read_bytes())
        if isinstance(dp, dict) and isinstance(dp.get("channels"), list):
            for ch in dp["channels"]:
                if isinstance(ch, dict) and ch.get("Root"):
                    if channel_name is not None:
                        ch["Channel_name"] = channel_name
                    if color_index is not None:
                        ch["Channel_seqColorIndex"] = int(color_index)
                    if icon_id is not None:
                        ch["Track_icon"] = int(icon_id)
                    updated_meta = True
                    break
            if updated_meta:
                data_plist_path.write_bytes(plistlib.dumps(dp, fmt=plistlib.FMT_BINARY))

    return {
        "source": str(src),
        "staged_path": str(dst),
        "updated_metadata": updated_meta,
        "has_root_cst": (dst / "#Root.cst").is_file(),
    }


def stage_cst_file(src_cst: str | Path, dst_dir: str | Path, *, new_name: str | None = None) -> dict[str, Any]:
    """Copy a standalone .cst file unchanged into a staging directory."""
    src = Path(src_cst)
    if not src.is_file() or src.suffix != ".cst":
        raise ValueError(f"expected .cst file: {src}")
    if new_name is not None:
        _validate_filename_component(new_name, "new_name")
        target_name = new_name if new_name.endswith(".cst") else f"{new_name}.cst"
    else:
        target_name = src.name
    dst_root = Path(dst_dir).resolve()
    dst = dst_root / target_name
    if not dst.resolve().is_relative_to(dst_root):
        raise ValueError(f"target path escapes staging directory: {dst}")
    _assert_not_protected_path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return {"source": str(src), "staged_path": str(dst), "bytes": dst.stat().st_size}
