"""Pure-stdlib Standard MIDI File (SMF Type 1) encoder/decoder and pattern DSL."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import random
import re
import struct
from typing import Any

from .models import ProjectPlan, TrackSpec
from .project import _assert_not_protected_path

# Note name parsing: C4 = 60 (Middle C / MIDI convention)
_NOTE_OFFSETS: dict[str, int] = {
    "C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11,
}
_NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d+)$")

SCALES: dict[str, tuple[int, ...]] = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "natural_minor": (0, 2, 3, 5, 7, 8, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    "melodic_minor": (0, 2, 3, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "locrian": (0, 1, 3, 5, 6, 8, 10),
    "pentatonic_major": (0, 2, 4, 7, 9),
    "pentatonic_minor": (0, 3, 5, 7, 10),
    "blues": (0, 3, 5, 6, 7, 10),
}

CHORD_INTERVALS: dict[str, tuple[int, ...]] = {
    "maj": (0, 4, 7),
    "": (0, 4, 7),
    "min": (0, 3, 7),
    "m": (0, 3, 7),
    "dim": (0, 3, 6),
    "aug": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "5": (0, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
    "m7": (0, 3, 7, 10),
    "dim7": (0, 3, 6, 9),
    "m7b5": (0, 3, 6, 10),
    "add9": (0, 4, 7, 14),
    "9": (0, 4, 7, 10, 14),
    "maj9": (0, 4, 7, 11, 14),
    "m9": (0, 3, 7, 10, 14),
    "min9": (0, 3, 7, 10, 14),
}

# Circle of fifths sf byte for SMF FF 59 Key Signature meta event
_KEY_SIG_SF: dict[str, int] = {
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6,
    "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6,
    "C#": 7, "G#": -4, "D#": -3, "A#": -2,
}
_MINOR_KEY_SIG_SF: dict[str, int] = {
    "A": 0, "E": 1, "B": 2, "F#": 3, "C#": 4, "G#": 5, "D#": 6,
    "D": -1, "G": -2, "C": -3, "F": -4, "Bb": -5, "Eb": -6,
    "Ab": -7, "Db": 4, "Gb": 3, "A#": 7,
}

_DRUM_CHAR_VEL: dict[str, int] = {
    "X": 120,
    "x": 100,
    "o": 72,
    "g": 42,
}

_CHORD_RE = re.compile(r"^([A-Ga-g])([#b]?)([a-zA-Z0-9]*?)(?:/([A-Ga-g][#b]?))?$")


def encode_vlq(value: int) -> bytes:
    """Encode a non-negative integer as a MIDI Variable-Length Quantity."""
    if value < 0:
        raise ValueError(f"VLQ value must be non-negative, got {value}")
    if value == 0:
        return b"\x00"
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.reverse()
    return bytes(out)


def decode_vlq(data: bytes | bytearray, offset: int = 0) -> tuple[int, int]:
    """Decode a MIDI VLQ at offset; return (value, new_offset)."""
    value = 0
    while True:
        if offset >= len(data):
            raise ValueError("truncated VLQ in MIDI stream")
        b = data[offset]
        offset += 1
        value = (value << 7) | (b & 0x7F)
        if not (b & 0x80):
            return value, offset
        if value > 0x0FFFFFFF:
            raise ValueError("VLQ exceeds 28-bit MIDI limit")


def parse_note(note: int | str) -> int:
    """Convert MIDI note integer or pitch name (e.g. 'C4', 'A#3', 'Bb2') to 0..127."""
    if isinstance(note, int) and not isinstance(note, bool):
        if not (0 <= note <= 127):
            raise ValueError(f"MIDI note out of range 0..127: {note}")
        return note
    if isinstance(note, str):
        s = note.strip()
        if s.lstrip("-").isdigit():
            val = int(s)
            if not (0 <= val <= 127):
                raise ValueError(f"MIDI note out of range 0..127: {val}")
            return val
        m = _NOTE_RE.match(s)
        if not m:
            raise ValueError(f"invalid note name: {note!r}")
        letter, acc, oct_str = m.groups()
        semi = _NOTE_OFFSETS[letter.upper()]
        if acc == "#":
            semi += 1
        elif acc == "b":
            semi -= 1
        midi_num = (int(oct_str) + 1) * 12 + semi
        if not (0 <= midi_num <= 127):
            raise ValueError(f"note {note!r} resolves out of range: {midi_num}")
        return midi_num
    raise ValueError(f"unsupported note specification: {note!r}")


def get_scale_notes(root: str | int, mode: str = "major", octave: int = 4, octaves: int = 1) -> list[int]:
    """Return MIDI note numbers for the given root, scale mode, and octave span."""
    intervals = SCALES.get(mode.lower())
    if intervals is None:
        raise ValueError(f"unknown scale mode: {mode!r}")
    if isinstance(root, str) and not _NOTE_RE.match(root.strip()):
        root_midi = parse_note(f"{root.strip()}{octave}")
    else:
        root_midi = parse_note(root)
    notes: list[int] = []
    for o in range(octaves):
        for semi in intervals:
            n = root_midi + o * 12 + semi
            if 0 <= n <= 127:
                notes.append(n)
    return notes


def parse_chord(symbol: str, octave: int = 4, inversion: int = 0) -> list[int]:
    """Parse chord symbol like 'Am7', 'Cmaj7', 'F#dim', 'G/B' into MIDI note numbers."""
    m = _CHORD_RE.match(symbol.strip())
    if not m:
        raise ValueError(f"invalid chord symbol: {symbol!r}")
    letter, acc, qual, bass = m.groups()
    root_name = f"{letter.upper()}{acc}{octave}"
    root_midi = parse_note(root_name)
    intervals = CHORD_INTERVALS.get(qual)
    if intervals is None:
        intervals = CHORD_INTERVALS.get(qual.lower())
    if intervals is None:
        raise ValueError(f"unknown chord quality {qual!r} in {symbol!r}")
    notes = [root_midi + i for i in intervals]
    for _ in range(inversion):
        notes[0] += 12
        notes.sort()
    if bass:
        bass_midi = parse_note(f"{bass[0].upper()}{bass[1:]}{octave - 1}")
        notes = [bass_midi] + notes
    return [n for n in notes if 0 <= n <= 127]


@dataclass(frozen=True)
class MidiEvent:
    """Absolute-tick MIDI event (raw channel message, meta event, or sysex)."""

    tick: int
    raw: bytes
    kind: str = "channel"  # channel | meta | sysex
    meta_type: int | None = None
    meta_data: bytes = b""

    def sort_key(self) -> tuple[int, int]:
        # Deterministic ordering at equal ticks:
        # tempo/time_sig/track_name/marker (0) < CC/program (1) < note_off (2) < note_on (3) < end (4)
        if self.kind == "meta":
            if self.meta_type == 0x2F:
                prio = 4
            else:
                prio = 0
        elif self.raw:
            hi = self.raw[0] & 0xF0
            if hi == 0x80 or (hi == 0x90 and len(self.raw) >= 3 and self.raw[2] == 0):
                prio = 2
            elif hi == 0x90:
                prio = 3
            else:
                prio = 1
        else:
            prio = 1
        return (self.tick, prio)


@dataclass
class MidiTrack:
    """Ordered collection of absolute-tick MidiEvents."""

    events: list[MidiEvent] = field(default_factory=list)

    def add_meta(self, tick: int, meta_type: int, payload: bytes) -> None:
        raw = bytes([0xFF, meta_type]) + encode_vlq(len(payload)) + payload
        self.events.append(
            MidiEvent(tick=max(0, tick), raw=raw, kind="meta", meta_type=meta_type, meta_data=payload)
        )

    def add_track_name(self, tick: int, name: str) -> None:
        self.add_meta(tick, 0x03, name.encode("utf-8"))

    def add_marker(self, tick: int, text: str) -> None:
        self.add_meta(tick, 0x06, text.encode("utf-8"))

    def add_tempo(self, tick: int, bpm: float) -> None:
        us_per_quarter = max(1, min(0xFFFFFF, int(round(60_000_000.0 / bpm))))
        self.add_meta(tick, 0x51, us_per_quarter.to_bytes(3, "big"))

    def add_time_signature(self, tick: int, numerator: int, denominator: int) -> None:
        denom_pow = denominator.bit_length() - 1
        payload = bytes([numerator & 0xFF, denom_pow & 0xFF, 24, 8])
        self.add_meta(tick, 0x58, payload)

    def add_key_signature(self, tick: int, key: str, mode: str) -> None:
        is_minor = "minor" in mode.lower() or mode.lower() in ("dorian", "phrygian", "locrian")
        table = _MINOR_KEY_SIG_SF if is_minor else _KEY_SIG_SF
        sf = table.get(key, 0)
        mi = 1 if is_minor else 0
        self.add_meta(tick, 0x59, struct.pack("bB", sf, mi))

    def add_note_on(self, tick: int, channel: int, note: int, velocity: int) -> None:
        ch = max(0, min(15, channel - 1))
        n = max(0, min(127, note))
        v = max(0, min(127, velocity))
        self.events.append(MidiEvent(tick=max(0, tick), raw=bytes([0x90 | ch, n, v])))

    def add_note_off(self, tick: int, channel: int, note: int, velocity: int = 0) -> None:
        ch = max(0, min(15, channel - 1))
        n = max(0, min(127, note))
        v = max(0, min(127, velocity))
        self.events.append(MidiEvent(tick=max(0, tick), raw=bytes([0x80 | ch, n, v])))

    def add_note(self, tick: int, duration_ticks: int, channel: int, note: int, velocity: int = 100) -> None:
        dur = max(1, duration_ticks)
        self.add_note_on(tick, channel, note, max(1, min(127, velocity)))
        self.add_note_off(tick + dur, channel, note, 0)

    def add_cc(self, tick: int, channel: int, controller: int, value: int) -> None:
        ch = max(0, min(15, channel - 1))
        cc = max(0, min(127, controller))
        val = max(0, min(127, value))
        self.events.append(MidiEvent(tick=max(0, tick), raw=bytes([0xB0 | ch, cc, val])))

    def add_program_change(self, tick: int, channel: int, program: int) -> None:
        ch = max(0, min(15, channel - 1))
        prog = max(0, min(127, program))
        self.events.append(MidiEvent(tick=max(0, tick), raw=bytes([0xC0 | ch, prog])))


@dataclass
class MidiFile:
    """In-memory representation of a Standard MIDI File (Type 1 by default)."""

    ppq: int = 480
    format: int = 1
    tracks: list[MidiTrack] = field(default_factory=list)


def encode_smf(midi: MidiFile) -> bytes:
    """Encode a MidiFile to binary SMF bytes."""
    if midi.format not in (0, 1, 2):
        raise ValueError(f"unsupported SMF format: {midi.format}")
    chunks: list[bytes] = [
        b"MThd" + struct.pack(">IHhh", 6, midi.format, len(midi.tracks), midi.ppq)
    ]
    for track in midi.tracks:
        non_eot = [ev for ev in track.events if not (ev.kind == "meta" and ev.meta_type == 0x2F)]
        non_eot.sort(key=lambda e: e.sort_key())
        buf = bytearray()
        prev_tick = 0
        for ev in non_eot:
            delta = ev.tick - prev_tick
            if delta < 0:
                delta = 0
            buf.extend(encode_vlq(delta))
            buf.extend(ev.raw)
            prev_tick = ev.tick
        buf.extend(b"\x00\xFF\x2F\x00")
        chunks.append(b"MTrk" + struct.pack(">I", len(buf)) + bytes(buf))
    return b"".join(chunks)


def decode_smf(data: bytes) -> MidiFile:
    """Decode binary Standard MIDI File bytes into a MidiFile (supports running status)."""
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("invalid SMF header magic")
    hdr_len, fmt, ntracks, division = struct.unpack(">IHhh", data[4:14])
    if hdr_len < 6:
        raise ValueError(f"invalid MThd length: {hdr_len}")
    if division <= 0:
        raise ValueError("SMPTE time division not supported")
    pos = 8 + hdr_len
    tracks: list[MidiTrack] = []
    for _ in range(ntracks):
        if pos + 8 > len(data) or data[pos : pos + 4] != b"MTrk":
            raise ValueError(f"expected MTrk chunk at offset {pos}")
        trk_len = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        pos += 8
        end = pos + trk_len
        if end > len(data):
            raise ValueError("truncated MTrk chunk")
        track = MidiTrack()
        tick = 0
        running_status = 0
        while pos < end:
            delta, pos = decode_vlq(data, pos)
            tick += delta
            if pos >= end:
                raise ValueError("truncated event after delta-time")
            status = data[pos]
            if status == 0xFF:
                pos += 1
                if pos >= end:
                    raise ValueError("truncated meta event type")
                meta_type = data[pos]
                pos += 1
                mlen, pos = decode_vlq(data, pos)
                if pos + mlen > end:
                    raise ValueError("truncated meta event")
                payload = data[pos : pos + mlen]
                pos += mlen
                raw = bytes([0xFF, meta_type]) + encode_vlq(mlen) + payload
                track.events.append(
                    MidiEvent(tick=tick, raw=raw, kind="meta", meta_type=meta_type, meta_data=payload)
                )
            elif status in (0xF0, 0xF7):
                pos += 1
                slen, pos = decode_vlq(data, pos)
                if pos + slen > end:
                    raise ValueError("truncated sysex event")
                payload = data[pos : pos + slen]
                pos += slen
                raw = bytes([status]) + encode_vlq(slen) + payload
                track.events.append(MidiEvent(tick=tick, raw=raw, kind="sysex"))
                running_status = 0
            else:
                if status & 0x80:
                    pos += 1
                    running_status = status
                else:
                    if not running_status:
                        raise ValueError(f"unexpected data byte {status:#x} with no running status")
                    status = running_status
                hi = status & 0xF0
                data_len = 1 if hi in (0xC0, 0xD0) else 2
                msg_data = data[pos : pos + data_len]
                if len(msg_data) != data_len:
                    raise ValueError("truncated channel message")
                pos += data_len
                track.events.append(MidiEvent(tick=tick, raw=bytes([status]) + msg_data))
        tracks.append(track)
        pos = end
    return MidiFile(ppq=division, format=fmt, tracks=tracks)


def write_smf(path: str | Path, midi: MidiFile) -> int:
    """Write encoded SMF to disk and return byte count."""
    p = Path(path)
    _assert_not_protected_path(p)
    raw = encode_smf(midi)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    return len(raw)


def read_smf(path: str | Path) -> MidiFile:
    """Read and decode an SMF file from disk."""
    return decode_smf(Path(path).read_bytes())


def inspect_smf(path: str | Path) -> dict[str, Any]:
    """Return structured diagnostic summary of a Standard MIDI File."""
    p = Path(path)
    raw = p.read_bytes()
    mf = decode_smf(raw)
    tempos: list[dict[str, Any]] = []
    time_sigs: list[dict[str, Any]] = []
    key_sigs: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    tracks_info: list[dict[str, Any]] = []

    for idx, tr in enumerate(mf.tracks):
        name: str | None = None
        note_on_count = 0
        cc_count = 0
        prog_count = 0
        channels: set[int] = set()
        max_tick = 0
        for ev in tr.events:
            if ev.tick > max_tick:
                max_tick = ev.tick
            if ev.kind == "meta":
                if ev.meta_type == 0x03:
                    name = ev.meta_data.decode("utf-8", errors="replace")
                elif ev.meta_type == 0x06:
                    markers.append(
                        {"tick": ev.tick, "name": ev.meta_data.decode("utf-8", errors="replace")}
                    )
                elif ev.meta_type == 0x51 and len(ev.meta_data) == 3:
                    us = int.from_bytes(ev.meta_data, "big")
                    tempos.append({"tick": ev.tick, "bpm": round(60_000_000.0 / us, 3)})
                elif ev.meta_type == 0x58 and len(ev.meta_data) >= 2:
                    num = ev.meta_data[0]
                    den = 1 << ev.meta_data[1]
                    time_sigs.append({"tick": ev.tick, "numerator": num, "denominator": den})
                elif ev.meta_type == 0x59 and len(ev.meta_data) == 2:
                    sf, mi = struct.unpack("bB", ev.meta_data)
                    key_sigs.append({"tick": ev.tick, "sf": sf, "minor": bool(mi)})
            elif ev.kind == "channel" and ev.raw:
                hi = ev.raw[0] & 0xF0
                channels.add((ev.raw[0] & 0x0F) + 1)
                if hi == 0x90 and len(ev.raw) >= 3 and ev.raw[2] > 0:
                    note_on_count += 1
                elif hi == 0xB0:
                    cc_count += 1
                elif hi == 0xC0:
                    prog_count += 1
        tracks_info.append(
            {
                "index": idx,
                "name": name,
                "event_count": len(tr.events),
                "note_count": note_on_count,
                "cc_count": cc_count,
                "program_changes": prog_count,
                "channels": sorted(channels),
                "max_tick": max_tick,
            }
        )

    return {
        "path": str(p),
        "bytes": len(raw),
        "format": mf.format,
        "ppq": mf.ppq,
        "track_count": len(mf.tracks),
        "tempos": tempos,
        "time_signatures": time_sigs,
        "key_signatures": key_sigs,
        "markers": markers,
        "tracks": tracks_info,
    }


def _bar_beat_to_tick(
    bar: int,
    beat: float,
    ppq: int,
    time_sig: tuple[int, int],
) -> int:
    num, den = time_sig
    quarter_per_beat = 4.0 / den
    beats_from_start = (bar - 1) * num + (beat - 1.0)
    return int(round(beats_from_start * quarter_per_beat * ppq))


def _humanize_params(
    tick: int,
    velocity: int,
    rng: random.Random | None,
    timing_ticks: int,
    vel_jitter: int,
) -> tuple[int, int]:
    if rng is None:
        return tick, max(1, min(127, velocity))
    dt = rng.randint(-timing_ticks, timing_ticks) if timing_ticks > 0 else 0
    dv = rng.randint(-vel_jitter, vel_jitter) if vel_jitter > 0 else 0
    return max(0, tick + dt), max(1, min(127, velocity + dv))


def _compile_track_pattern(
    track_spec: TrackSpec,
    ppq: int,
    time_sig: tuple[int, int],
    key: str,
    mode: str,
) -> MidiTrack:
    tr = MidiTrack()
    tr.add_track_name(0, track_spec.name)
    ch = track_spec.midi_channel
    if track_spec.program is not None:
        tr.add_program_change(0, ch, track_spec.program)

    pat = track_spec.pattern or {}
    bars = int(pat.get("bars", 4))
    num, den = time_sig
    ticks_per_bar = int(round(num * (4.0 / den) * ppq))

    hum = pat.get("humanize") or {}
    rng: random.Random | None = None
    timing_jitter = 0
    vel_jitter = 0
    if isinstance(hum, dict) and (hum.get("timing_ticks", 0) or hum.get("velocity", 0)):
        rng = random.Random(int(hum.get("seed", 0)))
        timing_jitter = int(hum.get("timing_ticks", 0))
        vel_jitter = int(hum.get("velocity", 0))

    default_vel = int(pat.get("velocity", 100))

    # 1. drum_grid
    dg = pat.get("drum_grid")
    if isinstance(dg, dict):
        steps_per_bar = int(dg.get("steps_per_bar", 16))
        step_ticks = max(1, ticks_per_bar // steps_per_bar)
        swing = float(dg.get("swing", 0.0))  # 0.0..0.5 shifts odd steps
        gate = float(dg.get("gate", 0.5))
        note_dur = max(1, int(round(step_ticks * gate)))
        hits = dg.get("hits", {})
        total_steps = bars * steps_per_bar
        for note_key, pattern_str in hits.items():
            note_num = parse_note(note_key)
            if not isinstance(pattern_str, str) or not pattern_str:
                continue
            plen = len(pattern_str)
            for s in range(total_steps):
                c = pattern_str[s % plen]
                vel = _DRUM_CHAR_VEL.get(c)
                if vel is None:
                    continue
                t = s * step_ticks
                if swing and (s % 2 == 1):
                    t += int(round(step_ticks * swing))
                t, vel = _humanize_params(t, vel, rng, timing_jitter, vel_jitter)
                tr.add_note(t, note_dur, ch, note_num, vel)

    # 2. explicit notes list
    notes_list = pat.get("notes")
    if isinstance(notes_list, list):
        for item in notes_list:
            if not isinstance(item, dict):
                continue
            raw_note = item.get("note", item.get("pitch"))
            if raw_note is None:
                continue
            note_num = parse_note(raw_note)
            if "start_beats" in item:
                t = int(round(float(item["start_beats"]) * ppq))
            elif "start_beat" in item:
                t = int(round(float(item["start_beat"]) * ppq))
            else:
                t = _bar_beat_to_tick(
                    int(item.get("bar", 1)), float(item.get("beat", 1.0)), ppq, time_sig
                )
            dur_beats = float(
                item.get("duration", item.get("duration_beats", item.get("length", 0.5)))
            )
            dur_ticks = max(1, int(round(dur_beats * ppq)))
            vel = int(item.get("velocity", default_vel))
            t, vel = _humanize_params(t, vel, rng, timing_jitter, vel_jitter)
            tr.add_note(t, dur_ticks, int(item.get("channel", ch)), note_num, vel)

    # 3. chords list
    chords_list = pat.get("chords")
    if isinstance(chords_list, list):
        for item in chords_list:
            if not isinstance(item, dict):
                continue
            if "notes" in item and isinstance(item["notes"], list):
                chord_notes = [parse_note(n) for n in item["notes"]]
            elif "chord" in item:
                chord_notes = parse_chord(
                    str(item["chord"]),
                    octave=int(item.get("octave", 3)),
                    inversion=int(item.get("inversion", 0)),
                )
            else:
                continue
            if "start_beats" in item:
                t = int(round(float(item["start_beats"]) * ppq))
            elif "start_beat" in item:
                t = int(round(float(item["start_beat"]) * ppq))
            else:
                t = _bar_beat_to_tick(
                    int(item.get("bar", 1)), float(item.get("beat", 1.0)), ppq, time_sig
                )
            dur_beats = float(
                item.get(
                    "duration",
                    item.get("duration_beats", item.get("length", num * (4.0 / den))),
                )
            )
            dur_ticks = max(1, int(round(dur_beats * ppq)))
            vel = int(item.get("velocity", default_vel))
            for n in chord_notes:
                nt, nv = _humanize_params(t, vel, rng, timing_jitter, vel_jitter)
                tr.add_note(nt, dur_ticks, ch, n, nv)

    # 4. arpeggio
    arp = pat.get("arpeggio")
    if isinstance(arp, dict):
        if "notes" in arp and isinstance(arp["notes"], list):
            base_notes = [parse_note(n) for n in arp["notes"]]
        elif "chord" in arp:
            base_notes = parse_chord(str(arp["chord"]), octave=int(arp.get("octave", 3)))
        else:
            scale_notes = get_scale_notes(
                arp.get("root", key), arp.get("mode", mode), octave=int(arp.get("octave", 3))
            )
            degrees = arp.get("scale_degrees", [0, 2, 4])
            base_notes = [scale_notes[d % len(scale_notes)] for d in degrees]

        arp_octaves = max(1, int(arp.get("octaves", 1)))
        pool = sorted(n + 12 * o for o in range(arp_octaves) for n in base_notes if 0 <= n + 12 * o <= 127)
        if pool:
            direction = str(arp.get("pattern", "up")).lower()
            if direction == "down":
                seq = list(reversed(pool))
            elif direction == "up_down":
                seq = pool + list(reversed(pool[1:-1])) if len(pool) > 2 else pool
            elif direction == "down_up":
                rev = list(reversed(pool))
                seq = rev + list(reversed(rev[1:-1])) if len(rev) > 2 else rev
            elif direction == "random":
                arp_rng = random.Random(int(arp.get("seed", 0)))
                seq = list(pool)
                arp_rng.shuffle(seq)
            else:
                seq = pool
            arp_bars = int(arp.get("bars", bars))
            rate = int(arp.get("rate_steps_per_bar", 16))
            step_ticks = max(1, ticks_per_bar // rate)
            gate = float(arp.get("gate", 0.8))
            dur_ticks = max(1, int(round(step_ticks * gate)))
            arp_vel = int(arp.get("velocity", default_vel))
            total_steps = arp_bars * rate
            for s in range(total_steps):
                n = seq[s % len(seq)]
                t = s * step_ticks
                t, nv = _humanize_params(t, arp_vel, rng, timing_jitter, vel_jitter)
                tr.add_note(t, dur_ticks, ch, n, nv)

    # 5. CC events and ramps
    cc_list = pat.get("cc")
    if isinstance(cc_list, list):
        for item in cc_list:
            if not isinstance(item, dict):
                continue
            ctrl = int(item.get("controller", item.get("cc", 1)))
            if "start_value" in item and "end_value" in item:
                start_bar = int(item.get("start_bar", 1))
                end_bar = int(item.get("end_bar", bars + 1))
                steps = max(2, int(item.get("steps", 16)))
                t0 = _bar_beat_to_tick(start_bar, 1.0, ppq, time_sig)
                t1 = _bar_beat_to_tick(end_bar, 1.0, ppq, time_sig)
                v0 = int(item["start_value"])
                v1 = int(item["end_value"])
                for i in range(steps):
                    frac = i / (steps - 1)
                    t = int(round(t0 + (t1 - t0) * frac))
                    v = int(round(v0 + (v1 - v0) * frac))
                    tr.add_cc(t, ch, ctrl, v)
            else:
                val = int(item.get("value", 0))
                if "start_beats" in item:
                    t = int(round(float(item["start_beats"]) * ppq))
                elif "start_beat" in item:
                    t = int(round(float(item["start_beat"]) * ppq))
                else:
                    t = _bar_beat_to_tick(
                        int(item.get("bar", 1)), float(item.get("beat", 1.0)), ppq, time_sig
                    )
                tr.add_cc(t, ch, ctrl, val)

    return tr


def compile_plan_to_smf(plan: ProjectPlan) -> MidiFile:
    """Compile a ProjectPlan into a multi-track SMF Type 1 MidiFile."""
    ppq = plan.ppq
    conductor = MidiTrack()
    conductor.add_track_name(0, plan.project_name)
    conductor.add_tempo(0, plan.bpm)
    conductor.add_time_signature(0, plan.time_signature[0], plan.time_signature[1])
    conductor.add_key_signature(0, plan.key, plan.mode)
    for marker in sorted(plan.markers, key=lambda m: (m.bar, m.beat)):
        tick = _bar_beat_to_tick(marker.bar, marker.beat, ppq, plan.time_signature)
        conductor.add_marker(tick, marker.name)

    tracks: list[MidiTrack] = [conductor]
    for track_spec in plan.tracks:
        if track_spec.kind == "audio":
            continue
        tracks.append(
            _compile_track_pattern(track_spec, ppq, plan.time_signature, plan.key, plan.mode)
        )
    return MidiFile(ppq=ppq, format=1, tracks=tracks)
