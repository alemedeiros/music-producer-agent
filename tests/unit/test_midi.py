"""Unit tests for pure-stdlib SMF Type 1 encoder/decoder and pattern DSL."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.midi import (
    MidiFile,
    MidiTrack,
    compile_plan_to_smf,
    decode_smf,
    decode_vlq,
    encode_smf,
    encode_vlq,
    get_scale_notes,
    inspect_smf,
    parse_chord,
    parse_note,
    read_smf,
    write_smf,
)
from logic_pro_agent.models import validate_project_plan


class TestMidi(unittest.TestCase):
    def test_vlq_round_trip(self) -> None:
        for val in (0, 1, 127, 128, 16383, 16384, 2097151, 0x0FFFFFFF):
            enc = encode_vlq(val)
            dec, pos = decode_vlq(enc, 0)
            self.assertEqual(dec, val)
            self.assertEqual(pos, len(enc))

    def test_note_and_chord_and_scale_parsing(self) -> None:
        self.assertEqual(parse_note("C4"), 60)
        self.assertEqual(parse_note("A4"), 69)
        self.assertEqual(parse_note("Bb3"), 58)
        self.assertEqual(parse_note("F#-1"), 6)
        self.assertEqual(parse_note(36), 36)
        self.assertEqual(parse_chord("Am7", octave=3), [57, 60, 64, 67])
        self.assertEqual(parse_chord("Cmaj7", octave=4), [60, 64, 67, 71])
        self.assertEqual(get_scale_notes("A", "minor", octave=3), [57, 59, 60, 62, 64, 65, 67])
        self.assertEqual(len(get_scale_notes("C", "pentatonic_major", octave=4, octaves=2)), 10)

    def test_smf_round_trip_with_running_status(self) -> None:
        # Build raw SMF with running status manually (two consecutive note-ons without repeating 0x90)
        trk_body = (
            b"\x00\x90\x3c\x64"  # delta 0, Note On C4 vel 100
            b"\x60\x40\x64"      # delta 96, running status Note On E4 vel 100
            b"\x60\x80\x3c\x00"  # delta 96, Note Off C4
            b"\x00\x40\x00"      # delta 0, running status Note Off E4
            b"\x00\xFF\x2F\x00"  # EOT
        )
        raw = b"MThd\x00\x00\x00\x06\x00\x01\x00\x01\x01\xe0MTrk" + len(trk_body).to_bytes(4, "big") + trk_body
        mf = decode_smf(raw)
        self.assertEqual(mf.ppq, 480)
        self.assertEqual(len(mf.tracks), 1)
        note_ons = [e for e in mf.tracks[0].events if e.kind == "channel" and (e.raw[0] & 0xF0) == 0x90]
        self.assertEqual(len(note_ons), 2)
        self.assertEqual(note_ons[1].tick, 96)

    def test_compile_full_dsl_plan(self) -> None:
        plan = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "dsl-test",
                "bpm": 124.0,
                "time_signature": [4, 4],
                "key": "A",
                "mode": "minor",
                "markers": [{"bar": 1, "name": "Intro"}, {"bar": 3, "name": "Drop"}],
                "tracks": [
                    {
                        "id": "drums",
                        "name": "Drums",
                        "category": "DRUMS",
                        "midi_channel": 10,
                        "pattern": {
                            "bars": 2,
                            "drum_grid": {
                                "steps_per_bar": 16,
                                "swing": 0.1,
                                "hits": {
                                    "36": "X...x...X...x...",
                                    "38": "....x.......x...",
                                    "42": "x.o.x.o.x.o.x.g.",
                                },
                            },
                            "humanize": {"seed": 42, "timing_ticks": 4, "velocity": 5},
                        },
                    },
                    {
                        "id": "keys",
                        "name": "Keys",
                        "category": "KEYS",
                        "midi_channel": 1,
                        "program": 4,
                        "pattern": {
                            "bars": 2,
                            "chords": [
                                {"chord": "Am7", "bar": 1, "duration": 4.0, "velocity": 85},
                                {"chord": "Fmaj7", "bar": 2, "duration": 4.0, "velocity": 85},
                            ],
                            "cc": [
                                {"controller": 64, "value": 127, "bar": 1, "beat": 1},
                                {"controller": 74, "start_value": 20, "end_value": 110, "start_bar": 1, "end_bar": 3, "steps": 8},
                            ],
                        },
                    },
                    {
                        "id": "arp",
                        "name": "Arp",
                        "category": "ARP",
                        "midi_channel": 2,
                        "pattern": {
                            "bars": 2,
                            "notes": [{"note": "A3", "bar": 1, "beat": 1, "duration": 0.5, "velocity": 95}],
                            "arpeggio": {
                                "chord": "Am",
                                "pattern": "up_down",
                                "rate_steps_per_bar": 8,
                                "octaves": 2,
                                "bars": 2,
                            },
                        },
                    },
                    {
                        "id": "audio_vox",
                        "name": "Vox",
                        "category": "VOCAL",
                        "kind": "audio",
                    },
                ],
            }
        )

        mf = compile_plan_to_smf(plan)
        # Conductor + 3 MIDI tracks (audio skipped)
        self.assertEqual(len(mf.tracks), 4)

        with tempfile.TemporaryDirectory() as tmp:
            mid_path = Path(tmp) / "dsl-test.mid"
            written = write_smf(mid_path, mf)
            self.assertGreater(written, 0)
            info = inspect_smf(mid_path)
            self.assertEqual(info["format"], 1)
            self.assertEqual(info["ppq"], 480)
            self.assertEqual(info["tempos"][0]["bpm"], 124.0)
            self.assertEqual(info["time_signatures"][0]["numerator"], 4)
            self.assertEqual(len(info["markers"]), 2)
            self.assertEqual(info["markers"][1]["name"], "Drop")
            # Track 1 drums: (4 + 2 + 8) * 2 bars = 28 hits
            self.assertEqual(info["tracks"][1]["note_count"], 28)
            # Track 2 keys: 2 chords x 4 notes = 8 notes, 1 + 8 CC, 1 program change
            self.assertEqual(info["tracks"][2]["note_count"], 8)
            self.assertEqual(info["tracks"][2]["cc_count"], 9)
            self.assertEqual(info["tracks"][2]["program_changes"], 1)
            # Track 3 arp: 1 explicit + 16 arp steps = 17
            self.assertEqual(info["tracks"][3]["note_count"], 17)

            # Re-encode determinism check
            reparsed = read_smf(mid_path)
            self.assertEqual(encode_smf(reparsed), mid_path.read_bytes())

    def test_humanize_determinism(self) -> None:
        raw = {
            "schema_version": 1,
            "project_name": "det",
            "tracks": [
                {
                    "id": "t1",
                    "name": "T1",
                    "pattern": {
                        "bars": 1,
                        "drum_grid": {"steps_per_bar": 8, "hits": {"36": "x.x.x.x."}},
                        "humanize": {"seed": 7, "timing_ticks": 6, "velocity": 10},
                    },
                }
            ],
        }
        p = validate_project_plan(raw)
        self.assertEqual(encode_smf(compile_plan_to_smf(p)), encode_smf(compile_plan_to_smf(p)))

    def test_key_signature_sf_in_smf_range(self) -> None:
        from logic_pro_agent.midi import _KEY_SIG_SF, _MINOR_KEY_SIG_SF
        for table in (_KEY_SIG_SF, _MINOR_KEY_SIG_SF):
            for key_name, sf in table.items():
                self.assertGreaterEqual(sf, -7, f"{key_name} sf={sf} < -7")
                self.assertLessEqual(sf, 7, f"{key_name} sf={sf} > 7")

    def test_sample_plan_fixture_compiles_bass_positions(self) -> None:
        from logic_pro_agent.models import load_project_plan

        fixture = Path(__file__).resolve().parents[1] / "fixtures" / "sample_plan.json"
        plan = load_project_plan(fixture)
        mf = compile_plan_to_smf(plan)
        with tempfile.TemporaryDirectory() as tmp:
            mid_path = Path(tmp) / "sample_plan.mid"
            write_smf(mid_path, mf)
            info = inspect_smf(mid_path)
            bass_info = info["tracks"][2]
            self.assertEqual(bass_info["name"], "Bass - DLS")
            self.assertEqual(bass_info["note_count"], 32)
            self.assertEqual(bass_info["max_tick"], 7680)
        bass_track = mf.tracks[2]
        note_on_ticks = sorted(
            ev.tick for ev in bass_track.events if ev.kind == "channel" and (ev.raw[0] & 0xF0) == 0x90 and ev.raw[2] > 0
        )
        self.assertEqual(len(set(note_on_ticks)), 32)
        self.assertEqual(note_on_ticks[0], 0)
        self.assertEqual(note_on_ticks[-1], 7440)

    def test_start_beat_and_duration_beats_aliases(self) -> None:
        plan = validate_project_plan(
            {
                "schema_version": 1,
                "project_name": "alias-test",
                "ppq": 480,
                "tracks": [
                    {
                        "id": "t1",
                        "name": "Aliases",
                        "pattern": {
                            "notes": [
                                {"pitch": 60, "start_beat": 1.0, "duration_beats": 1.5, "velocity": 100},
                            ],
                            "chords": [
                                {"chord": "C", "start_beat": 4.0, "duration_beats": 2.0, "velocity": 90},
                            ],
                            "cc": [
                                {"controller": 74, "value": 80, "start_beat": 2.5},
                            ],
                        },
                    }
                ],
            }
        )
        mf = compile_plan_to_smf(plan)
        tr = mf.tracks[1]
        note_ons = [e for e in tr.events if e.kind == "channel" and (e.raw[0] & 0xF0) == 0x90 and e.raw[2] > 0]
        note_offs = [e for e in tr.events if e.kind == "channel" and (e.raw[0] & 0xF0) == 0x80]
        ccs = [e for e in tr.events if e.kind == "channel" and (e.raw[0] & 0xF0) == 0xB0]
        self.assertEqual(note_ons[0].tick, 480)
        self.assertEqual(note_offs[0].tick, 1200)  # 480 + 1.5 * 480
        self.assertEqual(note_ons[1].tick, 1920)  # 4.0 * 480
        self.assertEqual(note_offs[1].tick, 2880)  # 1920 + 2.0 * 480
        self.assertEqual(ccs[0].tick, 1200)  # 2.5 * 480

    def test_write_smf_refuses_protected_path(self) -> None:
        mf = MidiFile(ppq=480, format=1, tracks=[MidiTrack()])
        with self.assertRaises(PermissionError):
            write_smf(Path.home() / "Music" / "Logic" / "evil.mid", mf)


if __name__ == "__main__":
    unittest.main()
