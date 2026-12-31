# Logic Pro `13.x` Mapping (`organization.py`)

Concrete mapping from the DAW-portable rules in [SKILL.md](../SKILL.md) to `src/logic_pro_agent/organization.py`.

## 1. Canonical Category Order, Prefixes & 96-Color Palette

Logic Pro's 96-color palette has 4 rows x 24 hue columns:
- Row `0` (`0..23`): dark
- Row `1` (`24..47`): standard
- Row `2` (`48..71`): light
- Row `3` (`72..95`): muted

All 22 entries in `CATEGORY_ORDER` (rank `0..21`; unknown categories return `22` via `category_rank()`):

| Rank | Category | Prefix | Default Alias | Logic Index | Row / Shade | Default Icon Key |
| :---: | :--- | :---: | :--- | :---: | :--- | :--- |
| 0 | `DRUMS` | `DR` | `orange` | `28` | Row 1 (standard) | `drums` |
| 1 | `PERC` | `PC` | `amber` | `29` | Row 1 (standard) | `percussion` |
| 2 | `BASS` | `BS` | `blue` | `41` | Row 1 (standard) | `bass` |
| 3 | `KEYS` | `KY` | `teal` | `37` | Row 1 (standard) | `keys` |
| 4 | `PIANO` | `PN` | `cyan` | `38` | Row 1 (standard) | `piano` |
| 5 | `SYNTH` | `SY` | `purple` | `44` | Row 1 (standard) | `synth` |
| 6 | `PAD` | `PD` | `violet` | `43` | Row 1 (standard) | `pad` |
| 7 | `LEAD` | `LD` | `magenta` | `46` | Row 1 (standard) | `lead` |
| 8 | `ARP` | `AR` | `pink` | `47` | Row 1 (standard) | `synth` |
| 9 | `GUITAR` | `GT` | `green` | `34` | Row 1 (standard) | `guitar` |
| 10 | `STRINGS` | `ST` | `yellow` | `31` | Row 1 (standard) | `strings` |
| 11 | `BRASS` | `BR` | `gold` | `30` | Row 1 (standard) | `brass` |
| 12 | `WOODWIND` | `WW` | `lime` | `33` | Row 1 (standard) | `woodwind` |
| 13 | `VOCAL` | `VX` | `red` | `25` | Row 1 (standard) | `vocal` |
| 14 | `AUDIO` | `AU` | `sky` | `39` | Row 1 (standard) | `audio` |
| 15 | `MIDI` | `MD` | `indigo` | `42` | Row 1 (standard) | `midi` |
| 16 | `FX` | `FX` | `rose` | `47` | Row 1 (standard) | `fx` |
| 17 | `BUS` | `BU` | `gray` | `87` | Row 3 (muted) | `bus` |
| 18 | `AUX` | `AX` | `slate` | `88` | Row 3 (muted) | `aux` |
| 19 | `MIX` | `MX` | `charcoal` | `16` | Row 0 (dark) | `mix` |
| 20 | `REFERENCE` | `REF` | `silver` | `63` | Row 2 (light) | `reference` |
| 21 | `MASTER` | `MS` | `white` | `71` | Row 2 (light) | `master` |

### Notable Naming & Swatch Quirks

- **`VOCAL -> VX` vs `[VO]`**: `organization.py` canonically maps `VOCAL` to prefix `VX` (`[VX]`). Treat informal `[VO]` shorthand as an external alias; do not emit `[VO]` when targeting `organization.json`.
- **`ARP` / `FX` share index `47`**: Both `pink` and `rose` map to Row 1, column 23 (`index 47`). Rely on `[AR]` vs `[FX]` prefix and icon key (`synth` vs `fx`) to distinguish them.
- **Neutral row aliases**: `MASTER` (`white`) maps to index `71` (`light_pink`, rightmost column of Row 2), `MIX` (`charcoal`) maps to index `16` (`dark_azure`), `REFERENCE` (`silver`) maps to index `63` (`light_sky`), `BUS` (`gray`) maps to `87` (`muted_sky`), and `AUX` (`slate`) maps to `88` (`muted_azure`).
- **Name formatting**: `format_track_name(track, include_prefix=True, max_length=48)` emits `[XX] <name>` capped at 48 characters and is idempotent when the prefix already matches.

## 2. Track Stack Key Commands

| Stack Kind | Logic Menu Command | Direct Key Command ID | Routing Behavior | Use For |
| :--- | :--- | :--- | :--- | :--- |
| `folder` | `GMT_017_CreateTrackStack` | `KCE_381_CreateFoldStack` | VCA-style master fader/mute/solo; child outputs stay independent; parent cannot hold MIDI regions | Hardware audio return + companion plugin pair; grouping independent stems without shared inserts |
| `summing` | `GMT_017_CreateTrackStack` | `KCE_382_CreateSumStack` | Routes child audio to a shared Aux bus; selecting parent broadcasts MIDI regions/FX to children | Software-only drum kits (`Drum Machine Designer`), layered soft-synth patches, pure audio stem buses |

## 3. Automated Validation & Diagnostics

`build_organization_manifest()` emits both fatal-free structural checks and non-fatal warnings in `staged/organization.json`:

- **`validate_organization(plan)` -> `validation_errors`**:
  - Unknown color alias / out-of-range index (`0..95`)
  - Invalid stack `kind` (must be `"summing"` or `"folder"`)
  - Unknown or duplicated `track_id` across stacks
  - Non-contiguous `track_ids` (Logic Pro AX stacking requires adjacent tracks in Tracks area order)
- **`organization_warnings(plan)` -> `validation_warnings`**:
  - Flags any `summing` stack that mixes `kind == "audio"` tracks with `kind in ("software_instrument", "external_midi")` tracks, recommending a `folder` stack or separate summing buses to avoid MIDI routing/monitoring conflicts.

## 4. Drum Machine Designer (DMD) & Aux Track-Count Hygiene

In Logic Pro, a single Summing Stack hosting `Drum Machine Designer` (DMD) or multi-output sampler kits spawns dozens of nested pad subtracks and Aux channels internally. Even when visually collapsed, those objects inflate total channel count, scatter bus numbers, and slow AX index targeting.

Hygiene rules for Logic Pro templates:
- Keep `[DR]` Summing Stacks **collapsed** (`>` disclosure triangle closed) in tracking templates.
- Keep only the **active kit** loaded; save alternate kits as **Library Patches / Channel Strip Settings** instead of keeping extra powered-off kit stacks in the project.
- Use **Hide (`H`)** for rarely touched subtracks or archived print sources during live tracking so visible top-level rows remain `<= 12`.
- Keep `Stereo Out` (`[MS]`) clean (metering only) in mix templates; place bus compression/EQ/limiting on `[MX]`, and route muted `[REF]` directly to `Stereo Out` so reference tracks bypass `[MX]`.

## 5. Related Skill

- **`logic-pro-agent`** — executes `ProjectPlan` scaffolding, `staged/organization.json` generation, and TCC-gated AX track naming/coloring/stacking.
