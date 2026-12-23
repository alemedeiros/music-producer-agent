# Logic Pro 13.0.1 Bundle, Template, Patch, and Channel Strip Format

Research verified read-only on `Darwin arm64`, macOS `26.6.2` (`25G83`), against Logic Pro `13.0.1` (`CFBundleVersion = 7801.111.1`). Zero personal media or user names are reproduced here.

## 1. Host & Target Binary

- **Bundle**: `/Applications/Logic Pro.app` (`CFBundleIdentifier = com.apple.logic10`, `CFBundleShortVersionString = 13.0.1`, `CFBundleVersion = 7801.111.1`).
- **AppleScript / OSA**: `NSAppleScriptEnabled = True`, `OSAScriptingDefinition` absent, zero `*.sdef` files anywhere inside `/Applications/Logic Pro.app/Contents/`.
- **DAWproject**: Unsupported natively in Logic Pro 11, 12, and 13. Zero `.dawproject` entries exist in `CFBundleDocumentTypes`.
- **Registered Interchange Extensions** (`CFBundleDocumentTypes`, 39 unique extensions): `logicx`, `logic`, `lso`, `son`, `patch`, `midi`/`mid`/`smf`/`kar`, `band`/`gbProj`, `omf`, `aaf`, `xml` (FCP XML), `fcpxml`, `fcpxmld`, `aif`/`aiff`, `caf`, `sd2`, `sd1`, `wav`/`wave`, `flac`, `pst`, `cst`, `sdir`/`SDIR`, `exs`/`SBK`, `logikcs`, `lpi`, `tl`, `gchdb`, `dpst`, `grid`, `pattern`, `acp`, `ubs`.

## 2. Inspected Directories & Bundle Topology

| Path | Inventory Summary |
| :--- | :--- |
| `/Applications/Logic Pro.app/Contents/Resources/Project Templates/NewProject/` | 6 templates: `01 Hip Hop.logicx`, `02 Electronic.logicx`, `03 Songwriter.logicx`, `04 Orchestral.logicx`, `05 Multi-Track Stereo Production.logicx`, `06 Music For Picture.logicx` (plus sibling dirs `Live Loop Grids/` and `Tutorials/`). |
| `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Projects/Templates/Quickstart.logicx` | Built-in Logic Pro 13.0 template (`Contents/Resources/*.lproj/InfoPlist.strings` + `template.tif`, `Resources/ProjectInformation.plist`, `Alternatives/000/{DisplayState.plist, DisplayStateArchive, MetaData.plist, ProjectData}`). |
| `<user-base-project>.logicx` (Logic Pro 12.4) | `Resources/ProjectInformation.plist`, `Media/Audio Files/` (empty), `Alternatives/000/{DisplayState.plist, DisplayStateArchive, MetaData.plist, PreviewMovie.mp4, ProjectData, Undo Data.nosync/, WindowImage.jpg, Project File Backups/{00,01}/{MetaData.plist, ProjectData}}`. |
| `~/Music/Audio Music Apps/Patches/` | Empty subdirectories: `Instrument/`, `Mix Bus/`, `Audio/`. |
| `~/Music/Audio Music Apps/Channel Strip Settings/` | Empty subdirectories: `Track/`, `Instrument/`, `Output/`, `Bus/`. |
| `~/Music/Audio Music Apps/Plug-In Settings/` | 38 per-plugin subdirectories (0 files). |
| `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Patches/` | 62 bundled `.patch` bundles (`Instrument`: 57, `Aux`: 3, `Audio`: 2). |
| `/Applications/Logic Pro.app/Contents/Resources/Library.bundle/Channel Strip Settings/` | 40 bundled standalone `.cst` files under `Processing/` (`Dynamics`: 8, `Effects`: 15, `Utility`: 5, `Vocal Tools`: 12). |

## 3. Template & Project Comparison Matrix

| Bundle | `LastSavedFrom` | `projectAssetFlags` | `MetaData.Version` | `NumberOfTracks` | `BPM` | `SampleRate` | `ProjectData` Bytes | `ProjectData` `ver` (u32 LE @4) | `DisplayStateArchive` Bytes |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `01 Hip Hop.logicx` | Logic Pro X 11.0.0 (6000) | 65 | 3 | 34 | 70.0 | 48000 | 1862456 | `199120` (`d0090300`) | 27278 |
| `02 Electronic.logicx` | Logic Pro X 11.0.0 (6000) | 65 | 3 | 38 | 128.0 | 48000 | 2224679 | `199120` (`d0090300`) | 28548 |
| `03 Songwriter.logicx` | Logic Pro X 11.0.0 (6000) | 1 | 3 | 5 | 96.0 | 48000 | 706269 | `199120` (`d0090300`) | 21160 |
| `04 Orchestral.logicx` | Logic Pro X 10.5.0.1 (5255) | 1 | 3 | 23 | 120.0 | 48000 | 1494382 | `199120` (`d0090300`) | 30187 |
| `05 Multi-Track Stereo Production.logicx` | Logic Pro X 10.0.5 (3130.8) | 1 | 3 | 25 | 120.0 | 48000 | 781202 | `199120` (`d0090300`) | 21067 |
| `06 Music For Picture.logicx` | Logic Pro X 10.2.2.1 (4369.28) | 1 | 3 | 28 | 120.0 | 48000 | 1416784 | `199120` (`d0090300`) | 22074 |
| `Quickstart.logicx` | Logic Pro Creator Studio 13.0 ((null)) | 1 | 4 | 27 | 120.0 | 48000 | 680876 | `199122` (`d2090300`) | 60101 |
| `<user-base-project>` | Logic Pro 12.4 (6707) | 8265 | 3 | 3 | 60.0 | 48000 | 572030 | `199121` (`d1090300`) | 13189 |

All 8 inspected projects report `BundleVersion = 2.0`, `SongKey = "C"`, `SongGenderKey = "major"`, `SongSignatureNumerator = 4`, `SongSignatureDenominator = 4`, `HasARAPlugins = false`.

Backup progression observed inside `<user-base-project>/Alternatives/000/`:
- `backup_00`: 531244 B, `BPM=80.0`, `NumberOfTracks=3`, `gnoS_sz=14238`, `karT=90`, `qeSM=47`, `OCuA=362`, `bplist00=23`, `umua=2`.
- `backup_01`: 562530 B, `BPM=60.0`, `NumberOfTracks=3`, `gnoS_sz=14238`, `karT=90`, `qeSM=47`, `OCuA=362`, `bplist00=23`, `umua=2`.
- `current`: 572030 B, `BPM=60.0`, `NumberOfTracks=3`, `gnoS_sz=23318`, `karT=91`, `qeSM=48`, `OCuA=362`, `bplist00=23`, `umua=2`.

## 4. Plist & Archive Schemas

### 4.1 `Resources/ProjectInformation.plist` (`bplist00`)

Core keys (all 8 inspected bundles):
- `BundleVersion` (`float`, `2.0`)
- `HasProjectFolder` (`bool`)
- `LastSavedFrom` (`str`)
- `VariantNames` (`dict[str, str]`, key `"0"`)
- `VariantNamesV2` (`dict[str, str]`, key `"0": "{PROJECT_NAME}"`)
- `WasOnceSavedFromLPX` (`bool`)
- `projectAssetFlags` (`int`: `1`, `65`, `8265`)

Optional key:
- `FileChecks` (`list[str]`, `.exs` asset paths): present in `04 Orchestral.logicx` (19 entries) and `06 Music For Picture.logicx` (10 entries).

### 4.2 `Alternatives/000/MetaData.plist` (`bplist00`)

22-key set across Logic 10.x–13.0 (`Version` increments `3 -> 4` in Logic Pro 13.0 `Quickstart.logicx`; optional `AlchemyFiles` present in `01 Hip Hop.logicx`):
`AudioFiles`, `BeatsPerMinute`, `FrameRateIndex`, `HasARAPlugins`, `HasGrid`, `ImpulsResponsesFiles`, `NumberOfTracks`, `PlaybackFiles`, `QuicksamplerFiles`, `SampleRate`, `SamplerInstrumentsFiles`, `SignatureKey`, `SongGenderKey`, `SongKey`, `SongSignatureDenominator`, `SongSignatureNumerator`, `SurroundFormatIndex`, `SurroundModeIndex`, `UltrabeatFiles`, `UnusedAudioFiles`, `Version`, `isTimeCodeBased`.

`MetaData.plist` is a Finder/Spotlight/QuickLook summary cache, NOT the authoritative arrangement source of truth; Logic reads `ProjectData`.

### 4.3 `Alternatives/000/DisplayState.plist` (`bplist00`)

Top-level keys: `displayDataVersion` (`1`), `screenVisibleFrames`, `docPreferences` (`EXSEditorGlobalPersistency`, `nibwStates`, optional `fairfaxPanelState`), `screensetCurrSlot`, `screensetDictArray` (array of `{layoutDictArray: [{docwWindowType, docwWindowState}], screensetName, screensetLocked, partboxFloats, screensetSlot}`).

### 4.4 `Alternatives/000/DisplayStateArchive` (`bplist00`)

Standard `NSKeyedArchiver` (`$version: 100000`, `$archiver: "NSKeyedArchiver"`, `$top`, `$objects`). In `Quickstart.logicx`: 1051 objects, 5 unique classes (`NSArray`, `NSDictionary`, `NSMutableArray`, `NSMutableDictionary`, `NSMutableString`).

### 4.5 `Contents/Resources/<locale>.lproj/InfoPlist.strings` (template only)

In `Quickstart.logicx`, stored as `bplist00` with `CFBundleDisplayName` (`"Quick Start"`) and `TemplateDescription`.

## 5. `ProjectData` Binary Container Structure

Verified by walking all chunks to `exact_eof=True` on `Quickstart.logicx` (13.0), `03 Songwriter.logicx` (11.0), `01 Hip Hop.logicx` (11.0), `05 Multi-Track Stereo Production.logicx` (10.0.5 / `199120`), and `<user-base-project>` (12.4).

### 5.1 Root File Envelope (24 bytes, offsets `0..24`)

| Offset | Size | Type | Value / Meaning |
| ---: | ---: | :--- | :--- |
| `0` | 4 | bytes | Magic `23 47 c0 ab` (`0xABC04723` LE) |
| `4` | 4 | `u32 LE` | Format version: `199120` (10.x–11.0), `199121` (12.4), `199122` (13.0) |
| `8` | 4 | `u32 LE` | Observed constant `4` |
| `12` | 4 | `u32 LE` | Observed constant `0x00080001` (`524289`) |
| `16` | 4 | `u32 LE` | Payload size: exactly `file_size - 24` |
| `20` | 4 | `u32 LE` | Observed constant `0` |

### 5.2 Top-Level Chunk Header (36 bytes, sequential from offset `24` to EOF)

No central table of contents exists; sequential chunk walk hits EOF exactly.

| Offset | Size | Type | Meaning |
| ---: | ---: | :--- | :--- |
| `0` | 4 | ASCII | Reversed FourCC tag (e.g. `gnoS` = `"Song"`, `karT` = `"Trak"`, `OCuA` = `"AuCO"`, `UCuA` = `"AuCU"`) |
| `4` | 2 | `u16 LE` | Chunk version (`gnoS`: `6` in 11.0, `8` in 12.4/13.0; `karT`: `6`; `ProjectData` `OCuA`: `7` in 10.x–12.4, `8` in 13.0; `ProjectData` `UCuA`: `4` in 10.x–11.0, `5` in 12.4, `7` in 13.0; across 450 bundled `.cst` files: `OCuA` in `[1, 2, 5, 6, 7]`, `UCuA` in `[1, 2, 3, 4]`) |
| `6` | 2 | `u16 LE` | Subtype / section flag (e.g. `0xffff` for `gnoS`/`ktSU`, `14` for `OCuA`/`UCuA`/`nCuA`/`ryaL`/`tScS`/`ediV`, `23` for `karT`, `32` for `qSxT`) |
| `8` | 14 | bytes | Tentative record ID / parent / flags block (subfields unverified; in `gnoS`, `u64 LE @8 = 0xffffffffffffffff`; in `qeSM`, `0xffffffffffffffff` spans `[14:22]`, with `u64 LE @8 == 0xffffffffffffffff` in `0/499` chunks) |
| `22` | 4 | `u32 LE` | Observed constant `2` across all `11,113` chunks in all 8 `ProjectData` files |
| `26` | 2 | `u16 LE` | Header field (`2` across all `11,113` `ProjectData` chunks; `1` on `382` or `2` on `3,826` across `4,208` chunks in 450 bundled `.cst` files) |
| `28` | 8 | `u64 LE` | Payload length in bytes (`next_chunk = pos + 36 + payload_size`) |

### 5.3 Observed Chunk Tags & Counts

| Tag | Reversed | `Quickstart` (13.0) | `01 Hip Hop` (11.0) | `03 Songwriter` (11.0) | `<user-base>` (12.4) | Role / Notes |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `gnoS` | `Song` | 1 | 1 | 1 | 1 | Global song chunk; nested `23 47 c0 ab` header at offset 60 (`ver=1575376/1575377/1575378`) |
| `qeSM` | `MSeq` | 102 | 75 | 26 | 48 | Sequence header (`sz=305`, region/sequence name) |
| `karT` | `Trak` | 225 | 179 | 48 | 91 | Track record (`sz=0` or `sz=58` containing UUID-like 16-byte field) |
| `qSvE` | `EvSq` | 102 | 75 | 26 | 48 | Event sequence (1:1 count with `qeSM`; holds MIDI/region events) |
| `OCuA` | `AuCO` | 380 | 919 | 885 | 362 | Channel strip object header (`Audio`, `Input`, `Aux`, `Inst`, etc.) |
| `UCuA` | `AuCU` | 226 | 319 | 72 | 26 | Channel strip plug-in/parameter sub-chunk (shared format with `.cst`) |
| `nCuA` | `AuCn` | 13 | 13 | 13 | 13 | Audio engine config |
| `ivnE` | `Envi` | 40 | 54 | 19 | 14 | MIDI Environment |
| `tSxT`/`lytS` | `TxSt`/`Styl` | 32/32 | 32/32 | 32/32 | 32/32 | Text styles / score styles |
| `MneG` | `GenM` | 29 | 4 | 3 | 3 | Drummer / session-player metadata |
| `ktSU` | `UStk` | 1 | 0 | 0 | 0 | Observed only in Logic Pro 13.0 `Quickstart.logicx` (`ver=2`, `sub=65535`, `sz=8`, zeroed payload; semantic role unverified) |
| `ddAG`/`pilC`/`dirG` | `GAdd`/`Clip`/`Grid` | 0 | 0 | 0 | 36/3/1 | Observed in `<user-base-project>` (12.4) |
| `gnnT`/`qSxT` | — | `1`/`0` | `0`/`1` | `0`/`1` | `0`/`0` | `gnnT` (`ver=1, sub=14, sz=594`) in `Quickstart.logicx`; `qSxT` (`ver=1, sub=32`) in `01`/`02`/`03` (`1`x `sz=100`) and `05` (`3`x: `sz=100, 412, 412`) |

Embedded payloads inside `ProjectData`:
- `bplist00` blocks: 94 in `Quickstart` (`94/94` `NSKeyedArchiver`), 194 in `01 Hip Hop`, 34 in `03 Songwriter` (includes 1 non-`NSKeyedArchiver` `CGPMD\x00\x00\x00bplist00` dict `{'processorID': 39}`, 60 B), 23 in `<user-base-project>`.
- `GAMETSPP` (native Logic `.pst` blobs): 52 in `Quickstart`, 65 in `01 Hip Hop`, 28 in `03 Songwriter`, 1 in `<user-base-project>`.
- Entropy of `Quickstart` `ProjectData` is `3.971` bits/byte (mostly uncompressed binary with rare zlib blobs).

## 6. `.patch` Bundle Format

Directory package containing:
- `#Root.cst` (present in `62/62` bundled patches).
- Optional child `*.cst` files (`348` child entries; `410` total `.cst` files across 62 patches).
- `data.plist` (`bplist00`, keys: `VersionPatches = 40014`, `channels = list[dict]`).
- Optional `com.apple.musicapps.tags.plist` (XML plist, `58/62` patches): `MASKTypeIdentifier` (`58/62`), `MASKTagging` (`58/62`), `MASKContentInfo` (`54/62`; contains `MASKAssetDependencies` in `47/62`), `MASKKeyValueData` (`54/62`), `MASKSubTypeIdentifier` (`52/62`).
- Optional `prelisten.caf` (`12/62`) and `.xml` (`2/62`).

`data.plist` channel dictionary keys (union across 62 patches):
`Filename`, `Root`, `UUID`, `Channel_name`, `Channel_seqColorIndex`, `Track_icon`, `Channel_chaStrCategory`, `Channel_instID`, `Channel_inputIsBus`, `Channel_inputIsStereo`, `Channel_inputIndex_1`, `Channel_outputIsBus`, `Channel_outputIsStereo`, `Channel_outputIndex`, `Channel_receiveChannel`, `Channel_isMuted`, `Channel_isSolo`, `Channel_sends`, `Channel_sideChains`, `Channel_userDidModifySmartControls`, `Channel_articulation`, `Channel_drumMachineGridState`, `Channel_metaPluginExclusiveClass`, `Channel_metaPluginNoteNr`, `Channel_metaPluginNoteNrInput`, `Channel_metaPluginNoteNrOutput`, `Channel_metaPluginPadIndex`.

## 7. `.cst` (Channel Strip Setting) Format

`.cst` is NOT a raw plist. It uses the exact same 36-byte reversed-FourCC chunk header as `ProjectData` (`exact_eof=True` verified):
- `Punchy Bottom.patch/#Root.cst` (33489 B): `OCuA(v6, sz=229)` + 10x `UCuA(v2)` + `OCuA(v6, sz=14)` trailer (12 `GAMETSPP`, 4 `bplist00`).
- `Processing/Dynamics/Ambience Enhancer.cst` (5836 B): `OCuA(v1, sz=200)` + 6x `UCuA(v1)` + `OCuA(v1, sz=14)` trailer (3 `GAMETSPP`, 2 `bplist00` containing `MAPlugInParameterMapping` and Smart Controls `WsIdentity` metadata).
- `OCuA` trailer chunk payload (`sz=14`) ends with `35 12 00 00`.

## 8. Capability Classification Matrix

- **`[HEADLESS-SAFE]`**: Deterministic file-level operation without launching Logic Pro GUI.
- **`[HEADLESS-STAGED]`**: Artifact generated offline in standard/bundle format; Logic Pro GUI/open/import action required to materialize inside `ProjectData`.
- **`[GUI-REQUIRED]`**: Requires live Logic Pro UI / Accessibility / key commands; no public API, `.sdef`, or safe binary mutation path.

| Capability | Classification | Hard Evidence |
| :--- | :--- | :--- |
| Create project from template (`.logicx` copy) | `[HEADLESS-SAFE]` | Clone valid `.logicx` bundle; update `Resources/ProjectInformation.plist` (`VariantNames["0"]`) only. `MUST NOT` mutate `ProjectData` bytes. |
| Read project metadata (BPM, key, sample rate, track count, Logic version) | `[HEADLESS-SAFE]` | Standard `bplist00` parsing of `ProjectInformation.plist` and `MetaData.plist`. |
| Read/inspect `ProjectData` chunk inventory (read-only) | `[HEADLESS-SAFE]` | 24-byte root envelope + sequential 36-byte chunk walk reaches `exact_eof=True` across Logic 10.x–13.0. |
| Generate MIDI clips, tempo, time signature, markers (`.mid` SMF Type 1) | `[HEADLESS-STAGED]` | Logic Pro 13.0.1 declares `public.midi-audio` (`mid`, `midi`, `smf`, `kar`). Import requires GUI/open action. |
| Inject MIDI regions/events directly into `ProjectData` (`qSvE`/`qeSM`) | `[GUI-REQUIRED]` | Undocumented version-drifting binary format (`199120`->`199121`->`199122`; `ktSU` new in 13.0). Direct mutation risks corruption. |
| Stage `.patch` / `.cst` files on disk | `[HEADLESS-STAGED]` | Staging under `~/Music/Audio Music Apps/Patches/` or `Channel Strip Settings/` exposes them in Library; `#Root.cst` / `GAMETSPP` payloads remain opaque binary. |
| Add tracks to an existing `.logicx` project | `[GUI-REQUIRED]` | Coupled counters/IDs span `karT`, `qeSM`, `qSvE`, `OCuA`, `UCuA`, `ivnE`, and `gnoS`. |
| Insert/replace/configure AU or stock plugins in a live project | `[GUI-REQUIRED]` | Plugin state lives in `OCuA`/`UCuA`/`GAMETSPP`/opaque AU blobs; no `.sdef`. |
| Rename or color tracks inside `.logicx` | `[GUI-REQUIRED]` | Names/colors live inside `ProjectData` (`qeSM`/`OCuA`), not `MetaData.plist`. (New staged `.patch` `data.plist` metadata is `[HEADLESS-STAGED]`.) |
| Create Mix Groups or Track Stacks (Summing/Folder) | `[GUI-REQUIRED]` | Stack hierarchy lives in undocumented `ProjectData` (including new `ktSU` chunk in 13.0). |
| Import/export `.dawproject` | `[GUI-REQUIRED]` (Unsupported) | Zero `.dawproject` handlers in Logic Pro 11, 12, or 13.0.1. |
| Save/bounce/export stems or project | `[GUI-REQUIRED]` | No CLI renderer or `.sdef`; requires live Logic Pro GUI/AX. |

## 9. Architectural Implications

1. Agents `MUST NOT` mutate `ProjectData` bytes directly on Logic Pro 13.0.1.
2. The `ProjectData` chunk walker `MUST` remain strictly read-only for diagnostics and before/after diffs.
3. Combine template cloning (`[HEADLESS-SAFE]`), SMF Type 1 / `.aupreset` / `.patch` staging (`[HEADLESS-STAGED]`), and minimal AX/CGEvent automation (`[GUI-REQUIRED]`).
4. Informational external references (not bundled): `jonkubis/LogicProFormatWriter`, `lpx-explorer`, `CraigStuntz/LogicFiles` — verify compatibility with Logic Pro 13.0.1 (`ver=199122`, `MetaData Version=4`, `ktSU`) before relying on any external parser/writer.
