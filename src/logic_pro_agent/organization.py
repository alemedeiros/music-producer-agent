"""Track naming, category prefixes, Logic Pro 96-color index map, icons, and Track Stacks."""

from __future__ import annotations

from typing import Any

from .models import ProjectPlan, StackSpec, TrackSpec

# Canonical category definitions: prefix, default color name, default icon key
CATEGORY_DEFAULTS: dict[str, dict[str, str]] = {
    "DRUMS": {"prefix": "DR", "color": "orange", "icon": "drums"},
    "PERC": {"prefix": "PC", "color": "amber", "icon": "percussion"},
    "BASS": {"prefix": "BS", "color": "blue", "icon": "bass"},
    "KEYS": {"prefix": "KY", "color": "teal", "icon": "keys"},
    "PIANO": {"prefix": "PN", "color": "cyan", "icon": "piano"},
    "SYNTH": {"prefix": "SY", "color": "purple", "icon": "synth"},
    "PAD": {"prefix": "PD", "color": "violet", "icon": "pad"},
    "LEAD": {"prefix": "LD", "color": "magenta", "icon": "lead"},
    "ARP": {"prefix": "AR", "color": "pink", "icon": "synth"},
    "GUITAR": {"prefix": "GT", "color": "green", "icon": "guitar"},
    "STRINGS": {"prefix": "ST", "color": "yellow", "icon": "strings"},
    "BRASS": {"prefix": "BR", "color": "gold", "icon": "brass"},
    "WOODWIND": {"prefix": "WW", "color": "lime", "icon": "woodwind"},
    "VOCAL": {"prefix": "VX", "color": "red", "icon": "vocal"},
    "FX": {"prefix": "FX", "color": "rose", "icon": "fx"},
    "AUDIO": {"prefix": "AU", "color": "sky", "icon": "audio"},
    "MIDI": {"prefix": "MD", "color": "indigo", "icon": "midi"},
    "BUS": {"prefix": "BU", "color": "gray", "icon": "bus"},
    "AUX": {"prefix": "AX", "color": "slate", "icon": "aux"},
    "MIX": {"prefix": "MX", "color": "charcoal", "icon": "mix"},
    # Distinct neutral swatch from BUS(gray)/AUX(slate)/MIX(charcoal)/MASTER(white)
    "REFERENCE": {"prefix": "REF", "color": "silver", "icon": "reference"},
    "MASTER": {"prefix": "MS", "color": "white", "icon": "master"},
}

# Canonical Rhythm-First console ordering covering every key in CATEGORY_DEFAULTS
CATEGORY_ORDER: tuple[str, ...] = (
    "DRUMS",
    "PERC",
    "BASS",
    "KEYS",
    "PIANO",
    "SYNTH",
    "PAD",
    "LEAD",
    "ARP",
    "GUITAR",
    "STRINGS",
    "BRASS",
    "WOODWIND",
    "VOCAL",
    "AUDIO",
    "MIDI",
    "FX",
    "BUS",
    "AUX",
    "MIX",
    "REFERENCE",
    "MASTER",
)

_CATEGORY_RANK_MAP: dict[str, int] = {cat: idx for idx, cat in enumerate(CATEGORY_ORDER)}

# Logic Pro 96-color palette (4 rows x 24 columns, indices 0..95)
# Row 0 (0..23): dark/saturated hues
# Row 1 (24..47): standard bright hues
# Row 2 (48..71): light/pastel hues
# Row 3 (72..95): muted/desaturated/neutral hues
_BASE_24_NAMES: tuple[str, ...] = (
    "crimson", "red", "coral", "burnt_orange", "orange", "amber",
    "gold", "yellow", "chartreuse", "lime", "green", "emerald",
    "mint", "teal", "cyan", "sky", "azure", "blue",
    "indigo", "violet", "purple", "plum", "magenta", "pink",
)

_BASE_24_RGB: tuple[tuple[int, int, int], ...] = (
    (190, 30, 50), (225, 45, 45), (235, 85, 60), (220, 100, 35),
    (235, 130, 35), (240, 165, 35), (235, 195, 40), (230, 220, 50),
    (180, 215, 55), (125, 205, 65), (65, 190, 75), (45, 180, 115),
    (45, 185, 155), (45, 175, 185), (50, 165, 215), (60, 140, 230),
    (65, 110, 235), (70, 80, 225), (95, 65, 215), (125, 60, 210),
    (155, 60, 200), (185, 55, 175), (215, 55, 145), (230, 75, 115),
)


def _scale_rgb(rgb: tuple[int, int, int], row: int) -> str:
    r, g, b = rgb
    if row == 0:  # darker
        nr, ng, nb = int(r * 0.65), int(g * 0.65), int(b * 0.65)
    elif row == 1:  # standard
        nr, ng, nb = r, g, b
    elif row == 2:  # lighter / pastel
        nr = int(r + (255 - r) * 0.40)
        ng = int(g + (255 - g) * 0.40)
        nb = int(b + (255 - b) * 0.40)
    else:  # desaturated / muted
        avg = (r + g + b) / 3.0
        nr = int(r * 0.45 + avg * 0.55)
        ng = int(g * 0.45 + avg * 0.55)
        nb = int(b * 0.45 + avg * 0.55)
    return f"#{max(0, min(255, nr)):02X}{max(0, min(255, ng)):02X}{max(0, min(255, nb)):02X}"


LOGIC_96_COLORS: list[dict[str, Any]] = [
    {
        "index": row * 24 + col,
        "row": row,
        "column": col,
        "hue": _BASE_24_NAMES[col],
        "shade": ("dark", "standard", "light", "muted")[row],
        "hex": _scale_rgb(_BASE_24_RGB[col], row),
    }
    for row in range(4)
    for col in range(24)
]

# Friendly color alias -> standard Logic Pro 96-color index
COLOR_NAME_TO_INDEX: dict[str, int] = {
    **{f"dark_{name}": i for i, name in enumerate(_BASE_24_NAMES)},
    **{name: 24 + i for i, name in enumerate(_BASE_24_NAMES)},
    **{f"light_{name}": 48 + i for i, name in enumerate(_BASE_24_NAMES)},
    **{f"muted_{name}": 72 + i for i, name in enumerate(_BASE_24_NAMES)},
    # Extra neutral/common aliases
    "rose": 24 + 23,
    "salmon": 48 + 2,
    "brown": 3,
    "olive": 8,
    "navy": 17,
    "turquoise": 24 + 13,
    "aqua": 24 + 14,
    "lavender": 48 + 19,
    "gray": 72 + 15,
    "grey": 72 + 15,
    "slate": 72 + 16,
    "charcoal": 16,
    "silver": 48 + 15,
    "white": 71,
}

# Logical track icon keys -> metadata (Logic Pro icon IDs vary slightly across versions;
# icon_group + label provide deterministic AX/patch metadata).
TRACK_ICON_MAP: dict[str, dict[str, Any]] = {
    "drums": {"group": "Drums", "label": "Drum Kit", "category": "DRUMS", "suggested_id": 236},
    "kick": {"group": "Drums", "label": "Kick Drum", "category": "DRUMS", "suggested_id": 237},
    "snare": {"group": "Drums", "label": "Snare Drum", "category": "DRUMS", "suggested_id": 238},
    "percussion": {"group": "Percussion", "label": "Percussion", "category": "PERC", "suggested_id": 250},
    "bass": {"group": "Bass", "label": "Electric Bass", "category": "BASS", "suggested_id": 210},
    "synth_bass": {"group": "Bass", "label": "Synth Bass", "category": "BASS", "suggested_id": 214},
    "keys": {"group": "Keyboards", "label": "Electric Piano", "category": "KEYS", "suggested_id": 180},
    "piano": {"group": "Keyboards", "label": "Grand Piano", "category": "PIANO", "suggested_id": 178},
    "organ": {"group": "Keyboards", "label": "Organ", "category": "KEYS", "suggested_id": 184},
    "synth": {"group": "Synthesizers", "label": "Synthesizer", "category": "SYNTH", "suggested_id": 190},
    "pad": {"group": "Synthesizers", "label": "Synth Pad", "category": "PAD", "suggested_id": 193},
    "lead": {"group": "Synthesizers", "label": "Synth Lead", "category": "LEAD", "suggested_id": 191},
    "guitar": {"group": "Guitars", "label": "Electric Guitar", "category": "GUITAR", "suggested_id": 220},
    "acoustic_guitar": {"group": "Guitars", "label": "Acoustic Guitar", "category": "GUITAR", "suggested_id": 221},
    "strings": {"group": "Orchestral", "label": "Strings", "category": "STRINGS", "suggested_id": 270},
    "brass": {"group": "Orchestral", "label": "Brass", "category": "BRASS", "suggested_id": 275},
    "woodwind": {"group": "Orchestral", "label": "Woodwind", "category": "WOODWIND", "suggested_id": 278},
    "vocal": {"group": "Vocals", "label": "Microphone", "category": "VOCAL", "suggested_id": 300},
    "fx": {"group": "Textures", "label": "Effects", "category": "FX", "suggested_id": 320},
    "audio": {"group": "Audio", "label": "Waveform", "category": "AUDIO", "suggested_id": 100},
    "midi": {"group": "MIDI", "label": "MIDI Port", "category": "MIDI", "suggested_id": 105},
    "bus": {"group": "Mixing", "label": "Bus", "category": "BUS", "suggested_id": 350},
    "aux": {"group": "Mixing", "label": "Aux", "category": "AUX", "suggested_id": 351},
    "mix": {"group": "Mixing", "label": "Mix", "category": "MIX", "suggested_id": 352},
    "reference": {"group": "Mixing", "label": "Reference", "category": "REFERENCE", "suggested_id": 356},
    "master": {"group": "Mixing", "label": "Output", "category": "MASTER", "suggested_id": 355},
    "folder": {"group": "Stacks", "label": "Folder Stack", "category": "BUS", "suggested_id": 360},
    "summing": {"group": "Stacks", "label": "Summing Stack", "category": "BUS", "suggested_id": 361},
}


def resolve_color_index(color: str | int | None, category: str = "SYNTH") -> dict[str, Any]:
    """Resolve a color name, hex string, or index 0..95 into a Logic 96-color entry."""
    if isinstance(color, int) and not isinstance(color, bool):
        if not (0 <= color <= 95):
            raise ValueError(f"Logic Pro color index must be in 0..95, got {color}")
        entry = dict(LOGIC_96_COLORS[color])
        entry["requested"] = color
        return entry

    if isinstance(color, str):
        key = color.strip().lower().replace("-", "_").replace(" ", "_")
        if key.isdigit():
            idx = int(key)
            if 0 <= idx <= 95:
                entry = dict(LOGIC_96_COLORS[idx])
                entry["requested"] = color
                return entry
        if key in COLOR_NAME_TO_INDEX:
            entry = dict(LOGIC_96_COLORS[COLOR_NAME_TO_INDEX[key]])
            entry["requested"] = color
            return entry
        if key.startswith("#") and len(key) == 7:
            try:
                tr, tg, tb = int(key[1:3], 16), int(key[3:5], 16), int(key[5:7], 16)
            except ValueError as exc:
                raise ValueError(f"invalid hex color: {color!r}") from exc
            best_idx = 0
            best_dist = 10**9
            for c in LOGIC_96_COLORS:
                ch = c["hex"]
                cr, cg, cb = int(ch[1:3], 16), int(ch[3:5], 16), int(ch[5:7], 16)
                d = (tr - cr) ** 2 + (tg - cg) ** 2 + (tb - cb) ** 2
                if d < best_dist:
                    best_dist = d
                    best_idx = c["index"]
            entry = dict(LOGIC_96_COLORS[best_idx])
            entry["requested"] = color
            return entry
        raise ValueError(f"unknown Logic Pro color alias: {color!r}")

    cat_info = CATEGORY_DEFAULTS.get(category.upper(), CATEGORY_DEFAULTS["SYNTH"])
    default_idx = COLOR_NAME_TO_INDEX[cat_info["color"]]
    entry = dict(LOGIC_96_COLORS[default_idx])
    entry["requested"] = None
    return entry


def resolve_icon(icon: str | int | None, category: str = "SYNTH") -> dict[str, Any]:
    """Resolve a track icon alias or numeric ID."""
    if isinstance(icon, int) and not isinstance(icon, bool):
        return {"key": f"id:{icon}", "group": "Custom", "label": f"Icon {icon}", "suggested_id": icon}
    if isinstance(icon, str):
        key = icon.strip().lower().replace("-", "_").replace(" ", "_")
        if key in TRACK_ICON_MAP:
            return {"key": key, **TRACK_ICON_MAP[key]}
        return {"key": key, "group": "Custom", "label": icon.strip(), "suggested_id": None}
    cat_info = CATEGORY_DEFAULTS.get(category.upper(), CATEGORY_DEFAULTS["SYNTH"])
    key = cat_info["icon"]
    return {"key": key, **TRACK_ICON_MAP[key]}


def category_rank(category: str) -> int:
    """Return canonical Rhythm-First sort rank for a category (case-insensitive)."""
    return _CATEGORY_RANK_MAP.get(category.strip().upper(), len(CATEGORY_ORDER))


def format_track_name(track: TrackSpec, *, include_prefix: bool = True, max_length: int = 48) -> str:
    """Format canonical track name with optional category prefix."""
    clean = " ".join(track.name.strip().split())
    if not include_prefix:
        return clean[:max_length]
    cat_info = CATEGORY_DEFAULTS.get(track.category.upper())
    prefix = cat_info["prefix"] if cat_info else track.category[:2].upper()
    prefix_token = f"[{prefix}] "
    if clean.upper().startswith(prefix_token):
        return clean[:max_length]
    return f"{prefix_token}{clean}"[:max_length]


def validate_organization(plan: ProjectPlan) -> list[str]:
    """Validate naming, colors, categories, and Track Stack membership invariants."""
    errors: list[str] = []
    track_ids = {t.id for t in plan.tracks}
    track_index = {t.id: i for i, t in enumerate(plan.tracks)}
    assigned_stack: dict[str, str] = {}

    for t in plan.tracks:
        try:
            resolve_color_index(t.color, t.category)
        except ValueError as exc:
            errors.append(f"track {t.id!r}: {exc}")

    for s in plan.stacks:
        if s.kind not in ("summing", "folder"):
            errors.append(f"stack {s.name!r}: invalid kind {s.kind!r}")
        try:
            resolve_color_index(s.color, s.category or "BUS")
        except ValueError as exc:
            errors.append(f"stack {s.name!r}: {exc}")
        indices: list[int] = []
        for tid in s.track_ids:
            if tid not in track_ids:
                errors.append(f"stack {s.name!r}: unknown track_id {tid!r}")
                continue
            if tid in assigned_stack:
                errors.append(
                    f"track {tid!r} assigned to multiple stacks: {assigned_stack[tid]!r} and {s.name!r}"
                )
            assigned_stack[tid] = s.name
            indices.append(track_index[tid])
        if len(indices) > 1:
            sorted_idx = sorted(indices)
            if sorted_idx != list(range(sorted_idx[0], sorted_idx[-1] + 1)):
                errors.append(
                    f"stack {s.name!r}: member tracks should be contiguous in track order for Logic Pro AX stacking"
                )
    return errors


def organization_warnings(plan: ProjectPlan) -> list[str]:
    """Return non-fatal organization diagnostics (e.g., hybrid summing Track Stacks)."""
    warnings: list[str] = []
    track_by_id = {t.id: t for t in plan.tracks}
    for s in plan.stacks:
        if s.kind != "summing":
            continue
        members = [track_by_id[tid] for tid in s.track_ids if tid in track_by_id]
        audio_ids = [t.id for t in members if t.kind == "audio"]
        midi_ids = [t.id for t in members if t.kind in ("software_instrument", "external_midi")]
        if audio_ids and midi_ids:
            warnings.append(
                f"stack {s.name!r}: summing stack mixes audio tracks ({audio_ids}) with "
                f"software_instrument/external_midi tracks ({midi_ids}); consider a folder stack "
                f"or separate summing buses to avoid routing/monitoring conflicts"
            )
    return warnings


def build_organization_manifest(plan: ProjectPlan, *, include_prefix: bool = True) -> dict[str, Any]:
    """Build deterministic organization.json payload for staging and AX automation."""
    errors = validate_organization(plan)
    warnings = organization_warnings(plan)
    tracks_out: list[dict[str, Any]] = []
    for idx, t in enumerate(plan.tracks):
        color_info = resolve_color_index(t.color, t.category)
        icon_info = resolve_icon(t.icon, t.category)
        tracks_out.append(
            {
                "order": idx,
                "id": t.id,
                "name": t.name,
                "formatted_name": format_track_name(t, include_prefix=include_prefix),
                "category": t.category,
                "kind": t.kind,
                "midi_channel": t.midi_channel,
                "color": color_info,
                "icon": icon_info,
            }
        )

    stacks_out: list[dict[str, Any]] = []
    for s in plan.stacks:
        stacks_out.append(_stack_entry(s))

    return {
        "schema_version": 1,
        "project_name": plan.project_name,
        "classification": "[GUI-REQUIRED]",
        "palette_size": len(LOGIC_96_COLORS),
        "tracks": tracks_out,
        "stacks": stacks_out,
        "validation_errors": errors,
        "validation_warnings": warnings,
    }


def _stack_entry(stack: StackSpec) -> dict[str, Any]:
    cat = stack.category or "BUS"
    color_info = resolve_color_index(stack.color, cat)
    icon_info = resolve_icon("summing" if stack.kind == "summing" else "folder", cat)
    return {
        "name": stack.name,
        "kind": stack.kind,
        "category": cat,
        "color": color_info,
        "icon": icon_info,
        "track_ids": list(stack.track_ids),
        "logic_menu_command": (
            "GMT_017_CreateTrackStack"
        ),
        "direct_key_command_id": (
            "KCE_382_CreateSumStack" if stack.kind == "summing" else "KCE_381_CreateFoldStack"
        ),
    }
