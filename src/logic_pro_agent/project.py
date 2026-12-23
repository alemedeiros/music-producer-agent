"""Logic Pro .logicx bundle inspector, read-only ProjectData chunk walker, and template cloner."""

from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path
import plistlib
import shutil
import struct
from typing import Any

PROJECT_DATA_MAGIC = bytes.fromhex("2347c0ab")  # 0xABC04723 LE
ROOT_HEADER_SIZE = 24
CHUNK_HEADER_SIZE = 36

TRANSIENT_BUNDLE_NAMES: tuple[str, ...] = (
    "Undo Data.nosync",
    "Project File Backups",
    "PreviewMovie.mp4",
    "WindowImage.jpg",
    "Autosave",
    ".DS_Store",
)

LOGIC_APP_TEMPLATES_DIR = Path(
    "/Applications/Logic Pro.app/Contents/Resources/Project Templates/NewProject"
)
LOGIC_QUICKSTART_TEMPLATE = Path(
    "/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Projects/Templates/Quickstart.logicx"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _safe_load_plist(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = plistlib.loads(path.read_bytes())
        return data if isinstance(data, dict) else {"_root": data}
    except Exception as exc:  # pragma: no cover - defensive
        return {"_error": str(exc)}


def _assert_not_protected_path(target: Path) -> None:
    resolved = target.resolve()
    protected = (
        ("protected user Logic directory", (Path.home() / "Music" / "Logic").resolve()),
        ("protected system directory", Path("/Applications").resolve()),
        ("protected system directory", Path("/System").resolve()),
        ("protected system directory", Path("/usr").resolve()),
        ("protected system directory", Path("/bin").resolve()),
        ("protected system directory", Path("/sbin").resolve()),
    )
    for label, prefix in protected:
        if resolved == prefix or prefix in resolved.parents:
            raise PermissionError(f"Refusing to mutate {label}: {resolved}")


def walk_project_data_chunks(project_data_path: str | Path, *, include_chunks: bool = False) -> dict[str, Any]:
    """Read-only sequential walker for Logic Pro ProjectData (24B header + 36B chunks)."""
    p = Path(project_data_path)
    raw = p.read_bytes()
    file_size = len(raw)
    if file_size < ROOT_HEADER_SIZE:
        raise ValueError(f"ProjectData too small ({file_size} B): {p}")

    magic = raw[0:4]
    if magic != PROJECT_DATA_MAGIC:
        raise ValueError(f"unexpected ProjectData magic {magic.hex()} (expected {PROJECT_DATA_MAGIC.hex()})")

    format_version, const_4, flags, payload_size, reserved = struct.unpack(
        "<IIIII", raw[4:ROOT_HEADER_SIZE]
    )
    header_size_matches = payload_size == (file_size - ROOT_HEADER_SIZE)

    offset = ROOT_HEADER_SIZE
    counts: Counter[str] = Counter()
    chunks: list[dict[str, Any]] = []
    errors: list[str] = []
    chunk_count = 0

    while offset + CHUNK_HEADER_SIZE <= file_size:
        hdr = raw[offset : offset + CHUNK_HEADER_SIZE]
        tag_bytes = hdr[0:4]
        tag = tag_bytes.decode("ascii", errors="replace")
        ver, subtype = struct.unpack("<HH", hdr[4:8])
        const_2 = struct.unpack("<I", hdr[22:26])[0]
        field_26 = struct.unpack("<H", hdr[26:28])[0]
        chunk_len = struct.unpack("<Q", hdr[28:36])[0]
        next_offset = offset + CHUNK_HEADER_SIZE + chunk_len
        if next_offset > file_size:
            errors.append(
                f"chunk {chunk_count} ({tag!r}) at {offset} overflows EOF ({next_offset} > {file_size})"
            )
            break
        counts[tag] += 1
        if include_chunks:
            chunks.append(
                {
                    "index": chunk_count,
                    "offset": offset,
                    "tag": tag,
                    "reversed_tag": tag[::-1],
                    "version": ver,
                    "subtype": subtype,
                    "const_2": const_2,
                    "field_26": field_26,
                    "payload_bytes": chunk_len,
                }
            )
        offset = next_offset
        chunk_count += 1

    exact_eof = offset == file_size and not errors
    result: dict[str, Any] = {
        "path": str(p),
        "file_size": file_size,
        "magic": magic.hex(),
        "format_version": format_version,
        "const_4": const_4,
        "flags": flags,
        "payload_size": payload_size,
        "reserved": reserved,
        "header_size_matches": header_size_matches,
        "chunk_count": chunk_count,
        "exact_eof": exact_eof,
        "trailing_bytes": file_size - offset,
        "tag_counts": dict(sorted(counts.items())),
        "embedded_bplist00_count": raw.count(b"bplist00"),
        "embedded_gametspp_count": raw.count(b"GAMETSPP"),
        "errors": errors,
    }
    if include_chunks:
        result["chunks"] = chunks
    return result


def inspect_logicx(logicx_path: str | Path, *, include_chunks: bool = False) -> dict[str, Any]:
    """Read-only inspection of a .logicx bundle (plists + ProjectData chunk walker)."""
    bundle = Path(logicx_path)
    if not bundle.exists():
        raise FileNotFoundError(f".logicx bundle not found: {bundle}")
    if not bundle.is_dir():
        raise NotADirectoryError(f".logicx path is not a directory bundle: {bundle}")

    proj_info_path = bundle / "Resources" / "ProjectInformation.plist"
    alt_dir = bundle / "Alternatives" / "000"
    metadata_path = alt_dir / "MetaData.plist"
    display_state_path = alt_dir / "DisplayState.plist"
    project_data_path = alt_dir / "ProjectData"
    info_strings_path = bundle / "Contents" / "Resources" / "en.lproj" / "InfoPlist.strings"

    proj_info = _safe_load_plist(proj_info_path)
    metadata = _safe_load_plist(metadata_path)
    display_state = _safe_load_plist(display_state_path)
    info_strings = _safe_load_plist(info_strings_path)

    pd_summary: dict[str, Any] | None = None
    if project_data_path.is_file():
        pd_summary = walk_project_data_chunks(project_data_path, include_chunks=include_chunks)

    total_bytes = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file())
    transients_present = [
        str(p.relative_to(bundle))
        for p in bundle.rglob("*")
        if p.name in TRANSIENT_BUNDLE_NAMES
    ]

    ds_summary: dict[str, Any] | None = None
    if display_state is not None:
        screensets = display_state.get("screensetDictArray", [])
        ds_summary = {
            "displayDataVersion": display_state.get("displayDataVersion"),
            "screensetCurrSlot": display_state.get("screensetCurrSlot"),
            "screenset_count": len(screensets) if isinstance(screensets, list) else 0,
            "keys": sorted(display_state.keys()),
        }

    alternatives = (
        sorted(p.name for p in (bundle / "Alternatives").iterdir() if p.is_dir())
        if (bundle / "Alternatives").is_dir()
        else []
    )

    return {
        "path": str(bundle),
        "bundle_bytes": total_bytes,
        "alternatives": alternatives,
        "transients_present": sorted(transients_present),
        "project_information": proj_info,
        "metadata": metadata,
        "display_state": ds_summary,
        "template_strings": info_strings,
        "project_data": pd_summary,
    }


def default_repo_root() -> Path:
    """Return the repository/plugin root directory."""
    return Path(__file__).resolve().parent.parent.parent


def resolve_template_path(template: str | Path, *, repo_root: Path | None = None) -> Path:
    """Resolve a template name or path to an existing .logicx bundle."""
    candidate = Path(template)
    if candidate.is_dir():
        return candidate

    search_roots: list[Path] = []
    if repo_root is not None:
        search_roots.append(repo_root / "templates")
    default_root = default_repo_root()
    if default_root != repo_root:
        search_roots.append(default_root / "templates")

    for root in search_roots:
        p = root / str(template)
        if p.is_dir():
            return p

    if str(template) in ("minimal.logicx", "Quickstart.logicx", "quickstart"):
        if LOGIC_QUICKSTART_TEMPLATE.is_dir():
            return LOGIC_QUICKSTART_TEMPLATE
        raise FileNotFoundError(
            f"Template .logicx not found: {template!r}. No Apple or third-party .logicx binaries "
            f"are redistributed in git; install Logic Pro (expected {LOGIC_QUICKSTART_TEMPLATE}) "
            "or pass an explicit --template /path/to/your.logicx."
        )

    app_tpl = LOGIC_APP_TEMPLATES_DIR / str(template)
    if app_tpl.is_dir():
        return app_tpl

    raise FileNotFoundError(
        f"Template .logicx not found: {template!r} (checked repo templates/ and Logic Pro.app). "
        "No Apple or third-party .logicx binaries are redistributed in git; install Logic Pro "
        "or pass an explicit --template /path/to/your.logicx."
    )


def clean_bundle(logicx_path: str | Path) -> list[str]:
    """Remove transient/heavy internals from a cloned .logicx bundle."""
    bundle = Path(logicx_path)
    _assert_not_protected_path(bundle)
    removed: list[str] = []
    # Collect deepest paths first so removing a parent doesn't invalidate children
    candidates = sorted(
        (p for p in bundle.rglob("*") if p.name in TRANSIENT_BUNDLE_NAMES),
        key=lambda x: len(x.parts),
        reverse=True,
    )
    for target in candidates:
        if not target.exists():
            continue
        rel = str(target.relative_to(bundle))
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        removed.append(rel)
    return sorted(removed)


def clone_template(
    template_path: str | Path,
    out_logicx_path: str | Path,
    *,
    project_name: str | None = None,
    clean: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Clone a template .logicx without mutating ProjectData bytes."""
    src = Path(template_path)
    dst = Path(out_logicx_path)
    if not src.is_dir():
        raise FileNotFoundError(f"template bundle not found: {src}")
    _assert_not_protected_path(dst)

    src_r = src.resolve()
    dst_r = dst.resolve()
    if src_r == dst_r or src_r in dst_r.parents or dst_r in src_r.parents:
        raise ValueError(
            f"template source and destination overlap ({src_r} vs {dst_r}); refusing to overwrite"
        )

    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"destination already exists: {dst}")
        shutil.rmtree(dst)

    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, symlinks=True)

    removed: list[str] = []
    if clean:
        removed = clean_bundle(dst)

    updated_plist = False
    if project_name:
        pi_path = dst / "Resources" / "ProjectInformation.plist"
        if pi_path.is_file():
            plist_data = plistlib.loads(pi_path.read_bytes())
            if isinstance(plist_data, dict):
                variant_names = plist_data.get("VariantNames")
                if isinstance(variant_names, dict):
                    variant_names["0"] = project_name
                else:
                    plist_data["VariantNames"] = {"0": project_name}
                # Preserve VariantNamesV2["0"] == "{PROJECT_NAME}" convention when present
                v2 = plist_data.get("VariantNamesV2")
                if not isinstance(v2, dict):
                    plist_data["VariantNamesV2"] = {"0": "{PROJECT_NAME}"}
                pi_path.write_bytes(plistlib.dumps(plist_data, fmt=plistlib.FMT_BINARY))
                updated_plist = True

    src_pd = src / "Alternatives" / "000" / "ProjectData"
    dst_pd = dst / "Alternatives" / "000" / "ProjectData"
    pd_unchanged = False
    pd_sha256: str | None = None
    if src_pd.is_file() and dst_pd.is_file():
        src_hash = _sha256_file(src_pd)
        dst_hash = _sha256_file(dst_pd)
        pd_unchanged = src_hash == dst_hash
        pd_sha256 = dst_hash
        if not pd_unchanged:
            raise RuntimeError("ProjectData checksum mismatch after template clone")

    return {
        "source": str(src),
        "destination": str(dst),
        "cleaned_entries": removed,
        "updated_project_info": updated_plist,
        "project_data_unchanged": pd_unchanged,
        "project_data_sha256": pd_sha256,
    }
