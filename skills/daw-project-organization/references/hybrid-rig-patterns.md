# Hybrid Hardware + Companion Plugin Patterns

Generic DAW-portable guide for pairing any physical hardware synthesizer or drum machine audio return with its companion software editor/synth plugin.

## 1. The Archetype

A hybrid instrument pair has two distinct tracks that belong together visually:

1. **Companion plugin track** (Software Instrument): hosts the software version or editor/librarian plugin for fast sketching, patch recall, and MIDI editing.
2. **Hardware audio return track** (Mono or Stereo Audio): captures the physical line or Hi-Z output from the hardware unit, tagged with physical inputs (for example, `[SY] Hardware Synth (In 5-6)` or `[BS] Bass DI (In 1 INST)`).

Optionally, a third **External MIDI** track sends recorded MIDI notes/CC back to the hardware unit for re-performance or printing.

## 2. Grouping Comparison

| Method | Audio Path | MIDI Path | Hazard Level | Recommended For |
| :--- | :--- | :--- | :--- | :--- |
| **Adjacent Colored Pair** (no stack) | Independent outputs; zero extra Aux/VCA row | Strictly isolated per track | **Lowest** | Lean tracking templates (`<= 12` visible rows) with minimal nesting |
| **Folder Stack** (VCA-style parent) | Independent child outputs; parent provides shared fader/mute/solo | Parent cannot hold MIDI regions; zero broadcast | **Low** | Single-row collapse + shared level/mute/solo without altering audio/MIDI routing |
| **Summing Stack** (Aux-bus parent) | Shared Aux bus enables group EQ/comp | Parent broadcasts MIDI regions and MIDI FX to **all** children | **High** | Pure software layers only; avoid for mixed hardware-audio + plugin/external-MIDI pairs |

### Why Summing Stacks Fail on Hybrid Pairs

Putting a hardware audio return and a software/external-MIDI track inside one Summing Stack causes four recurring bugs:
1. **Channel/Omni clashes**: Incoming MIDI intended for one voice triggers both the companion plugin and external hardware.
2. **Feedback loops**: If hardware `Local Control = ON` or USB/DIN paths echo back into the DAW input, notes loop indefinitely and consume all polyphony.
3. **Unintended CC/Program Changes**: Automation or controller traffic aimed at the plugin jumps presets or filter states on the hardware.
4. **Stuck Note-Offs**: Cycle jumps, punch-ins, or track muting drop Note-Off messages on external hardware ports.

## 3. `Local Control` & MIDI Isolation Rules

- **Playing hardware through DAW MIDI routing (recording MIDI or triggering from piano roll):** Set hardware `Local Control = OFF`. Let the DAW route notes exclusively to the intended track output.
- **Tracking raw hardware audio with zero DAW MIDI output:** `Local Control = ON` is safe only when no External MIDI track echoes back to the unit.
- **Per-track MIDI input isolation:** Assign explicit **MIDI Input Port** and **MIDI Channel** on each track instead of leaving both the companion plugin and external MIDI track armed on `All` / `Omni`.
- **Single MIDI return path:** Verify you are not sending clock/notes simultaneously over both USB-MIDI and 5-pin DIN to the same device.
- **Virtual loopback check:** Ensure IAC/virtual MIDI buses do not route track output back into the track's own input.

## 4. Monitoring & Latency Hygiene

- Never monitor both **hardware direct monitoring** and **DAW software input monitoring** on the same take (creates flanging/comb filtering).
- During live tracking, keep low-latency monitoring active and avoid lookahead/linear-phase plugins on the mix bus.
- If a hardware synth and companion plugin are intentionally layered, verify acoustic timing alignment before committing to print.

## 5. Print-and-Archive Workflow

When a hardware part is ready to lock:

1. Disarm the companion plugin track and mute whichever layer is not being recorded.
2. Record/print the live hardware performance onto the dedicated audio return track (check peak headroom: `-18 to -10 dBFS`).
3. Verify timing, tuning, and tail decay after the final bar (leave extra tail room for reverb/delay/release).
4. Mute or power off the source External MIDI / plugin track, clear its record-arm flag, and hide it if cluttering the view.
5. Keep the printed audio track visible and color-matched to its category prefix. The physical hardware is now free for the next voice.
