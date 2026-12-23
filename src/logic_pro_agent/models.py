"""Dataclasses and schema validation for ProjectPlan (schema_version: 1)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
VALID_MODES = frozenset(
    {
        "major",
        "minor",
        "natural_minor",
        "harmonic_minor",
        "melodic_minor",
        "dorian",
        "phrygian",
        "lydian",
        "mixolydian",
        "locrian",
        "pentatonic_major",
        "pentatonic_minor",
        "blues",
    }
)
VALID_TRACK_KINDS = frozenset(
    {"software_instrument", "audio", "external_midi", "aux", "summing_stack", "folder_stack"}
)
VALID_STACK_KINDS = frozenset({"summing", "folder"})
VALID_AU_TYPES = frozenset({"aumu", "aufx", "aumf", "aumi"})
VALID_KEYS = frozenset(
    {
        "C", "C#", "Db", "D", "D#", "Eb", "E", "F",
        "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B",
    }
)


class PlanValidationError(ValueError):
    """Raised when a ProjectPlan JSON payload violates schema_version 1."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass(frozen=True)
class MarkerSpec:
    """Global arrangement marker positioned on a 1-based bar (and optional beat)."""

    bar: int
    name: str
    beat: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"bar": self.bar, "name": self.name}
        if self.beat != 1.0:
            out["beat"] = self.beat
        return out


@dataclass(frozen=True)
class StackSpec:
    """Summing or Folder Track Stack specification grouping tracks by id."""

    name: str
    kind: str
    track_ids: list[str]
    color: str | int | None = None
    category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "color": self.color,
            "category": self.category,
            "track_ids": list(self.track_ids),
        }


@dataclass(frozen=True)
class PluginSpec:
    """Audio Unit plug-in reference attached to a track."""

    query: str
    type: str = "aumu"
    preset_name: str | None = None
    aupreset_path: str | None = None
    preset_number: int | None = None
    inserts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "query": self.query,
            "type": self.type,
            "preset_name": self.preset_name,
            "aupreset_path": self.aupreset_path,
        }
        if self.preset_number is not None:
            out["preset_number"] = self.preset_number
        if self.inserts:
            out["inserts"] = list(self.inserts)
        return out


@dataclass(frozen=True)
class TrackSpec:
    """Track specification for MIDI staging, plug-in assignment, and organization."""

    id: str
    name: str
    category: str = "SYNTH"
    kind: str = "software_instrument"
    midi_channel: int = 1
    color: str | int | None = None
    icon: str | int | None = None
    plugin: PluginSpec | None = None
    pattern: dict[str, Any] = field(default_factory=dict)
    volume_db: float = 0.0
    pan: float = 0.0
    muted: bool = False
    solo: bool = False
    program: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "kind": self.kind,
            "midi_channel": self.midi_channel,
            "color": self.color,
            "icon": self.icon,
            "plugin": self.plugin.to_dict() if self.plugin else None,
            "pattern": dict(self.pattern),
        }
        if self.volume_db != 0.0:
            out["volume_db"] = self.volume_db
        if self.pan != 0.0:
            out["pan"] = self.pan
        if self.muted:
            out["muted"] = self.muted
        if self.solo:
            out["solo"] = self.solo
        if self.program is not None:
            out["program"] = self.program
        return out


@dataclass(frozen=True)
class ProjectPlan:
    """Top-level declarative Logic Pro project plan (schema_version: 1)."""

    project_name: str
    bpm: float = 120.0
    time_signature: tuple[int, int] = (4, 4)
    key: str = "C"
    mode: str = "major"
    sample_rate: int = 48000
    template: str = "minimal.logicx"
    markers: list[MarkerSpec] = field(default_factory=list)
    stacks: list[StackSpec] = field(default_factory=list)
    tracks: list[TrackSpec] = field(default_factory=list)
    schema_version: int = SCHEMA_VERSION
    ppq: int = 480

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project_name": self.project_name,
            "bpm": self.bpm,
            "time_signature": [self.time_signature[0], self.time_signature[1]],
            "key": self.key,
            "mode": self.mode,
            "sample_rate": self.sample_rate,
            "template": self.template,
            "markers": [m.to_dict() for m in self.markers],
            "stacks": [s.to_dict() for s in self.stacks],
            "tracks": [t.to_dict() for t in self.tracks],
        }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _has_unsafe_path_component(value: str) -> bool:
    return (
        "/" in value
        or "\\" in value
        or ".." in value
        or value.strip() == "."
        or any(ch in value for ch in ("\x00", "\r", "\n"))
    )


def validate_project_plan(raw: Any) -> ProjectPlan:
    """Validate raw JSON mapping and construct a typed ProjectPlan."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        raise PlanValidationError(["plan must be a JSON object"])

    sv = raw.get("schema_version")
    if not _is_int(sv) or sv != SCHEMA_VERSION:
        errors.append(f"schema_version must be integer {SCHEMA_VERSION}, got {sv!r}")

    project_name = raw.get("project_name")
    if not isinstance(project_name, str) or not project_name.strip():
        errors.append("project_name must be a non-empty string")
        project_name = ""
    elif _has_unsafe_path_component(project_name):
        errors.append(
            "project_name must not contain path separators, relative path segments, or control characters"
        )

    bpm = raw.get("bpm", 120.0)
    if not _is_number(bpm) or not (20.0 <= float(bpm) <= 990.0):
        errors.append(f"bpm must be a number in [20, 990], got {bpm!r}")
        bpm = 120.0

    ts_raw = raw.get("time_signature", [4, 4])
    ts: tuple[int, int] = (4, 4)
    if (
        not isinstance(ts_raw, (list, tuple))
        or len(ts_raw) != 2
        or not _is_int(ts_raw[0])
        or not _is_int(ts_raw[1])
        or ts_raw[0] < 1
        or ts_raw[0] > 64
        or ts_raw[1] not in (1, 2, 4, 8, 16, 32)
    ):
        errors.append(
            f"time_signature must be [numerator(1..64), denominator(pow2 1..32)], got {ts_raw!r}"
        )
    else:
        ts = (int(ts_raw[0]), int(ts_raw[1]))

    key = raw.get("key", "C")
    if not isinstance(key, str) or key not in VALID_KEYS:
        errors.append(f"key must be one of {sorted(VALID_KEYS)}, got {key!r}")
        key = "C"

    mode = raw.get("mode", "major")
    if not isinstance(mode, str) or mode.lower() not in VALID_MODES:
        errors.append(f"mode must be one of {sorted(VALID_MODES)}, got {mode!r}")
        mode = "major"
    else:
        mode = mode.lower()

    sample_rate = raw.get("sample_rate", 48000)
    if not _is_int(sample_rate) or sample_rate not in (44100, 48000, 88200, 96000, 176400, 192000):
        errors.append(f"sample_rate must be a standard audio rate, got {sample_rate!r}")
        sample_rate = 48000

    ppq = raw.get("ppq", 480)
    if not _is_int(ppq) or not (24 <= ppq <= 3840):
        errors.append(f"ppq must be an integer in [24, 3840], got {ppq!r}")
        ppq = 480

    template = raw.get("template", "minimal.logicx")
    if not isinstance(template, str) or not template.strip():
        errors.append("template must be a non-empty string")
        template = "minimal.logicx"

    markers: list[MarkerSpec] = []
    markers_raw = raw.get("markers", [])
    if not isinstance(markers_raw, list):
        errors.append("markers must be a list")
    else:
        for i, m in enumerate(markers_raw):
            if not isinstance(m, dict):
                errors.append(f"markers[{i}] must be an object")
                continue
            bar = m.get("bar")
            mname = m.get("name")
            beat = m.get("beat", 1.0)
            if not _is_int(bar) or bar < 1:
                errors.append(f"markers[{i}].bar must be an integer >= 1")
                continue
            if not isinstance(mname, str) or not mname.strip():
                errors.append(f"markers[{i}].name must be a non-empty string")
                continue
            if not _is_number(beat) or float(beat) < 1.0:
                errors.append(f"markers[{i}].beat must be a number >= 1.0")
                continue
            markers.append(MarkerSpec(bar=bar, name=mname.strip(), beat=float(beat)))

    tracks: list[TrackSpec] = []
    seen_ids: set[str] = set()
    tracks_raw = raw.get("tracks", [])
    if not isinstance(tracks_raw, list):
        errors.append("tracks must be a list")
    else:
        for i, t in enumerate(tracks_raw):
            if not isinstance(t, dict):
                errors.append(f"tracks[{i}] must be an object")
                continue
            tid = t.get("id")
            if not isinstance(tid, str) or not tid.strip():
                errors.append(f"tracks[{i}].id must be a non-empty string")
                continue
            tid = tid.strip()
            if _has_unsafe_path_component(tid):
                errors.append(
                    f"tracks[{i}].id must not contain path separators, relative path segments, or control characters"
                )
                continue
            if tid in seen_ids:
                errors.append(f"duplicate track id: {tid!r}")
                continue
            seen_ids.add(tid)

            tname = t.get("name")
            if not isinstance(tname, str) or not tname.strip():
                errors.append(f"tracks[{i}].name must be a non-empty string")
                continue

            category = t.get("category", "SYNTH")
            if not isinstance(category, str) or not category.strip():
                errors.append(f"tracks[{i}].category must be a non-empty string")
                category = "SYNTH"

            kind = t.get("kind", "software_instrument")
            if kind not in VALID_TRACK_KINDS:
                errors.append(f"tracks[{i}].kind must be one of {sorted(VALID_TRACK_KINDS)}, got {kind!r}")
                kind = "software_instrument"

            midi_ch = t.get("midi_channel", 1)
            if not _is_int(midi_ch) or not (1 <= midi_ch <= 16):
                errors.append(f"tracks[{i}].midi_channel must be an integer in [1, 16], got {midi_ch!r}")
                midi_ch = 1

            color = t.get("color")
            if color is not None and (isinstance(color, bool) or not isinstance(color, (str, int))):
                errors.append(f"tracks[{i}].color must be a string, int, or null")
                color = None

            icon = t.get("icon")
            if icon is not None and (isinstance(icon, bool) or not isinstance(icon, (str, int))):
                errors.append(f"tracks[{i}].icon must be a string, int, or null")
                icon = None

            plugin_spec: PluginSpec | None = None
            plugin_raw = t.get("plugin")
            if plugin_raw is not None:
                if not isinstance(plugin_raw, dict):
                    errors.append(f"tracks[{i}].plugin must be an object or null")
                else:
                    pquery = plugin_raw.get("query", "")
                    ptype = plugin_raw.get("type", "aumu")
                    inserts = plugin_raw.get("inserts", [])
                    if not isinstance(inserts, list):
                        errors.append(f"tracks[{i}].plugin.inserts must be a list")
                        inserts = []
                    if not isinstance(pquery, str) or (not pquery.strip() and not inserts):
                        errors.append(f"tracks[{i}].plugin.query must be a non-empty string")
                        pquery = ""
                    if not isinstance(ptype, str) or ptype not in VALID_AU_TYPES:
                        errors.append(
                            f"tracks[{i}].plugin.type must be one of {sorted(VALID_AU_TYPES)}, got {ptype!r}"
                        )
                        ptype = "aumu"
                    pnum = plugin_raw.get("preset_number")
                    if pnum is not None and (not _is_int(pnum) or pnum < 0):
                        errors.append(f"tracks[{i}].plugin.preset_number must be int >= 0 or null")
                        pnum = None
                    plugin_spec = PluginSpec(
                        query=pquery.strip(),
                        type=ptype,
                        preset_name=plugin_raw.get("preset_name"),
                        aupreset_path=plugin_raw.get("aupreset_path"),
                        preset_number=pnum,
                        inserts=inserts,
                    )

            pattern = t.get("pattern", {})
            if pattern is None:
                pattern = {}
            elif not isinstance(pattern, dict):
                errors.append(f"tracks[{i}].pattern must be an object")
                pattern = {}

            vol = t.get("volume_db", 0.0)
            if not _is_number(vol):
                errors.append(f"tracks[{i}].volume_db must be a number")
                vol = 0.0
            pan = t.get("pan", 0.0)
            if not _is_number(pan) or not (-1.0 <= float(pan) <= 1.0):
                errors.append(f"tracks[{i}].pan must be a number in [-1.0, 1.0]")
                pan = 0.0
            program = t.get("program")
            if program is not None and (not _is_int(program) or not (0 <= program <= 127)):
                errors.append(f"tracks[{i}].program must be an integer in [0, 127]")
                program = None

            tracks.append(
                TrackSpec(
                    id=tid,
                    name=tname.strip(),
                    category=category.strip().upper(),
                    kind=kind,
                    midi_channel=midi_ch,
                    color=color,
                    icon=icon,
                    plugin=plugin_spec,
                    pattern=pattern,
                    volume_db=float(vol),
                    pan=float(pan),
                    muted=bool(t.get("muted", False)),
                    solo=bool(t.get("solo", False)),
                    program=program,
                )
            )

    stacks: list[StackSpec] = []
    stacks_raw = raw.get("stacks", [])
    if not isinstance(stacks_raw, list):
        errors.append("stacks must be a list")
    else:
        for i, s in enumerate(stacks_raw):
            if not isinstance(s, dict):
                errors.append(f"stacks[{i}] must be an object")
                continue
            sname = s.get("name")
            if not isinstance(sname, str) or not sname.strip():
                errors.append(f"stacks[{i}].name must be a non-empty string")
                continue
            skind = s.get("kind", "summing")
            if skind not in VALID_STACK_KINDS:
                errors.append(
                    f"stacks[{i}].kind must be one of {sorted(VALID_STACK_KINDS)}, got {skind!r}"
                )
                skind = "summing"
            tids = s.get("track_ids")
            if not isinstance(tids, list) or not tids or not all(isinstance(x, str) for x in tids):
                errors.append(f"stacks[{i}].track_ids must be a non-empty list of strings")
                continue
            for tid in tids:
                if tid not in seen_ids:
                    errors.append(f"stacks[{i}] references unknown track_id: {tid!r}")
            stacks.append(
                StackSpec(
                    name=sname.strip(),
                    kind=skind,
                    track_ids=list(tids),
                    color=s.get("color"),
                    category=s.get("category"),
                )
            )

    if errors:
        raise PlanValidationError(errors)

    return ProjectPlan(
        schema_version=SCHEMA_VERSION,
        project_name=project_name.strip(),
        bpm=float(bpm),
        time_signature=ts,
        key=key,
        mode=mode,
        sample_rate=sample_rate,
        template=template.strip(),
        markers=markers,
        stacks=stacks,
        tracks=tracks,
        ppq=ppq,
    )


def load_project_plan(path: str | Path) -> ProjectPlan:
    """Read and validate a ProjectPlan JSON file."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlanValidationError([f"invalid JSON in {p}: {exc}"]) from exc
    return validate_project_plan(raw)
