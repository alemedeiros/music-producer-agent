---
name: daw-project-organization
description: Use when creating, auditing, or refactoring DAW project templates, track ordering, naming prefixes, color coding, Track Stacks/folders, hybrid hardware-synth and plugin pairings, or preparing tracking vs mixing session layouts.
---

# DAW Project Organization

Consistent console order and tracking-vs-mixing separation prevent MIDI feedback, latency bloat, and lost momentum in any DAW.

## 1. Canonical Track Order (Rhythm-First)

Insert tracks in their role slot—never append at the bottom out of haste.

1. **Rhythm**: `[DR]`, `[PC]` (orange/amber)
2. **Low End**: `[BS]` (blue)
3. **Harmony**: `[KY]`, `[PN]`, `[SY]`, `[PD]`, `[LD]`, `[AR]`, `[GT]`, `[ST]`, `[BR]`, `[WW]`
4. **Vocals**: `[VX]` canonical (`[VO]` alias; red)
5. **Utility/FX**: `[AU]`, `[MD]`, `[FX]`
6. **Buses/Master**: `[BU]`, `[AX]`, `[MX]`, `[REF]`, `[MS]` (neutrals)

**Performer-First exception:** Place `[KY]`/`[SY]` above `[DR]` ONLY when: (1) solo live-tracking template, (2) `<=10` visible rows, and (3) `[DR]` sits directly above `[BS]`.

## 2. Track Stack & Folder Rules

`MUST NOT` mix a hardware audio return with a software instrument or external MIDI track in one **Summing Stack**. Summing headers broadcast MIDI to children, risking channel clashes, feedback loops, stray CC/Program Changes, and stuck notes.

- **Software-only layers** (multi-pad drums, soft-synths): **Summing Stack** (Aux bus).
- **Hardware return + companion plugin**: **Folder Stack** (VCA-style, zero MIDI broadcast).
- **Lean tracking** (`<=12` rows): **Adjacent Colored Pair** (no parent row).

Hybrid guardrails: set `Local Control=OFF` when routing MIDI back, isolate per-track MIDI ports/channels (never `All`/Omni), and print finalized audio before archiving MIDI. See [references/hybrid-rig-patterns.md](references/hybrid-rig-patterns.md).

## 3. Naming, Color & Icon Taxonomy

Format: `[XX] <Name> [(In X[-Y])]` (max 48 chars). Tag physical inputs. Use one hue per category across projects and one icon per role.

## 4. Tracking vs Mixing Separation

`MUST` keep tracking and mixing/mastering templates separate.

- **Tracking**: Zero regions, low buffer, zero linear-phase EQ or lookahead limiters (even bypassed). Load only the active kit; save extra kits as patches/channel strips, not powered-off tracks. Collapse stacks, hide unused auxes, keep `<=12` visible rows.
- **Mixing/Mastering**: Pre-fader metering, `-18` to `-10 dBFS` peaks, `-6 dBFS` master headroom. Put bus FX on `[MX]`; meters only on `[MS]`.
- **Reference (`[REF]`)**: Muted, routed directly to `[MS]`/Stereo Out, bypassing `[MX]`.

## 5. Rationalizations to Reject

- *"Append at the bottom for momentum."* Slot placement keeps `[DR]`/`[BS]` paired.
- *"Summing Stack keeps the pair tidy."* Use Folder Stack or Adjacent Pair; Summing broadcasts MIDI.
- *"Bypassed mastering FX and 40 powered-off kits fit one template."* Split templates; save extra kits as patches.

## 6. Binary Audit Checklist

- Rhythm-First (`[DR]`/`[BS]` adjacent) or Performer-First predicate met
- Zero mixed hardware-audio + MIDI/instrument Summing Stacks
- `[XX]` prefix, consistent hue, `(In X[-Y])` hardware labels
- Zero mastering FX or inactive kit bloat in tracking
- `[REF]` muted, bypasses `[MX]`
- Visible rows `<=12`; stacks collapsed; auxes hidden

## References

- [references/logic-pro-mapping.md](references/logic-pro-mapping.md)
- [references/hybrid-rig-patterns.md](references/hybrid-rig-patterns.md)
- Related skill: `logic-pro-agent`
