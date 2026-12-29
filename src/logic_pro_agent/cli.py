"""Command-line interface for music-producer-agent (`bin/music-producer-agent`, `bin/logic-agent`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from .driver import apply_plan, compile_plan_summary, doctor, scaffold_project
from .midi import compile_plan_to_smf, inspect_smf, write_smf
from .models import PlanValidationError, VALID_AU_TYPES, load_project_plan
from .obs import (
    OBSWebSocketClient,
    build_coreaudio_input_settings,
    build_scrcpy_camera_cmd,
    check_scrcpy_available,
    generate_scene_collection,
    generate_vertical_basic_ini,
    sanitize_device_name,
    write_with_backup,
)
from .plugins import export_aupreset, list_audio_units, resolve_plugin
from .project import inspect_logicx
from .reels import (
    COLLAGE_INPUT_COUNTS,
    DEFAULT_FPS,
    DEFAULT_SILENCE_FLOOR_DB,
    DEFAULT_TARGET_LUFS,
    DEFAULT_TRUE_PEAK_DBTP,
    analyze_take,
    render_collage,
    render_crop,
    swap_and_normalize,
    sync_audio_video,
)
from .tankb import (
    TANKB_IR_SAMPLE_RATE,
    check_backing_tracks,
    convert_ir_wav,
    detect_tankb_hardware,
    list_midi_ports,
    monitor_midi,
    render_bank_cheatsheet,
    send_midi_pc,
    validate_bank_map,
    validate_ir_wav,
)


def _emit(payload: Any, *, as_json: bool) -> None:
    if as_json or isinstance(payload, dict):
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(str(payload))


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = doctor()
    if args.json:
        _emit(report, as_json=True)
    else:
        lp = report["logic_pro"]
        tools = report["tools"]
        au = report["audio_units"] or {}
        print(f"Platform: {report['platform']['system']} {report['platform']['machine']} (Python {report['platform']['python_version']})")
        print(f"Logic Pro: {lp['version']} ({lp['build']}) installed={lp['installed']}")
        print(f"Tools: swiftc={bool(tools['swiftc'])} auval={bool(tools['auval'])} au-inspector={tools['au_inspector_built']} logic-ax={tools['logic_ax_built']}")
        print(f"Audio Units: count={au.get('count')} source={au.get('source', au.get('error'))}")
        perms = report["permissions"]
        if perms:
            print(f"TCC Accessibility: trusted={perms.get('accessibility_trusted')} post_event={perms.get('post_event_access')}")
        else:
            print("TCC Accessibility: build/logic-ax not compiled")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    report = inspect_logicx(args.project, include_chunks=args.chunks)
    if args.json:
        _emit(report, as_json=True)
    else:
        md = report.get("metadata") or {}
        pd = report.get("project_data") or {}
        print(f"Bundle: {report['path']} ({report['bundle_bytes']} B)")
        print(f"Metadata: BPM={md.get('BeatsPerMinute')} Tracks={md.get('NumberOfTracks')} SR={md.get('SampleRate')} Key={md.get('SongKey')} {md.get('SongGenderKey')} Version={md.get('Version')}")
        if pd:
            print(f"ProjectData: ver={pd.get('format_version')} chunks={pd.get('chunk_count')} exact_eof={pd.get('exact_eof')} bplist00={pd.get('embedded_bplist00_count')} GAMETSPP={pd.get('embedded_gametspp_count')}")
            if args.chunks:
                for c in pd.get("chunks", [])[:50]:
                    print(f"  [{c['index']:04d}] @{c['offset']:08d} {c['tag']} ({c['reversed_tag']}) v{c['version']} sub={c['subtype']} len={c['payload_bytes']}")
    return 0


def _cmd_plugins_list(args: argparse.Namespace) -> int:
    res = list_audio_units(au_type=args.type, query=args.query)
    if args.json:
        _emit(res, as_json=True)
    else:
        print(f"Audio Units ({res['count']}, source={res['source']}):")
        for u in res["units"]:
            print(f"  {u['type']} {u['subtype']} {u['manufacturer']}  {u['name']}")
    return 0


def _cmd_plugins_resolve(args: argparse.Namespace) -> int:
    res = resolve_plugin(args.query, au_type=args.type)
    if args.json:
        _emit(res, as_json=True)
    else:
        if res["resolved"]:
            sel = res["selected"]
            print(f"Resolved: {sel['name']} ({sel['type']} {sel['subtype']} {sel['manufacturer']})")
        else:
            print(f"Unresolved: {args.query}")
        if res["explanation"]:
            print(f"Note: {res['explanation']}")
    return 0 if res["resolved"] else 1


def _cmd_midi_compile(args: argparse.Namespace) -> int:
    plan = load_project_plan(args.plan)
    mf = compile_plan_to_smf(plan)
    nbytes = write_smf(args.out, mf)
    summary = inspect_smf(args.out)
    payload = {"ok": True, "out": str(args.out), "bytes": nbytes, "summary": summary}
    if args.json:
        _emit(payload, as_json=True)
    else:
        print(f"Wrote {nbytes} B to {args.out} ({summary['track_count']} tracks, ppq={summary['ppq']})")
    return 0


def _cmd_midi_inspect(args: argparse.Namespace) -> int:
    summary = inspect_smf(args.file)
    if args.json:
        _emit(summary, as_json=True)
    else:
        print(f"SMF Format {summary['format']} ppq={summary['ppq']} tracks={summary['track_count']} bytes={summary['bytes']}")
        if summary["tempos"]:
            print(f"Tempos: {summary['tempos']}")
        if summary["time_signatures"]:
            print(f"Time Signatures: {summary['time_signatures']}")
        if summary["markers"]:
            print(f"Markers: {summary['markers']}")
        for t in summary["tracks"]:
            print(f"  Track {t['index']}: name={t['name']!r} notes={t['note_count']} cc={t['cc_count']} ch={t['channels']}")
    return 0


def _cmd_preset_export(args: argparse.Namespace) -> int:
    res = export_aupreset(
        query=args.query,
        out_path=args.out,
        au_type=args.type,
        preset_number=args.preset_number,
        name=args.name,
    )
    _emit(res, as_json=args.json)
    return 0 if res.get("ok") else 1


def _cmd_scaffold(args: argparse.Namespace) -> int:
    plan = load_project_plan(args.plan)
    res = scaffold_project(plan, args.out_dir, template=args.template)
    if args.json:
        _emit(res, as_json=True)
    else:
        print(f"Scaffolded {res['project_name']} -> {res['out_dir']}")
        print(f"  .logicx: {res['logicx_path']} (ProjectData unchanged={res['clone']['project_data_unchanged']})")
        print(f"  .mid:    {res['midi_path']} ({res['midi_bytes']} B)")
        print(f"  org:     {res['organization_path']}")
        print(f"  ax_plan: {res['ax_plan_path']}")
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    plan = load_project_plan(args.plan)
    res = compile_plan_summary(plan)
    if args.json:
        _emit(res, as_json=True)
    else:
        ax = res["ax_plan"]
        print(f"Plan: {res['project_name']} ({res['midi_track_count']} MIDI tracks, {ax['step_count']} AX steps)")
        for s in ax["steps"]:
            print(f"  {s['classification']} {s['id']}: {s['action']}")
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    plan = load_project_plan(args.plan)
    do_execute = bool(args.execute)
    res = apply_plan(
        plan,
        args.out_dir,
        dry_run=not do_execute,
        execute=do_execute,
        template=args.template,
    )
    _emit(res, as_json=args.json)
    return int(res.get("exit_code", 0 if res.get("ok") else 1))


def _obs_client(args: argparse.Namespace) -> OBSWebSocketClient:
    return OBSWebSocketClient(
        host=args.host,
        port=args.port,
        password=args.password,
        timeout=args.timeout,
    )


def _cmd_obs_scenes_list(args: argparse.Namespace) -> int:
    with _obs_client(args) as client:
        data = client.get_scene_list()
    _emit({"ok": True, **data}, as_json=True)
    return 0


def _cmd_obs_scenes_switch(args: argparse.Namespace) -> int:
    with _obs_client(args) as client:
        data = client.set_current_program_scene(args.name)
    _emit({"ok": True, "scene": args.name, **data}, as_json=True)
    return 0


def _cmd_obs_input_mute_get(args: argparse.Namespace) -> int:
    with _obs_client(args) as client:
        muted = client.get_input_mute(args.name)
    _emit({"ok": True, "input_name": args.name, "input_muted": muted}, as_json=True)
    return 0


def _cmd_obs_input_mute_set(args: argparse.Namespace) -> int:
    muted = args.muted == "true"
    with _obs_client(args) as client:
        data = client.set_input_mute(args.name, muted)
    _emit({"ok": True, "input_name": args.name, "input_muted": muted, **data}, as_json=True)
    return 0


def _cmd_obs_input_monitor_get(args: argparse.Namespace) -> int:
    with _obs_client(args) as client:
        monitor_type = client.get_input_audio_monitor_type(args.name)
    _emit({"ok": True, "input_name": args.name, "monitor_type": monitor_type}, as_json=True)
    return 0


def _cmd_obs_transform(args: argparse.Namespace) -> int:
    transform = json.loads(args.transform_json)
    if not isinstance(transform, dict):
        raise ValueError("--transform-json must decode to a JSON object")
    with _obs_client(args) as client:
        data = client.set_scene_item_transform(args.scene, args.item_id, transform)
    _emit({"ok": True, "scene": args.scene, "item_id": args.item_id, **data}, as_json=True)
    return 0


def _cmd_obs_record(args: argparse.Namespace) -> int:
    with _obs_client(args) as client:
        data = client.start_record() if args.action == "start" else client.stop_record()
    _emit({"ok": True, "action": args.action, **data}, as_json=True)
    return 0


def _cmd_obs_map_channels(args: argparse.Namespace) -> int:
    channels = [int(part.strip()) for part in args.channels.split(",") if part.strip()]
    settings = build_coreaudio_input_settings(
        args.device,
        channels,
        device_id=args.device_id,
        enable_downmix=False,
    )
    payload = {
        "ok": True,
        "device": args.device,
        "sanitized_device": sanitize_device_name(args.device),
        "settings": settings,
    }
    _emit(payload, as_json=True)
    return 0


def _cmd_obs_generate_profile(args: argparse.Namespace) -> int:
    ini_text = generate_vertical_basic_ini(
        width=args.width,
        height=args.height,
        fps=args.fps,
        sample_rate=args.sample_rate,
        encoder=args.encoder,
        rec_format=args.rec_format,
        rec_path=args.rec_path,
    )
    res = write_with_backup(args.out, ini_text)
    _emit(res, as_json=True)
    return 0


def _cmd_obs_generate_scenes(args: argparse.Namespace) -> int:
    channels = (
        [int(part.strip()) for part in args.audio_channels.split(",") if part.strip()]
        if args.audio_channels
        else None
    )
    doc = generate_scene_collection(
        args.name,
        width=args.width,
        height=args.height,
        camera_source=args.camera_source,
        audio_source=args.audio_source,
        audio_device_id=args.audio_device_id,
        audio_channels=channels,
    )
    res = write_with_backup(args.out, json.dumps(doc, indent=2) + "\n")
    _emit({**res, "scene_count": len(doc["scene_order"])}, as_json=True)
    return 0


def _cmd_obs_scrcpy_cmd(args: argparse.Namespace) -> int:
    cmd = build_scrcpy_camera_cmd(
        serial=args.serial,
        camera_facing=args.facing,
        camera_size=args.size,
        camera_fps=args.fps,
        capture_orientation=args.orientation,
        no_audio=not args.with_audio,
        window_title=args.title,
    )
    resolved = check_scrcpy_available()
    _emit({"ok": True, "scrcpy_installed": bool(resolved), "scrcpy_path": resolved, "cmd": cmd}, as_json=True)
    return 0


def _cmd_reels_analyze(args: argparse.Namespace) -> int:
    res = analyze_take(args.media, silence_floor_db=args.silence_floor_db)
    _emit(res, as_json=True)
    return 0


def _cmd_reels_sync(args: argparse.Namespace) -> int:
    res = sync_audio_video(
        args.video,
        args.audio,
        args.out,
        offset_ms=args.offset_ms,
        target_lufs=args.target_lufs,
        true_peak_dbtp=args.true_peak,
        fps=args.fps,
        trim_pre_roll_sec=args.trim_pre_roll_sec,
        dry_run=args.dry_run,
    )
    _emit(res, as_json=True)
    return 0


def _cmd_reels_normalize(args: argparse.Namespace) -> int:
    res = swap_and_normalize(
        args.input,
        args.out,
        audio_path=args.audio,
        offset_ms=args.offset_ms,
        target_lufs=args.target_lufs,
        true_peak_dbtp=args.true_peak,
        fps=args.fps,
        trim_pre_roll_sec=args.trim_pre_roll_sec,
        dry_run=args.dry_run,
    )
    _emit(res, as_json=True)
    return 0


def _cmd_reels_crop(args: argparse.Namespace) -> int:
    res = render_crop(
        args.input,
        args.out,
        width=args.width,
        height=args.height,
        fps=args.fps,
        anchor=args.anchor,
        dry_run=args.dry_run,
    )
    _emit(res, as_json=True)
    return 0


def _cmd_reels_collage(args: argparse.Namespace) -> int:
    res = render_collage(
        args.inputs,
        args.out,
        layout=args.layout,
        width=args.width,
        height=args.height,
        fps=args.fps,
        audio_index=args.audio_index,
        dry_run=args.dry_run,
    )
    _emit(res, as_json=True)
    return 0


def _cmd_tankb_doctor(args: argparse.Namespace) -> int:
    report = detect_tankb_hardware()
    if args.json:
        _emit(report, as_json=True)
    else:
        print(f"Tank-B detected: {report['tankb_detected']} (USB {report['target_usb_id']['vid']}:{report['target_usb_id']['pid']})")
        print(f"USB devices: {len(report['usb_devices'])}, CoreAudio: {len(report['coreaudio_devices'])}")
        mb = report["midi_bridge"]
        print(f"MIDI bridge: built={mb['built']} online_jieli={len(mb['online_jieli_devices'])} offline_ignored={mb['offline_jieli_count']}")
        apps = report["apps"]
        print(f"M-EFCS: installed={apps['m_efcs']['installed']} version={apps['m_efcs']['version']}")
        print(f"M-Flasher: installed={apps['m_flasher']['installed']} compatible=False")
        for w in report["warnings"]:
            print(f"WARNING: {w}")
    return 0


def _cmd_tankb_midi_list(args: argparse.Namespace) -> int:
    res = list_midi_ports()
    _emit(res, as_json=True)
    return int(res.get("exit_code", 0 if res.get("ok") else 1))


def _cmd_tankb_midi_pc(args: argparse.Namespace) -> int:
    res = send_midi_pc(
        args.slot,
        device_uid=args.uid,
        channel=args.channel,
        execute=bool(args.execute),
    )
    _emit(res, as_json=True)
    return int(res.get("exit_code", 0 if res.get("ok") else 1))


def _cmd_tankb_midi_monitor(args: argparse.Namespace) -> int:
    res = monitor_midi(args.uid, seconds=args.seconds)
    _emit(res, as_json=True)
    return int(res.get("exit_code", 0 if res.get("ok") else 1))


def _cmd_tankb_ir_validate(args: argparse.Namespace) -> int:
    res = validate_ir_wav(args.path, use_ffprobe_fallback=args.ffprobe_fallback)
    _emit(res, as_json=True)
    return 0 if res.get("ok") else 1


def _cmd_tankb_ir_convert(args: argparse.Namespace) -> int:
    res = convert_ir_wav(
        args.src,
        args.out,
        trim_db=args.trim_db,
        pad_or_trim=not args.no_pad_trim,
    )
    _emit(res, as_json=True)
    return 0 if res.get("ok") else 1


def _cmd_tankb_backing_check(args: argparse.Namespace) -> int:
    res = check_backing_tracks(
        args.dir,
        target_sr=args.sample_rate,
        target_channels=args.channels,
        max_tp_dbtp=args.max_tp,
    )
    _emit(res, as_json=True)
    return 0 if res.get("ok") else 1


def _cmd_tankb_bank_map_validate(args: argparse.Namespace) -> int:
    res = validate_bank_map(args.path)
    _emit(res, as_json=True)
    return 0 if res.get("ok") else 1


def _cmd_tankb_bank_map_render(args: argparse.Namespace) -> int:
    p = Path(args.path).expanduser()
    bank_map = json.loads(p.read_text(encoding="utf-8"))
    validation = validate_bank_map(bank_map)
    if not validation["ok"]:
        _emit({"ok": False, "error": "invalid_bank_map", "validation": validation}, as_json=True)
        return 1
    md = render_bank_cheatsheet(bank_map)
    out_p = Path(args.out).expanduser()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(md, encoding="utf-8")
    _emit({"ok": True, "source": str(p), "out": str(out_p), "bytes": len(md.encode("utf-8"))}, as_json=True)
    return 0


def _add_obs_ws_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4455)
    parser.add_argument("--password", help="Defaults to OBS_WEBSOCKET_PASSWORD env var")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    prog_name = Path(sys.argv[0]).name if sys.argv and sys.argv[0] else "music-producer-agent"
    parser = argparse.ArgumentParser(
        prog=prog_name,
        description="macOS + Logic Pro personal music-production agent toolkit",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Inspect host, Logic Pro, AU tools, and TCC readiness")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_ins = sub.add_parser("inspect", help="Read-only inspection of a .logicx project bundle")
    p_ins.add_argument("project", help="Path to .logicx bundle")
    p_ins.add_argument("--chunks", action="store_true", help="Include full ProjectData chunk list")
    p_ins.add_argument("--json", action="store_true")
    p_ins.set_defaults(func=_cmd_inspect)

    p_plg = sub.add_parser("plugins", help="Audio Unit discovery and VST->AU resolution")
    plg_sub = p_plg.add_subparsers(dest="plugins_command", required=True)

    p_plg_list = plg_sub.add_parser("list", help="List installed Audio Units")
    p_plg_list.add_argument("--type", choices=tuple(sorted(VALID_AU_TYPES)))
    p_plg_list.add_argument("--query")
    p_plg_list.add_argument("--json", action="store_true")
    p_plg_list.set_defaults(func=_cmd_plugins_list)

    p_plg_res = plg_sub.add_parser("resolve", help="Resolve plugin query to AU (explains VST/VST3)")
    p_plg_res.add_argument("query")
    p_plg_res.add_argument("--type", choices=tuple(sorted(VALID_AU_TYPES)))
    p_plg_res.add_argument("--json", action="store_true")
    p_plg_res.set_defaults(func=_cmd_plugins_resolve)

    p_midi = sub.add_parser("midi", help="SMF Type 1 compilation and inspection")
    midi_sub = p_midi.add_subparsers(dest="midi_command", required=True)

    p_midi_c = midi_sub.add_parser("compile", help="Compile ProjectPlan JSON to SMF Type 1 .mid")
    p_midi_c.add_argument("plan")
    p_midi_c.add_argument("--out", required=True)
    p_midi_c.add_argument("--json", action="store_true")
    p_midi_c.set_defaults(func=_cmd_midi_compile)

    p_midi_i = midi_sub.add_parser("inspect", help="Inspect a Standard MIDI File")
    p_midi_i.add_argument("file")
    p_midi_i.add_argument("--json", action="store_true")
    p_midi_i.set_defaults(func=_cmd_midi_inspect)

    p_pre = sub.add_parser("preset", help="Audio Unit .aupreset utilities")
    pre_sub = p_pre.add_subparsers(dest="preset_command", required=True)

    p_pre_e = pre_sub.add_parser("export", help="Export .aupreset via build/au-inspector")
    p_pre_e.add_argument("--query", required=True)
    p_pre_e.add_argument("--out", required=True)
    p_pre_e.add_argument("--type", choices=tuple(sorted(VALID_AU_TYPES)))
    p_pre_e.add_argument("--preset-number", type=int)
    p_pre_e.add_argument("--name")
    p_pre_e.add_argument("--json", action="store_true")
    p_pre_e.set_defaults(func=_cmd_preset_export)

    p_scaf = sub.add_parser("scaffold", help="Headlessly stage .logicx + .mid + organization + ax_plan")
    p_scaf.add_argument("plan")
    p_scaf.add_argument("--out-dir", required=True)
    p_scaf.add_argument("--template")
    p_scaf.add_argument("--json", action="store_true")
    p_scaf.set_defaults(func=_cmd_scaffold)

    p_plan = sub.add_parser("plan", help="Compile and print deterministic execution plan")
    p_plan.add_argument("plan")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=_cmd_plan)

    p_app = sub.add_parser("apply", help="Scaffold project and run logic-ax (--dry-run or --execute)")
    p_app.add_argument("plan")
    p_app.add_argument("--out-dir", required=True)
    p_app.add_argument("--template")
    mode_grp = p_app.add_mutually_exclusive_group()
    mode_grp.add_argument("--dry-run", action="store_true", default=True)
    mode_grp.add_argument("--execute", action="store_true")
    p_app.add_argument("--json", action="store_true")
    p_app.set_defaults(func=_cmd_apply)

    p_obs = sub.add_parser("obs", help="OBS Studio WebSocket v5, CoreAudio mapping, profile & scrcpy helpers")
    obs_sub = p_obs.add_subparsers(dest="obs_command", required=True)

    p_obs_sc = obs_sub.add_parser("scenes", help="List or switch OBS program scenes")
    obs_sc_sub = p_obs_sc.add_subparsers(dest="obs_scenes_command", required=True)
    p_obs_sc_l = obs_sc_sub.add_parser("list", help="Call GetSceneList")
    _add_obs_ws_args(p_obs_sc_l)
    p_obs_sc_l.set_defaults(func=_cmd_obs_scenes_list)
    p_obs_sc_s = obs_sc_sub.add_parser("switch", help="Call SetCurrentProgramScene")
    p_obs_sc_s.add_argument("--name", required=True)
    _add_obs_ws_args(p_obs_sc_s)
    p_obs_sc_s.set_defaults(func=_cmd_obs_scenes_switch)

    p_obs_in = obs_sub.add_parser("input", help="Inspect/toggle OBS input mute and monitor type")
    obs_in_sub = p_obs_in.add_subparsers(dest="obs_input_command", required=True)
    p_obs_mg = obs_in_sub.add_parser("mute-get", help="Call GetInputMute")
    p_obs_mg.add_argument("--name", required=True)
    _add_obs_ws_args(p_obs_mg)
    p_obs_mg.set_defaults(func=_cmd_obs_input_mute_get)
    p_obs_ms = obs_in_sub.add_parser("mute-set", help="Call SetInputMute")
    p_obs_ms.add_argument("--name", required=True)
    p_obs_ms.add_argument("--muted", choices=("true", "false"), required=True)
    _add_obs_ws_args(p_obs_ms)
    p_obs_ms.set_defaults(func=_cmd_obs_input_mute_set)
    p_obs_mon = obs_in_sub.add_parser("monitor-get", help="Call GetInputAudioMonitorType")
    p_obs_mon.add_argument("--name", required=True)
    _add_obs_ws_args(p_obs_mon)
    p_obs_mon.set_defaults(func=_cmd_obs_input_monitor_get)

    p_obs_tr = obs_sub.add_parser("transform", help="Call SetSceneItemTransform")
    p_obs_tr.add_argument("--scene", required=True)
    p_obs_tr.add_argument("--item-id", type=int, required=True)
    p_obs_tr.add_argument("--transform-json", required=True)
    _add_obs_ws_args(p_obs_tr)
    p_obs_tr.set_defaults(func=_cmd_obs_transform)

    p_obs_rec = obs_sub.add_parser("record", help="Call StartRecord or StopRecord")
    p_obs_rec.add_argument("action", choices=("start", "stop"))
    _add_obs_ws_args(p_obs_rec)
    p_obs_rec.set_defaults(func=_cmd_obs_record)

    p_obs_map = obs_sub.add_parser("map-channels", help="Build exact macOS CoreAudio channel keys")
    p_obs_map.add_argument("--device", required=True)
    p_obs_map.add_argument("--channels", required=True, help="Comma-separated 1-based channels, e.g. 1,2")
    p_obs_map.add_argument("--device-id")
    p_obs_map.add_argument("--json", action="store_true")
    p_obs_map.set_defaults(func=_cmd_obs_map_channels)

    p_obs_prof = obs_sub.add_parser("generate-profile", help="Write vertical 9:16 basic.ini with backup")
    p_obs_prof.add_argument("--out", required=True)
    p_obs_prof.add_argument("--width", type=int, default=1080)
    p_obs_prof.add_argument("--height", type=int, default=1920)
    p_obs_prof.add_argument("--fps", type=int, default=30)
    p_obs_prof.add_argument("--sample-rate", type=int, default=48000)
    p_obs_prof.add_argument("--encoder", default="vt_h264_hw")
    p_obs_prof.add_argument("--rec-format", default="hybrid_mov")
    p_obs_prof.add_argument("--rec-path")
    p_obs_prof.add_argument("--json", action="store_true")
    p_obs_prof.set_defaults(func=_cmd_obs_generate_profile)

    p_obs_sgen = obs_sub.add_parser("generate-scenes", help="Write multi-scene JSON collection with backup")
    p_obs_sgen.add_argument("--name", required=True)
    p_obs_sgen.add_argument("--out", required=True)
    p_obs_sgen.add_argument("--width", type=int, default=1080)
    p_obs_sgen.add_argument("--height", type=int, default=1920)
    p_obs_sgen.add_argument("--camera-source", default="Camera")
    p_obs_sgen.add_argument("--audio-source", default="Audio Interface")
    p_obs_sgen.add_argument("--audio-device-id")
    p_obs_sgen.add_argument("--audio-channels", default="1,2")
    p_obs_sgen.add_argument("--json", action="store_true")
    p_obs_sgen.set_defaults(func=_cmd_obs_generate_scenes)

    p_obs_scr = obs_sub.add_parser("scrcpy-cmd", help="Build scrcpy vertical Android USB camera command")
    p_obs_scr.add_argument("--serial")
    p_obs_scr.add_argument("--facing", choices=("back", "front", "external"), default="back")
    p_obs_scr.add_argument("--size", default="1920x1080")
    p_obs_scr.add_argument("--fps", type=int, default=30)
    p_obs_scr.add_argument("--orientation", type=int, choices=(0, 90, 180, 270), default=90)
    p_obs_scr.add_argument("--with-audio", action="store_true")
    p_obs_scr.add_argument("--title", default="Android Camera")
    p_obs_scr.add_argument("--json", action="store_true")
    p_obs_scr.set_defaults(func=_cmd_obs_scrcpy_cmd)

    p_reels = sub.add_parser("reels", help="Vertical 9:16 Reels analysis, sync, loudnorm, crop & collage")
    reels_sub = p_reels.add_subparsers(dest="reels_command", required=True)

    p_r_an = reels_sub.add_parser("analyze", help="Analyze take with ffprobe + volumedetect/astats/ebur128")
    p_r_an.add_argument("media")
    p_r_an.add_argument("--silence-floor-db", type=float, default=DEFAULT_SILENCE_FLOOR_DB)
    p_r_an.add_argument("--json", action="store_true")
    p_r_an.set_defaults(func=_cmd_reels_analyze)

    p_r_sy = reels_sub.add_parser("sync", help="Sync audio to video (optional numpy FFT) and normalize")
    p_r_sy.add_argument("--video", required=True)
    p_r_sy.add_argument("--audio", required=True)
    p_r_sy.add_argument("--out")
    p_r_sy.add_argument("--offset-ms", type=float)
    p_r_sy.add_argument("--target-lufs", type=float, default=DEFAULT_TARGET_LUFS)
    p_r_sy.add_argument("--true-peak", type=float, default=DEFAULT_TRUE_PEAK_DBTP)
    p_r_sy.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p_r_sy.add_argument("--trim-pre-roll-sec", type=float, default=0.0)
    p_r_sy.add_argument("--dry-run", action="store_true")
    p_r_sy.add_argument("--json", action="store_true")
    p_r_sy.set_defaults(func=_cmd_reels_sync)

    p_r_nm = reels_sub.add_parser("normalize", help="Two-pass EBU R128 loudness normalizer + optional swap")
    p_r_nm.add_argument("--input", required=True)
    p_r_nm.add_argument("--out", required=True)
    p_r_nm.add_argument("--audio")
    p_r_nm.add_argument("--offset-ms", type=float, default=0.0)
    p_r_nm.add_argument("--target-lufs", type=float, default=DEFAULT_TARGET_LUFS)
    p_r_nm.add_argument("--true-peak", type=float, default=DEFAULT_TRUE_PEAK_DBTP)
    p_r_nm.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p_r_nm.add_argument("--trim-pre-roll-sec", type=float, default=0.0)
    p_r_nm.add_argument("--dry-run", action="store_true")
    p_r_nm.add_argument("--json", action="store_true")
    p_r_nm.set_defaults(func=_cmd_reels_normalize)

    p_r_cr = reels_sub.add_parser("crop", help="Crop/scale clip to vertical 9:16 CFR")
    p_r_cr.add_argument("--input", required=True)
    p_r_cr.add_argument("--out", required=True)
    p_r_cr.add_argument("--width", type=int, default=1080)
    p_r_cr.add_argument("--height", type=int, default=1920)
    p_r_cr.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p_r_cr.add_argument("--anchor", choices=("center", "top", "bottom", "left", "right"), default="center")
    p_r_cr.add_argument("--dry-run", action="store_true")
    p_r_cr.add_argument("--json", action="store_true")
    p_r_cr.set_defaults(func=_cmd_reels_crop)

    p_r_co = reels_sub.add_parser("collage", help="Render vertical 9:16 collage (2-up, 3-up, 2x2)")
    p_r_co.add_argument("--layout", choices=tuple(COLLAGE_INPUT_COUNTS), default="2-up")
    p_r_co.add_argument("--inputs", nargs="+", required=True)
    p_r_co.add_argument("--out", required=True)
    p_r_co.add_argument("--width", type=int, default=1080)
    p_r_co.add_argument("--height", type=int, default=1920)
    p_r_co.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p_r_co.add_argument("--audio-index", type=int, default=0)
    p_r_co.add_argument("--dry-run", action="store_true")
    p_r_co.add_argument("--json", action="store_true")
    p_r_co.set_defaults(func=_cmd_reels_collage)

    p_tb = sub.add_parser("tankb", help="M-VAVE TANK-B (Bass) discovery, IR, backing-track, bank-map & MIDI tools")
    tb_sub = p_tb.add_subparsers(dest="tankb_command", required=True)

    p_tb_doc = tb_sub.add_parser("doctor", help="Read-only USB/CoreAudio/CoreMIDI/app probe (serial redacted)")
    p_tb_doc.add_argument("--json", action="store_true")
    p_tb_doc.set_defaults(func=_cmd_tankb_doctor)

    p_tb_ml = tb_sub.add_parser("midi-list", help="Enumerate CoreMIDI devices/sources/destinations")
    p_tb_ml.add_argument("--json", action="store_true")
    p_tb_ml.set_defaults(func=_cmd_tankb_midi_list)

    p_tb_pc = tb_sub.add_parser("midi-pc", help="Dry-run or send 2-byte MIDI Program Change (1A..9D)")
    p_tb_pc.add_argument("--slot", required=True, help="Target Tank-B slot (1A..9D)")
    p_tb_pc.add_argument("--channel", type=int, default=1, help="MIDI channel (1..16)")
    p_tb_pc.add_argument("--uid", type=int, help="Explicit online CoreMIDI destination/device UID")
    pc_mode = p_tb_pc.add_mutually_exclusive_group()
    pc_mode.add_argument("--dry-run", action="store_true", default=True)
    pc_mode.add_argument("--execute", action="store_true")
    p_tb_pc.add_argument("--json", action="store_true")
    p_tb_pc.set_defaults(func=_cmd_tankb_midi_pc)

    p_tb_mon = tb_sub.add_parser("midi-monitor", help="Read-only MIDI/SysEx capture listener")
    p_tb_mon.add_argument("--uid", type=int, required=True, help="Online CoreMIDI source/device UID")
    p_tb_mon.add_argument("--seconds", type=int, default=15)
    p_tb_mon.add_argument("--json", action="store_true")
    p_tb_mon.set_defaults(func=_cmd_tankb_midi_monitor)

    p_tb_ir = tb_sub.add_parser("ir", help="Cabinet IR .wav validation and conversion")
    tb_ir_sub = p_tb_ir.add_subparsers(dest="tankb_ir_command", required=True)
    p_tb_irv = tb_ir_sub.add_parser("validate", help="Validate RIFF PCM24 44.1 kHz mono 1024-sample IR(s)")
    p_tb_irv.add_argument("path", help="IR .wav file or directory")
    p_tb_irv.add_argument("--ffprobe-fallback", action="store_true")
    p_tb_irv.add_argument("--json", action="store_true")
    p_tb_irv.set_defaults(func=_cmd_tankb_ir_validate)
    p_tb_irc = tb_ir_sub.add_parser("convert", help="Convert audio .wav to Tank-B IR format via ffmpeg")
    p_tb_irc.add_argument("src")
    p_tb_irc.add_argument("--out", required=True)
    p_tb_irc.add_argument("--trim-db", type=float, default=0.0)
    p_tb_irc.add_argument("--no-pad-trim", action="store_true")
    p_tb_irc.add_argument("--json", action="store_true")
    p_tb_irc.set_defaults(func=_cmd_tankb_ir_convert)

    p_tb_bc = tb_sub.add_parser("backing-check", help="Audit backing-track audio files via reels.py")
    p_tb_bc.add_argument("dir")
    p_tb_bc.add_argument("--sample-rate", type=int, default=TANKB_IR_SAMPLE_RATE)
    p_tb_bc.add_argument("--channels", type=int, default=2)
    p_tb_bc.add_argument("--max-tp", type=float, default=-1.0)
    p_tb_bc.add_argument("--json", action="store_true")
    p_tb_bc.set_defaults(func=_cmd_tankb_backing_check)

    p_tb_bm = tb_sub.add_parser("bank-map", help="Validate or render preset_bank_map.json")
    tb_bm_sub = p_tb_bm.add_subparsers(dest="tankb_bank_map_command", required=True)
    p_tb_bmv = tb_bm_sub.add_parser("validate", help="Validate 36-slot Tank-B bank map JSON")
    p_tb_bmv.add_argument("path")
    p_tb_bmv.add_argument("--json", action="store_true")
    p_tb_bmv.set_defaults(func=_cmd_tankb_bank_map_validate)
    p_tb_bmr = tb_bm_sub.add_parser("render", help="Render Tank-B Markdown cheat sheet")
    p_tb_bmr.add_argument("path")
    p_tb_bmr.add_argument("--out", required=True)
    p_tb_bmr.add_argument("--json", action="store_true")
    p_tb_bmr.set_defaults(func=_cmd_tankb_bank_map_render)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except BrokenPipeError:
        return 0
    except PlanValidationError as exc:
        print(json.dumps({"ok": False, "error": "plan_validation_error", "details": exc.errors}), file=sys.stderr)
        return 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1
