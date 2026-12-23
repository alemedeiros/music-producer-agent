"""Hybrid orchestrator: headless staging + build/logic-ax dry-run / execute driver."""

from __future__ import annotations

import json
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
from typing import Any

from .midi import compile_plan_to_smf, inspect_smf, write_smf
from .models import ProjectPlan
from .organization import build_organization_manifest
from .plugins import (
    default_au_inspector_path,
    export_aupreset,
    list_audio_units,
    resolve_plugin,
    validate_aupreset,
)
from .project import (
    LOGIC_QUICKSTART_TEMPLATE,
    _assert_not_protected_path,
    clone_template,
    default_repo_root,
    resolve_template_path,
)

LOGIC_APP_INFO_PLIST = Path("/Applications/Logic Pro.app/Contents/Info.plist")
TCC_REMEDIATION_TEXT = (
    "Grant Accessibility permission in System Settings > Privacy & Security > Accessibility "
    "to the compiled build/logic-ax binary (or terminal host), then re-run --execute."
)


def default_logic_ax_path(repo_root: Path | None = None) -> Path:
    root = repo_root or default_repo_root()
    return root / "build" / "logic-ax"


def _missing_logic_ax_payload(binary: Path) -> dict[str, Any]:
    return {
        "ok": False,
        "exit_code": 127,
        "error": "logic_ax_not_built",
        "binary": str(binary),
        "remediation": "Run ./scripts/build-swift.sh to compile build/logic-ax.",
    }


def run_logic_ax(
    args: list[str],
    *,
    logic_ax_bin: Path | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Invoke build/logic-ax and normalize JSON output, missing binary, and TCC exit code 2."""
    binary = logic_ax_bin or default_logic_ax_path()
    if not binary.is_file():
        return _missing_logic_ax_payload(binary)
    proc = subprocess.run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    payload: dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
            payload = parsed if isinstance(parsed, dict) else {"result": parsed}
        except json.JSONDecodeError:
            payload = {"raw_stdout": proc.stdout.strip()}
    if proc.returncode == 0:
        return {"ok": True, "exit_code": 0, "binary": str(binary), **payload}
    if proc.returncode == 2:
        return {
            "ok": False,
            "exit_code": 2,
            "error": payload.get("error", "accessibility_not_trusted"),
            "remediation": payload.get("remediation", TCC_REMEDIATION_TEXT),
            "binary": str(binary),
            **{k: v for k, v in payload.items() if k not in ("error", "remediation")},
        }
    return {
        "ok": False,
        "exit_code": proc.returncode,
        "error": payload.get("error", proc.stderr.strip() or f"logic-ax exited {proc.returncode}"),
        "binary": str(binary),
        **payload,
    }


def doctor(repo_root: Path | None = None) -> dict[str, Any]:
    """Read-only environment, Logic Pro, Swift helper, template, and TCC preflight diagnostics."""
    root = repo_root or default_repo_root()
    logic_version: str | None = None
    logic_build: str | None = None
    logic_bundle_id: str | None = None
    if LOGIC_APP_INFO_PLIST.is_file():
        info = plistlib.loads(LOGIC_APP_INFO_PLIST.read_bytes())
        logic_version = info.get("CFBundleShortVersionString")
        logic_build = info.get("CFBundleVersion")
        logic_bundle_id = info.get("CFBundleIdentifier")

    au_bin = default_au_inspector_path(root)
    ax_bin = default_logic_ax_path(root)
    ax_status: dict[str, Any] | None = None
    if ax_bin.is_file():
        ax_status = run_logic_ax(["--check-permissions"], logic_ax_bin=ax_bin, timeout=10.0)

    repo_minimal_tpl = root / "templates" / "minimal.logicx"
    au_catalog_info: dict[str, Any] | None = None
    try:
        au_res = list_audio_units(inspector_bin=au_bin, timeout=10.0)
        au_catalog_info = {"source": au_res["source"], "count": au_res["count"]}
    except Exception as exc:
        au_catalog_info = {"error": str(exc)}

    return {
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "logic_pro": {
            "installed": LOGIC_APP_INFO_PLIST.is_file(),
            "bundle_id": logic_bundle_id,
            "version": logic_version,
            "build": logic_build,
            "apple_script_dictionary": False,
            "dawproject_supported": False,
            "vst_supported": False,
        },
        "tools": {
            "swiftc": shutil.which("swiftc"),
            "osascript": shutil.which("osascript"),
            "auval": shutil.which("auval"),
            "au_inspector_built": au_bin.is_file(),
            "au_inspector_path": str(au_bin),
            "logic_ax_built": ax_bin.is_file(),
            "logic_ax_path": str(ax_bin),
        },
        "templates": {
            "repo_minimal_exists": repo_minimal_tpl.is_dir(),
            "repo_minimal_path": str(repo_minimal_tpl),
            "logic_quickstart_exists": LOGIC_QUICKSTART_TEMPLATE.is_dir(),
            "logic_quickstart_path": str(LOGIC_QUICKSTART_TEMPLATE),
        },
        "audio_units": au_catalog_info,
        "permissions": ax_status,
    }


def build_ax_plan(
    plan: ProjectPlan,
    *,
    logicx_path: str | Path,
    midi_path: str | Path,
    organization: dict[str, Any],
    plugin_resolutions: list[dict[str, Any]] | None = None,
    preset_paths: dict[str, str] | None = None,
    close_after_save: bool = False,
) -> dict[str, Any]:
    """Compile deterministic hybrid execution plan JSON (ax_plan.json)."""
    presets = preset_paths or {}
    resolutions = {r["track_id"]: r for r in (plugin_resolutions or [])}
    org_by_id = {t["id"]: t for t in organization.get("tracks", [])}
    plan_by_id = {t.id: t for t in plan.tracks}
    steps: list[dict[str, Any]] = [
        {
            "id": "activate_logic",
            "action": "activate",
            "classification": "[GUI-REQUIRED]",
            "description": "Activate Logic Pro application window",
        },
        {
            "id": "open_project",
            "action": "open_project",
            "classification": "[GUI-REQUIRED]",
            "path": str(logicx_path),
            "menu_command": "GMF_002_Open",
            "description": f"Open staged template bundle {Path(logicx_path).name}",
        },
        {
            "id": "wait_for_tracks",
            "action": "wait_for_window",
            "classification": "[GUI-REQUIRED]",
            "title_contains": plan.project_name,
            "timeout_ms": 15000,
            "description": f"Wait for Logic Pro window for {plan.project_name}",
        },
    ]
    if any(t.kind != "audio" for t in plan.tracks):
        steps.append(
            {
                "id": "import_midi",
                "action": "import_midi",
                "classification": "[GUI-REQUIRED]",
                "path": str(midi_path),
                "menu_command": "GMF_039_ImportMIDIFile",
                "import_tempo": True,
                "description": "Import staged multi-track SMF Type 1 MIDI file",
            }
        )

    for org_track in organization.get("tracks", []):
        tid = org_track["id"]
        plan_track = plan_by_id.get(tid)
        raw_name = plan_track.name if plan_track is not None else org_track["formatted_name"]
        if plan_track is not None and plan_track.kind == "audio":
            steps.append(
                {
                    "id": f"create_{tid}",
                    "action": "create_tracks",
                    "classification": "[GUI-REQUIRED]",
                    "kind": "audio",
                    "count": 1,
                    "description": f"Create audio track {raw_name}",
                }
            )
        steps.append(
            {
                "id": f"select_{tid}",
                "action": "select_track",
                "classification": "[GUI-REQUIRED]",
                "track_id": tid,
                "name": raw_name,
                "track_index": org_track["order"] + 1,
                "menu_command": "GMT_041_SearchAndSelectTrack",
                "description": f"Select track {raw_name}",
            }
        )
        res = resolutions.get(tid)
        if res and res.get("selected"):
            sel = res["selected"]
            steps.append(
                {
                    "id": f"plugin_{tid}",
                    "action": "load_patch",
                    "classification": "[GUI-REQUIRED]",
                    "track_id": tid,
                    "patch_name": sel["name"],
                    "manufacturer_name": sel.get("manufacturer_name", ""),
                    "plugin_name": sel.get("plugin_name") or sel["name"],
                    "au_type": sel["type"],
                    "au_subtype": sel["subtype"],
                    "au_manufacturer": sel["manufacturer"],
                    "aupreset_path": presets.get(tid),
                    "menu_command": "GMM_037_SearchAndAddPlugIn",
                }
            )
        for ins_res in (res or {}).get("inserts", []):
            if ins_res.get("selected"):
                sel_ins = ins_res["selected"]
                slot_idx = int(ins_res.get("slot_index", 0))
                steps.append(
                    {
                        "id": f"fx_{tid}_{slot_idx}",
                        "action": "load_patch",
                        "classification": "[GUI-REQUIRED]",
                        "track_id": tid,
                        "slot_index": slot_idx,
                        "patch_name": sel_ins["name"],
                        "manufacturer_name": sel_ins.get("manufacturer_name", ""),
                        "plugin_name": sel_ins.get("plugin_name") or sel_ins["name"],
                        "au_type": sel_ins["type"],
                        "au_subtype": sel_ins["subtype"],
                        "au_manufacturer": sel_ins["manufacturer"],
                        "aupreset_path": presets.get(f"{tid}__fx{slot_idx}"),
                        "menu_command": "GMM_037_SearchAndAddPlugIn",
                    }
                )
        steps.append(
            {
                "id": f"rename_{tid}",
                "action": "rename_track",
                "classification": "[GUI-REQUIRED]",
                "track_id": tid,
                "name": org_track["formatted_name"],
                "menu_command": "GMT_003_RenameTrack",
            }
        )
        steps.append(
            {
                "id": f"color_{tid}",
                "action": "color_track",
                "classification": "[GUI-REQUIRED]",
                "track_id": tid,
                "color_index": org_track["color"]["index"],
                "color_hex": org_track["color"]["hex"],
                "menu_command": "GMT_037_AssignTrackColor",
            }
        )

    for stack in organization.get("stacks", []):
        member_names = [
            org_by_id[mid]["formatted_name"]
            for mid in stack["track_ids"]
            if mid in org_by_id
        ]
        member_indices = [
            org_by_id[mid]["order"] + 1
            for mid in stack["track_ids"]
            if mid in org_by_id
        ]
        steps.append(
            {
                "id": f"stack_{stack['name'].lower().replace(' ', '_')}",
                "action": "create_track_stack",
                "classification": "[GUI-REQUIRED]",
                "name": stack["name"],
                "kind": stack["kind"],
                "track_ids": stack["track_ids"],
                "track_names": member_names,
                "track_indices": member_indices,
                "color_index": stack["color"]["index"],
                "menu_command": stack["logic_menu_command"],
                "direct_key_command_id": stack["direct_key_command_id"],
            }
        )

    steps.append(
        {
            "id": "save_project",
            "action": "save_project",
            "classification": "[GUI-REQUIRED]",
            "title_contains": plan.project_name,
            "menu_command": "GMF_007_Save",
        }
    )
    if close_after_save:
        steps.append(
            {
                "id": "close_project",
                "action": "close_project",
                "classification": "[GUI-REQUIRED]",
                "title_contains": plan.project_name,
                "timeout_ms": 8000,
                "menu_command": "GMF_016_CloseProject",
            }
        )

    return {
        "schema_version": 1,
        "project_name": plan.project_name,
        "project_path": str(logicx_path),
        "midi_path": str(midi_path),
        "bpm": plan.bpm,
        "time_signature": [plan.time_signature[0], plan.time_signature[1]],
        "key": plan.key,
        "mode": plan.mode,
        "step_count": len(steps),
        "steps": steps,
    }


def compile_plan_summary(plan: ProjectPlan, *, include_prefix: bool = True) -> dict[str, Any]:
    """Build deterministic read-only plan preview without touching disk."""
    org = build_organization_manifest(plan, include_prefix=include_prefix)
    midi = compile_plan_to_smf(plan)
    catalog: list[dict[str, Any]] | None = None
    try:
        catalog = list_audio_units()["units"]
    except Exception:
        catalog = []

    resolutions: list[dict[str, Any]] = []
    for t in plan.tracks:
        if t.plugin is not None:
            r = resolve_plugin(t.plugin.query, au_type=t.plugin.type, catalog=catalog)
            resolutions.append({"track_id": t.id, **r})

    base = Path("<out-dir>")
    logicx_path = base / f"{plan.project_name}.logicx"
    midi_path = base / "staged" / f"{plan.project_name}.mid"
    ax_plan = build_ax_plan(
        plan,
        logicx_path=logicx_path,
        midi_path=midi_path,
        organization=org,
        plugin_resolutions=resolutions,
    )
    return {
        "project_name": plan.project_name,
        "midi_track_count": len(midi.tracks),
        "organization": org,
        "plugin_resolutions": resolutions,
        "ax_plan": ax_plan,
    }


def scaffold_project(
    plan: ProjectPlan,
    out_dir: str | Path,
    *,
    template: str | None = None,
    include_prefix: bool = True,
    export_presets: bool = False,
    resolve_plugins: bool = True,
    close_after_save: bool = False,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Stage .logicx clone + .mid + presets + organization.json + ax_plan.json headlessly."""
    root = repo_root or default_repo_root()
    out = Path(out_dir)
    _assert_not_protected_path(out)
    staged_dir = out / "staged"
    presets_dir = staged_dir / "presets"
    _assert_not_protected_path(staged_dir)
    _assert_not_protected_path(presets_dir)
    staged_dir.mkdir(parents=True, exist_ok=True)
    presets_dir.mkdir(parents=True, exist_ok=True)

    # 1. Clone template .logicx (read-only ProjectData preserved byte-for-byte)
    tpl_name = template or plan.template
    tpl_path = resolve_template_path(tpl_name, repo_root=root)
    logicx_path = out / f"{plan.project_name}.logicx"
    clone_info = clone_template(
        tpl_path, logicx_path, project_name=plan.project_name, clean=True, overwrite=True
    )

    # 2. Compile & write SMF Type 1 .mid
    midi = compile_plan_to_smf(plan)
    midi_path = staged_dir / f"{plan.project_name}.mid"
    midi_bytes = write_smf(midi_path, midi)
    midi_info = inspect_smf(midi_path)

    # 3. Organization manifest
    org = build_organization_manifest(plan, include_prefix=include_prefix)
    org_path = staged_dir / "organization.json"
    org_path.write_text(json.dumps(org, indent=2) + "\n", encoding="utf-8")

    # 4. Plugin resolutions & preset staging
    plugin_resolutions: list[dict[str, Any]] = []
    staged_presets: dict[str, str] = {}
    preset_reports: list[dict[str, Any]] = []
    catalog: list[dict[str, Any]] = []
    if resolve_plugins and any(t.plugin is not None for t in plan.tracks):
        try:
            catalog = list_audio_units(inspector_bin=default_au_inspector_path(root))["units"]
        except Exception:
            catalog = []

    for t in plan.tracks:
        if t.plugin is None:
            continue
        res: dict[str, Any] = {"track_id": t.id, "query": t.plugin.query, "resolved": False}
        if resolve_plugins and t.plugin.query:
            r = resolve_plugin(t.plugin.query, au_type=t.plugin.type, catalog=catalog)
            res = {"track_id": t.id, **r}
        insert_resolutions: list[dict[str, Any]] = []
        for idx, ins in enumerate(t.plugin.inserts):
            ins_query = str(ins.get("query", ""))
            ins_type = str(ins.get("type", "aufx"))
            if resolve_plugins and ins_query:
                ins_r = resolve_plugin(ins_query, au_type=ins_type, catalog=catalog)
            else:
                ins_r = {"query": ins_query, "resolved": False}
            ins_key = f"{t.id}__fx{idx}"
            if ins.get("aupreset_path"):
                src_ins = Path(str(ins["aupreset_path"]))
                if not src_ins.is_file():
                    preset_reports.append(
                        {
                            "track_id": ins_key,
                            "mode": "copied",
                            "valid": False,
                            "path": str(src_ins),
                            "errors": ["file not found"],
                        }
                    )
                else:
                    dst_ins = presets_dir / f"{ins_key}_{src_ins.name}"
                    if not dst_ins.resolve().is_relative_to(presets_dir.resolve()):
                        raise ValueError(f"preset destination escapes presets directory: {dst_ins}")
                    shutil.copy2(src_ins, dst_ins)
                    val_ins = validate_aupreset(dst_ins)
                    if val_ins.get("valid"):
                        staged_presets[ins_key] = str(dst_ins)
                    preset_reports.append({"track_id": ins_key, "mode": "copied", **val_ins})
            insert_resolutions.append({"slot_index": idx, **ins_r})
        res["inserts"] = insert_resolutions
        plugin_resolutions.append(res)

        if t.plugin.aupreset_path:
            src_preset = Path(t.plugin.aupreset_path)
            if not src_preset.is_file():
                preset_reports.append(
                    {
                        "track_id": t.id,
                        "mode": "copied",
                        "valid": False,
                        "path": str(src_preset),
                        "errors": ["file not found"],
                    }
                )
            else:
                dst_preset = presets_dir / f"{t.id}_{src_preset.name}"
                if not dst_preset.resolve().is_relative_to(presets_dir.resolve()):
                    raise ValueError(f"preset destination escapes presets directory: {dst_preset}")
                shutil.copy2(src_preset, dst_preset)
                val = validate_aupreset(dst_preset)
                if val.get("valid"):
                    staged_presets[t.id] = str(dst_preset)
                preset_reports.append({"track_id": t.id, "mode": "copied", **val})
        elif export_presets and res.get("resolved"):
            dst_preset = presets_dir / f"{t.id}.aupreset"
            if not dst_preset.resolve().is_relative_to(presets_dir.resolve()):
                raise ValueError(f"preset destination escapes presets directory: {dst_preset}")
            exp = export_aupreset(
                query=t.plugin.query,
                out_path=dst_preset,
                au_type=t.plugin.type,
                preset_number=t.plugin.preset_number,
                name=t.plugin.preset_name,
                inspector_bin=default_au_inspector_path(root),
            )
            if exp.get("ok"):
                staged_presets[t.id] = str(dst_preset)
            preset_reports.append({"track_id": t.id, "mode": "exported", **exp})

    # 5. Deterministic AX execution plan
    ax_plan = build_ax_plan(
        plan,
        logicx_path=logicx_path,
        midi_path=midi_path,
        organization=org,
        plugin_resolutions=plugin_resolutions,
        preset_paths=staged_presets,
        close_after_save=close_after_save,
    )
    ax_plan_path = staged_dir / "ax_plan.json"
    ax_plan_path.write_text(json.dumps(ax_plan, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "project_name": plan.project_name,
        "out_dir": str(out),
        "logicx_path": str(logicx_path),
        "midi_path": str(midi_path),
        "midi_bytes": midi_bytes,
        "organization_path": str(org_path),
        "ax_plan_path": str(ax_plan_path),
        "presets_dir": str(presets_dir),
        "staged_presets": staged_presets,
        "preset_reports": preset_reports,
        "clone": clone_info,
        "midi_summary": {
            "format": midi_info["format"],
            "ppq": midi_info["ppq"],
            "track_count": midi_info["track_count"],
            "tempos": midi_info["tempos"],
            "markers": midi_info["markers"],
        },
        "plugin_resolutions": plugin_resolutions,
        "organization_errors": org["validation_errors"],
    }


def apply_plan(
    plan: ProjectPlan,
    out_dir: str | Path,
    *,
    dry_run: bool = True,
    execute: bool = False,
    template: str | None = None,
    include_prefix: bool = True,
    logic_ax_bin: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Scaffold project headlessly and invoke build/logic-ax in --dry-run or --execute mode."""
    scaffold_result = scaffold_project(
        plan,
        out_dir,
        template=template,
        include_prefix=include_prefix,
        repo_root=repo_root,
    )
    ax_plan_path = scaffold_result["ax_plan_path"]
    mode = "execute" if execute else "dry-run"
    flag = "--execute" if execute else "--dry-run"
    ax_bin = logic_ax_bin or default_logic_ax_path(repo_root)
    if ax_bin.is_file():
        ax_result = run_logic_ax([flag, "--plan", ax_plan_path], logic_ax_bin=ax_bin)
    elif mode == "dry-run":
        plan_data = json.loads(Path(ax_plan_path).read_text(encoding="utf-8"))
        ax_result = {
            "ok": True,
            "exit_code": 0,
            "dry_run": True,
            "fallback": "python-dry-run",
            "note": "build/logic-ax not compiled; returning validated ax_plan steps",
            "step_count": plan_data["step_count"],
            "steps": plan_data["steps"],
        }
    else:
        ax_result = _missing_logic_ax_payload(ax_bin)

    return {
        "ok": scaffold_result["ok"] and ax_result.get("ok", False),
        "mode": mode,
        "scaffold": scaffold_result,
        "ax": ax_result,
        "exit_code": 0 if ax_result.get("ok") else int(ax_result.get("exit_code", 1)),
    }
