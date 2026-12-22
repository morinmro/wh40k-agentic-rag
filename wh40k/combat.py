"""Deterministic attack calculator for Warhammer 40,000 11th edition.

Resolves the attack sequence exactly as written in the Core Rules (05.01-05.04, 06.02, 13.08, 19.02, 24.xx)
by Monte-Carlo simulation with a fixed seed, so the same question always gives the same numbers:

  hit roll    unmodified 1 fails, unmodified 6 (or crit_hit_on) is a critical hit, else roll+mods >= BS/WS;
              cover worsens BS by 1 (13.08); [HEAVY] +1 if stationary; [TORRENT] auto-hits;
              [INDIRECT FIRE] gives cover, forbids hit re-rolls, unmodified 1-5 fail (1-3 if stationary)
  wound roll  unmodified 1 fails, unmodified 6 (or [ANTI-X Y+]) is a critical wound, else vs S/T table;
              [LETHAL HITS] crits auto-wound; [SUSTAINED HITS X] crits add X hits; [TWIN-LINKED] re-rolls;
              [LANCE] +1 after charging; attached units use the highest bodyguard T (19.02)
  save roll   unmodified 1 inflicts damage; >= InSv fails; roll + AP >= Sv fails; saves resolved lowest first
  damage      allocated to the current allocation group, wounded models first, characters last;
              excess damage on a model is lost; Feel No Pain per wound; [DEVASTATING WOUNDS] crits become
              mortal wounds (= D, with Damage modifiers, min 1) after normal damage, max one model per critical wound
  loadout     by default each model fires every ranged weapon it carries (a pistol only if it has no other gun,
              24.07) and fights with one melee weapon (its best against the target) plus [EXTRA ATTACKS] weapons
  attacks     random A rolled per weapon; [BLAST]/[CLEAVE] add per 5 target models; [RAPID FIRE]/[MELTA] at half range

The attacker's and target's own datasheet abilities are interpreted by abilities.py and applied when every
condition can be checked from the stated situation; conditional ones are reported and can be forced with
`use_abilities`. Stratagems, detachment rules and auras from other units must be passed as modifiers.
"""
from __future__ import annotations

import difflib
import random
import re
from collections import Counter
from dataclasses import dataclass, field

from . import abilities as ab
from . import stats
from .text import normalize_name

DEFAULT_TRIALS = 10000
SEED = 40000

# ------------------------------------------------------------------ dice


@dataclass(frozen=True)
class Dice:
    n: int = 0       # number of dice
    sides: int = 6
    bonus: int = 0

    @staticmethod
    def parse(expr) -> "Dice":
        s = str(expr).strip().upper().replace(" ", "")
        if s in ("", "-", "N/A"):
            return Dice(0, 6, 0)
        m = re.fullmatch(r"(\d*)D(\d+)(?:\+(\d+))?", s)
        if m:
            return Dice(int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 0))
        m = re.fullmatch(r"-?\d+", s)
        if m:
            return Dice(0, 6, int(s))
        raise ValueError(f"Cannot parse dice expression '{expr}'")

    def roll(self, rng: random.Random) -> int:
        return sum(rng.randint(1, self.sides) for _ in range(self.n)) + self.bonus

    @property
    def mean(self) -> float:
        return self.n * (self.sides + 1) / 2 + self.bonus

    def __str__(self):
        if not self.n:
            return str(self.bonus)
        return f"{self.n if self.n > 1 else ''}D{self.sides}" + (f"+{self.bonus}" if self.bonus else "")


# ------------------------------------------------------------------ weapon abilities


@dataclass
class Ability:
    name: str                    # e.g. "sustained hits", "anti", "blast"
    value: str = ""              # e.g. "1", "D3", "4+"
    anti_keyword: str = ""       # for anti-X
    condition: str = ""          # e.g. "non-monster/vehicle" (ability only applies vs matching targets)

    def __str__(self):
        base = f"anti-{self.anti_keyword} {self.value}" if self.name == "anti" else f"{self.name} {self.value}".strip()
        return base.upper() + (f": {self.condition.upper()}" if self.condition else "")


def _keyword_match(spec: str, keywords: set[str]) -> bool:
    """'monster/vehicle' -> has any; 'non-monster/vehicle' -> has none."""
    spec = spec.strip().lower()
    negate = spec.startswith("non-")
    if negate:
        spec = spec[4:]
    hit = any(k.strip() in keywords for k in spec.split("/"))
    return not hit if negate else hit


def parse_abilities(text: str) -> list[Ability]:
    out = []
    for raw in re.split(r",\s*", text or ""):
        t = raw.strip().lower().replace("‑", "-")
        if not t:
            continue
        cond = ""
        if ":" in t:
            t, cond = (p.strip() for p in t.split(":", 1))
        m = re.fullmatch(r"anti-(.+?)\s+(\d)\+", t)
        if m:
            out.append(Ability("anti", m.group(2) + "+", m.group(1), cond))
            continue
        m = re.fullmatch(r"([a-z' -]+?)\s+(d?\d+(?:\+\d+)?\+?)", t)
        if m and m.group(1) in ("sustained hits", "rapid fire", "melta", "blast", "cleave"):
            out.append(Ability(m.group(1), m.group(2), "", cond))
        else:
            out.append(Ability(t, "", "", cond))
    return out


# ------------------------------------------------------------------ profiles


@dataclass
class Weapon:
    name: str
    kind: str                  # "Ranged" | "Melee"
    range_in: int | None
    attacks: Dice
    skill: int | None          # BS/WS (None for torrent / no skill)
    strength: int
    ap: int
    damage: Dice
    abilities: list[Ability]
    count: int = 1

    def has(self, name: str, target_kw: set[str]) -> Ability | None:
        for a in self.abilities:
            if a.name == name and (not a.condition or _keyword_match(a.condition, target_kw)):
                return a
        return None

    def anti_threshold(self, target_kw: set[str]) -> int:
        best = 7
        for a in self.abilities:
            if a.name == "anti" and _keyword_match(a.anti_keyword, target_kw) \
                    and (not a.condition or _keyword_match(a.condition, target_kw)):
                best = min(best, int(a.value.rstrip("+")))
        return best

    def profile_str(self) -> str:
        sk = f"{self.skill}+" if self.skill else "N/A"
        rng = f'{self.range_in}"' if self.range_in else "Melee"
        abil = f" [{', '.join(str(a) for a in self.abilities)}]" if self.abilities else ""
        return f"{self.name}: range {rng}, A {self.attacks}, {('BS' if self.kind == 'Ranged' else 'WS')} {sk}, " \
               f"S {self.strength}, AP {self.ap}, D {self.damage}{abil}"


@dataclass
class ModelGroup:
    name: str
    count: int
    toughness: int
    wounds: int
    save: int
    invuln: int | None
    fnp: int | None
    is_character: bool
    is_bodyguard: bool = True


@dataclass
class Target:
    name: str
    groups: list[ModelGroup]
    keywords: set[str]
    abilities: list[tuple[str, str, str, bool]] = field(default_factory=list)   # (name, text, type, from leader)
    unit_keywords: set[str] = field(default_factory=set)   # the led unit's own keywords (empty: same as keywords)

    @property
    def models(self) -> int:
        return sum(g.count for g in self.groups)

    @property
    def toughness(self) -> int:
        """19.02: use the highest T among bodyguard models (or leaders if only they remain)."""
        body = [g.toughness for g in self.groups if g.is_bodyguard]
        return max(body or [g.toughness for g in self.groups])


def _int(v, default=None):
    try:
        return int(str(v).replace("+", "").replace('"', "").strip())
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------ loading from the database


def _datasheet(name: str, faction: str | None):
    best, _ = stats._resolve_unit(name, faction)
    if not best:
        raise LookupError(f"No unit matching '{name}'" + (f" in faction '{faction}'" if faction else ""))
    return best


def _composition(did: str) -> list[tuple[str, int, int]]:
    """[(model name, min, max)] from the unit composition text."""
    part_re = re.compile(r"\s*(\d+)(?:\s*-\s*(\d+))?\s+(.+?)(?:\s+models?)?\s*(?:[–:(].*)?$", re.I)

    def parse(option: str) -> list[tuple[str, int, int]]:
        # "1 Death Korps Watchmaster and 9 Death Korps Troopers" -> two parts
        parts = []
        for piece in re.split(r"\s+and\s+(?=\d)", option.strip()):
            m = part_re.match(piece)
            if m:
                lo = int(m.group(1))
                parts.append((m.group(3).strip(), lo, int(m.group(2) or lo)))
        return parts

    # Alternative unit sizes appear as separate rows with an "OR" row between them, e.g.
    # "1 Death Korps Watchmaster and 9 Death Korps Troopers" / "OR" / "2 ... and 18 ...":
    # minimums come from the first option, maximums from the last.
    options: list[list[tuple[str, int, int]]] = [[]]
    for r in stats._rows("SELECT description FROM datasheets_unit_composition WHERE datasheet_id = ? "
                         "ORDER BY CAST(line AS INT)", (did,)):
        first = r["description"].split("\n")[0].strip()
        if re.fullmatch(r"(?i)or", first.strip(" ;")):
            options.append([])
            continue
        options[-1] += parse(first)
    options = [o for o in options if o] or [[]]

    def key(n):  # "Death Korps Watchmasters" in the larger option == "Death Korps Watchmaster"
        return re.sub(r"s$", "", n.strip().lower())
    big = {key(n): hi for n, lo, hi in options[-1]}
    return [(name, lo, max(hi, big.get(key(name), hi))) for name, lo, hi in options[0]]


def unit_sizes(did: str) -> list[tuple[int, int]]:
    """Legal unit sizes as (min, max) ranges, one per unit-composition option, e.g. [(10, 10), (20, 20)] for
    "1 Watchmaster and 9 Troopers OR 2 Watchmasters and 18 Troopers", [(5, 10)] for "1 Sergeant, 4-9 Intercessors"."""
    part_re = re.compile(r"\s*(\d+)(?:\s*-\s*(\d+))?\s+(.+?)(?:\s+models?)?\s*(?:[–:(].*)?$", re.I)
    options: list[list[int]] = [[0, 0]]
    for r in stats._rows("SELECT description FROM datasheets_unit_composition WHERE datasheet_id = ? "
                         "ORDER BY CAST(line AS INT)", (did,)):
        first = r["description"].split("\n")[0].strip()
        if re.fullmatch(r"(?i)or", first.strip(" ;")):
            options.append([0, 0])
            continue
        for piece in re.split(r"\s+and\s+(?=\d)", first):
            m = part_re.match(piece)
            if m:
                lo = int(m.group(1))
                options[-1][0] += lo
                options[-1][1] += int(m.group(2) or lo)
    sizes = sorted({(lo, max(lo, hi)) for lo, hi in options if hi})
    return sizes or [(1, 1)]


def capped_size(sizes: list[tuple[int, int]], n: int) -> int:
    """n limited to 1..full strength. Any count below the largest unit size is allowed: a unit that has taken
    casualties can have fewer models than its smallest starting size (e.g. 4 of a 10-model squad left)."""
    return max(1, min(n, max(hi for _, hi in sizes))) if sizes else max(1, n)


def starting_size(sizes: list[tuple[int, int]], n: int) -> int:
    """The smallest full-strength size a unit with n models left could have started at (e.g. 15 Krieg -> 20).
    Wargear limits ("for every 10 models ...") depend on the starting size, not on casualties."""
    for lo, hi in sorted(sizes):
        if n <= hi:
            return max(n, lo)
    return n


def sizes_text(sizes: list[tuple[int, int]]) -> str:
    """'10-20 models', '10 or 20 models', '1 model'."""
    parts = [f"{lo}–{hi}" if hi != lo else str(lo) for lo, hi in sizes]
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]
    return f"{text} model{'' if text == '1' else 's'}"


def _counts_for(did: str, total: int | None) -> tuple[dict[str, int], int]:
    """Distribute `total` models over the composition lines (extra models go to the largest range)."""
    comp = _composition(did)
    if not comp:
        return {}, total or 1
    counts = {n: lo for n, lo, hi in comp}
    size = sum(counts.values())
    if total and total > size:
        flexible = sorted(comp, key=lambda c: c[2] - c[1], reverse=True)
        extra = total - size
        for n, lo, hi in flexible:
            add = min(extra, hi - lo)
            counts[n] += add
            extra -= add
        counts[flexible[0][0]] += extra  # beyond max: still honour the requested size
    elif total and total < size:
        # Fewer models than the minimum (e.g. after casualties): remove from the largest line first.
        short = size - total
        for n in sorted(counts, key=lambda k: -counts[k]):
            take = min(short, counts[n] - (1 if counts[n] > 1 else 0))
            counts[n] -= take
            short -= take
    return counts, sum(counts.values())


def _match(name: str, options: list[str]) -> str | None:
    n = normalize_name(name)
    norm = {normalize_name(o): o for o in options}
    if n in norm:
        return norm[n]
    for o_n, o in norm.items():
        if re.sub(r"s\b", "", o_n) == re.sub(r"s\b", "", n):
            return o
    close = difflib.get_close_matches(n, list(norm), n=1, cutoff=0.6)
    return norm[close[0]] if close else None


def load_target(name: str, faction: str | None = None, models: int | None = None,
                leader: str | None = None, leader_faction: str | None = None,
                fnp: int | None = None, invuln: int | None = None) -> Target:
    unit = _datasheet(name, faction)
    groups, kws, abil = _groups_for(unit["id"], models, bodyguard=True)
    unit_kws = set(kws)
    title = unit["name"]
    if leader:
        lu = _datasheet(leader, leader_faction or faction)
        lg, lk, la = _groups_for(lu["id"], None, bodyguard=False)
        for g in lg:
            g.is_character = True
        groups += lg
        kws |= lk
        abil += la
        title = f"{unit['name']} led by {lu['name']}"
    # An extra Feel No Pain or invulnerable save (e.g. from a stratagem) only counts if it is better than what the
    # model already has.
    for g in groups:
        if fnp is not None and (g.fnp is None or fnp < g.fnp):
            g.fnp = fnp
        if invuln is not None and (g.invuln is None or invuln < g.invuln):
            g.invuln = invuln
    return Target(title, groups, kws, abil, unit_kws)


def _groups_for(did: str, models: int | None, bodyguard: bool):
    profiles = stats._rows("SELECT * FROM datasheets_models WHERE datasheet_id = ? ORDER BY CAST(line AS INT)", (did,))
    kw_rows = stats._rows("SELECT keyword, model FROM datasheets_keywords WHERE datasheet_id = ?", (did,))
    kws = {r["keyword"].lower() for r in kw_rows}
    unit_char = any(r["keyword"].lower() == "character" and not r["model"] for r in kw_rows)
    char_models = {normalize_name(r["model"]) for r in kw_rows if r["keyword"].lower() == "character" and r["model"]}
    abil_rows = stats._rows("SELECT ability, parameter, description, type FROM unit_abilities WHERE datasheet_id = ?",
                            (did,))
    fnp = None
    for a in abil_rows:
        if (a["ability"] or "").lower() == "feel no pain":
            fnp = _int(a["parameter"])
    # (name, text, type, comes from an attached leader)
    abilities = [(a["ability"] or "", a["description"] or "", a["type"] or "", not bodyguard) for a in abil_rows]

    counts, _ = _counts_for(did, models)
    names = [p["name"] for p in profiles]
    per_profile: Counter = Counter()
    for comp_name, n in counts.items():
        per_profile[_match(comp_name, names) or names[0]] += n
    if not per_profile:
        per_profile[names[0]] = models or 1

    groups = []
    for p in profiles:
        n = per_profile.get(p["name"], 0)
        if not n:
            continue
        groups.append(ModelGroup(
            name=p["name"], count=n, toughness=_int(p["T"], 1), wounds=_int(p["W"], 1), save=_int(p["Sv"], 7),
            invuln=_int(p["inv_sv"]), fnp=fnp,
            is_character=unit_char or normalize_name(p["name"]) in char_models, is_bodyguard=bodyguard))
    # Defender's allocation order (05.03): non-CHARACTER groups first; we put the largest group first.
    groups.sort(key=lambda g: (g.is_character, -g.count))
    return groups, kws, abilities


def _weapon_rows(did: str):
    return stats._rows("SELECT * FROM datasheets_wargear WHERE datasheet_id = ? ORDER BY CAST(line AS INT), "
                       "CAST(line_in_wargear AS INT)", (did,))


def _to_weapon(r, count=1) -> Weapon:
    rng = _int(r["range"])
    return Weapon(name=r["name"], kind=r["type"], range_in=rng, attacks=Dice.parse(r["A"]),
                  skill=_int(r["BS_WS"]), strength=_int(r["S"], 0), ap=_int(r["AP"], 0),
                  damage=Dice.parse(r["D"]), abilities=parse_abilities(r["description"]), count=count)


_LOADOUT_RE = re.compile(r"(Every model|This model|Every ([^.\n:]+?)|The ([^.\n:]+?)) (?:is|are) equipped with:\s*([^\n]+)",
                         re.I)


def _loadout_parts(did: str, counts: dict[str, int], total: int) -> list[tuple[str, int, Counter]]:
    """The datasheet's loadout per model type: [(type, models of that type, {weapon base name: how many each of
    those models carries})]. "Every model" / "This model" lines go to every type."""
    d = stats._rows("SELECT loadout FROM datasheets WHERE id = ?", (did,))[0]
    parts: dict[str, list] = {name: [n, Counter()] for name, n in counts.items() if n} or {"": [total, Counter()]}
    for m in _LOADOUT_RE.finditer(d["loadout"] or ""):
        who, items = m.group(1), m.group(4)
        if who.lower() in ("every model", "this model") or not counts:
            types = list(parts)
        else:
            name = m.group(2) or m.group(3)
            key = _match(name, list(counts))
            if key and key in parts:
                types = [key]
            elif m.group(2):            # "Every X" naming no model type we know: every model
                types = list(parts)
            else:                       # "The X": one model of its own
                parts.setdefault(name, [1, Counter()])
                types = [name]
        carried: Counter = Counter()
        for item in items.rstrip(". ").split(";"):
            item = item.strip().rstrip(".")
            if not item:
                continue
            im = re.match(r"(\d+)\s+(.+)", item)
            qty, wname = (int(im.group(1)), im.group(2)) if im else (1, item)
            carried[normalize_name(wname)] += qty
        for t in types:
            parts[t][1].update(carried)
    return [(name, n, carried) for name, (n, carried) in parts.items()]


def _default_loadout(did: str, counts: dict[str, int], total: int) -> Counter:
    """Weapon base names -> how many are carried, from the datasheet's loadout text."""
    carried: Counter = Counter()
    for _, n, weapons in _loadout_parts(did, counts, total):
        for w, qty in weapons.items():
            carried[w] += qty * n
    return carried


def _has_ability(rows, *names: str) -> bool:
    return any(a.name in names for r in rows for a in parse_abilities(r["description"]))


def _default_firing(did: str, counts: dict[str, int], total: int, kind: str, by_base: dict[str, list],
                    monster_or_vehicle: bool, score) -> tuple[Counter, list[str]]:
    """How many of each weapon (by_base key) fire by default, and notes on what was left out.

    Shooting: every ranged weapon carried, except that a model with a close-quarters/pistol weapon and another
    gun fires the other gun (24.07; MONSTER/VEHICLE models fire both). Fight: each model fights with one melee
    weapon - its best by `score(key)` - plus any [EXTRA ATTACKS] weapons it carries."""
    def key_of(base):
        key = base if base in by_base else _match(base, list(by_base))
        return key if key and any(r["type"] == kind for r in by_base[key]) else None

    fire: Counter = Counter()
    skipped_pistols, spare_melee = set(), set()
    for _, n, carried in _loadout_parts(did, counts, total):
        own = [(k, q) for k, q in ((key_of(b), q) for b, q in carried.items()) if k]
        if kind == "Ranged":
            if not monster_or_vehicle and any(not _has_ability(by_base[k], "close-quarters", "pistol") for k, _ in own):
                skipped_pistols |= {k for k, _ in own if _has_ability(by_base[k], "close-quarters", "pistol")}
                own = [(k, q) for k, q in own if not _has_ability(by_base[k], "close-quarters", "pistol")]
            for k, q in own:
                fire[k] += n * q
        else:
            main = [k for k, _ in own if not _has_ability(by_base[k], "extra attacks")]
            for k, q in own:
                if k not in main:
                    fire[k] += n * q
            if main:
                best = max(main, key=score)
                fire[best] += n
                spare_melee |= set(main) - {best}
    notes = []
    if skipped_pistols - set(fire):
        notes.append("Close-quarters/pistol weapons not fired by models that have another ranged weapon (24.07).")
    if spare_melee - set(fire):
        notes.append("Each model fights with one melee weapon (its best here); not used: "
                     + ", ".join(sorted(spare_melee - set(fire))) + ".")
    elif spare_melee:
        notes.append("Each model fights with one melee weapon (its best here).")
    return fire, notes


# What a melee weapon is ranked against when there is no target yet (the GUI's default loadout).
_REFERENCE_TARGET = None


def _reference_target() -> "Target":
    global _REFERENCE_TARGET
    if _REFERENCE_TARGET is None:
        _REFERENCE_TARGET = Target("reference", [ModelGroup("reference", 10, 4, 2, 3, None, None, False)],
                                   {"infantry"})
    return _REFERENCE_TARGET


def _profile_score(rows, kind: str, target: "Target", sit: "Situation") -> float:
    return max((_quick_expectation(_to_weapon(r), target, sit) for r in rows if r["type"] == kind), default=0.0)


def _base(name: str) -> str:
    return normalize_name(re.split(r"\s+[–-]\s+", name)[0])


def select_weapons(attacker: str, faction: str | None, models: int | None, sit: "Situation",
                   weapons: list[str] | None, target: Target) -> tuple[str, int, list[Weapon], list[str]]:
    target_kw = target.keywords
    unit = _datasheet(attacker, faction)
    did = unit["id"]
    counts, total = _counts_for(did, models)
    rows = _weapon_rows(did)
    kind = "Melee" if sit.phase == "fight" else "Ranged"
    notes = []
    carried = _default_loadout(did, counts, total)
    attacker_kw = {r["keyword"].lower() for r in stats._rows(
        "SELECT keyword FROM datasheets_keywords WHERE datasheet_id = ?", (did,))}

    by_base: dict[str, list] = {}
    for r in rows:
        by_base.setdefault(_base(r["name"]), []).append(r)

    chosen: list[tuple[str, int]] = []   # (base name, count)
    if weapons is not None:      # an empty list means "fire nothing" (e.g. only the attached leader shoots)
        for spec in weapons:
            m = re.match(r"\s*(\d+)\s*x?\s+(.+)", spec)
            qty, wname = (int(m.group(1)), m.group(2)) if m else (None, spec)
            key = _match(wname, list(by_base)) or _match(_base(wname), list(by_base))
            if not key:
                # maybe the full profile name was given ("bolt rifle - saturation")
                full = _match(wname, [r["name"] for r in rows])
                if full:
                    r = next(r for r in rows if r["name"] == full)
                    chosen.append(("=" + full, qty or carried.get(_base(full), 1) or 1))
                    continue
                notes.append(f"Weapon '{wname}' not found on {unit['name']}; ignored. "
                             f"Available: {', '.join(sorted({r['name'] for r in rows}))}")
                continue
            chosen.append((key, qty or carried.get(key, 0) or 1))
    else:
        fire, fire_notes = _default_firing(did, counts, total, kind, by_base, bool({"monster", "vehicle"} & attacker_kw),
                                           lambda k: _profile_score(by_base[k], kind, target, sit))
        chosen = [(k, n) for k, n in fire.items() if n]
        notes += fire_notes
        notes.append("Weapons: default loadout from the datasheet (pass `weapons` to change).")

    result: list[Weapon] = []
    for key, n in chosen:
        if key.startswith("="):
            r = next(r for r in rows if r["name"] == key[1:])
            result.append(_to_weapon(r, n))
            continue
        profiles = [r for r in by_base[key] if r["type"] == kind] or by_base[key]
        if len(profiles) > 1:
            # Pick the profile with the best expected damage against this target (what a player would do).
            ws = [_to_weapon(r, n) for r in profiles]
            best = max(ws, key=lambda w: _quick_expectation(w, target, sit))
            notes.append(f"{best.name.split(' - ')[0]}: chose profile '{best.name}' "
                         f"(alternatives: {', '.join(w.name for w in ws if w is not best)}).")
            result.append(best)
        else:
            result.append(_to_weapon(profiles[0], n))
    if sit.distance is not None and kind == "Ranged":
        out_of_range = [w for w in result if w.range_in is not None and w.range_in < sit.distance]
        if out_of_range:
            notes.append(f"Out of range at {sit.distance}\" and not fired: " + ", ".join(w.name for w in out_of_range))
            result = [w for w in result if w not in out_of_range]
    return unit["name"], total, result, notes


def unit_options(name: str, faction: str | None = None, models: int | None = None) -> dict:
    """What a form needs to set up an attack with this unit: model-count range, weapons (with default-loadout
    counts for a unit of `models` models, default the minimum size) and the units that can lead it. Weapon names
    are base names (profiles like "Bolt Rifle - Saturation" are chosen by the calculator)."""
    unit = _datasheet(name, faction)
    did = unit["id"]
    comp = _composition(did)
    lo = sum(c[1] for c in comp) or 1
    hi = sum(c[2] for c in comp) or lo
    sizes = unit_sizes(did)
    size = capped_size(sizes, models) if models else lo
    counts, total = _counts_for(did, size)
    carried = _default_loadout(did, counts, total)
    kws = {r["keyword"].lower() for r in stats._rows("SELECT keyword FROM datasheets_keywords WHERE datasheet_id = ?",
                                                     (did,))}
    rows = _weapon_rows(did)
    by_base: dict[str, list] = {}
    for r in rows:
        by_base.setdefault(_base(r["name"]), []).append(r)
    # What fires by default (pistols per model, one melee weapon per model). There's no target yet, so melee
    # weapons are ranked against a reference infantry unit (T4, Sv3+, W2).
    ref = _reference_target()
    firing = {}
    for kind, phase in (("Ranged", "shooting"), ("Melee", "fight")):
        firing[kind], _ = _default_firing(did, counts, total, kind, by_base, bool({"monster", "vehicle"} & kws),
                                          lambda k, kind=kind, phase=phase:
                                          _profile_score(by_base[k], kind, ref, Situation(phase=phase)))
    weapons = {"Ranged": {}, "Melee": {}}
    for r in rows:
        display = re.split(r"\s+[–-]\s+", r["name"])[0].strip()
        key = _base(r["name"])
        kind = r["type"] if r["type"] in weapons else "Ranged"
        if key not in weapons[kind]:
            # exact name match only (fuzzy matching confused e.g. "bolt pistol" with "plasma pistol"); allow plurals
            sing = re.sub(r"s\b", "", key)
            n = carried.get(key, 0) or next((v for k, v in carried.items() if re.sub(r"s\b", "", k) == sing), 0)
            weapons[kind][key] = {"name": display, "default_count": n, "fire_count": firing.get(kind, {}).get(key, 0),
                                  "close_quarters": False}
        if any(a.name in ("close-quarters", "pistol") for a in parse_abilities(r["description"])):
            weapons[kind][key]["close_quarters"] = True
    leaders = sorted({r["name"] for r in stats._rows(
        "SELECT d.name FROM datasheets_leader l JOIN datasheets d ON d.id = l.leader_id WHERE l.attached_id = ?",
        (did,))})
    wargear = [r["description"] for r in stats._rows(
        "SELECT description FROM datasheets_options WHERE datasheet_id = ? ORDER BY CAST(line AS INT)", (did,))
        if r["description"]]
    return {"name": unit["name"], "faction": unit["faction"], "min_models": lo, "max_models": max(hi, lo),
            "sizes": sizes, "size": total, "model_counts": counts,
            "ranged": list(weapons["Ranged"].values()), "melee": list(weapons["Melee"].values()),
            "leaders": leaders, "monster_or_vehicle": bool({"monster", "vehicle"} & kws), "wargear": wargear}


# ------------------------------------------------------------------ wargear-limit warnings

def _wkey(name: str) -> str:
    return re.sub(r"s\b", "", normalize_name(name)).strip()


def _same_weapon(a: str, b: str) -> bool:
    """'Astartes grenade launcher' ~ 'grenade launchers'."""
    ka, kb = _wkey(a), _wkey(b)
    return bool(ka and kb) and (ka == kb or ka.endswith(" " + kb) or kb.endswith(" " + ka))


def _items(text: str) -> list[tuple[int, str]]:
    """'1 flamer and 1 close combat weapon' -> [(1, 'flamer'), (1, 'close combat weapon')]."""
    out = []
    for piece in re.split(r"\s+and\s+(?=\d)", text.strip()):
        m = re.match(r"\s*(\d+)\s+(.+?)\s*(?:\(.*|[.*]+)?\s*$", piece)
        if m:
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


def parse_wargear_option(text: str, models: int, model_counts: dict[str, int] | None = None,
                         footnotes: dict[str, str] | None = None) -> dict | None:
    """One wargear option -> {"takes": how many models can take it, "choices": [[(qty, weapon), ...], ...],
    "replaces": [weapon names], "per_choice": cap on each choice or None}. None if it isn't understood."""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines or lines[0].startswith("*"):
        return None
    head = lines[0].replace("’", "'")
    low = head.lower()
    choices = [_items(l.lstrip("-• ").strip()) for l in lines[1:] if l.startswith(("-", "•"))]
    choices = [c for c in choices if c]
    if not choices:
        m = re.search(r"\bwith\s+(\d.+)$", head, re.I)
        if not m:
            return None
        single = _items(m.group(1))
        if not single:
            return None
        choices = [single]
    if m := re.match(r"for every (\d+) models? in this unit,\s*(?:up to\s+)?(\d+)", low):
        takes = (models // int(m.group(1))) * int(m.group(2))
    elif m := re.match(r"any number of (.+?)(?: models?)? can", low):
        who = _wkey(m.group(1))
        takes = models
        for comp_name, n in (model_counts or {}).items():
            if _wkey(comp_name) == who or _wkey(comp_name).endswith(" " + who) or who.endswith(" " + _wkey(comp_name)):
                takes = n
                break
    elif m := re.match(r"up to (\d+)", low):
        takes = int(m.group(1))
    elif m := re.match(r"(\d+) ", low):
        takes = int(m.group(1))
    else:
        takes = 1                                   # "The Sergeant ...", "This model ..."
    replaces = []
    for pat in (r"have (?:their|its) (.+?) replaced with", r"'s (.+?) (?:can be|is) replaced with",
                r"replace (?:their|its) (.+?) with"):
        if m := re.search(pat, low):
            whole = m.group(1).strip()      # "knives and fists" is one weapon; "laspistol and chainsword" two
            replaces = [whole] + [w.strip() for w in re.split(r",\s*|\s+and\s+", whole) if w.strip() != whole]
            break
    per_choice = None
    if "duplicates are not allowed" in low:
        per_choice = 1
    marks = re.search(r"(\*+)", head)
    if marks and footnotes and marks.group(1) in footnotes:
        note = footnotes[marks.group(1)].lower()
        if m := re.search(r"same (?:weapon|option) more than once per unit(?: unless it contains (\d+) models)?", note):
            per_choice = 2 if m.group(1) and models >= int(m.group(1)) else 1
    return {"takes": takes, "choices": choices, "replaces": replaces, "per_choice": per_choice}


def loadout_warnings(wargear: list[str], models: int, rows: list[tuple[str, int, int]],
                     model_counts: dict[str, int] | None = None) -> list[str]:
    """Warnings (never errors) for a weapon loadout that looks outside the datasheet's wargear options.

    rows: (weapon, count to fire, default-loadout count). Only weapons above their default count are checked; a
    weapon no option seems to add, or more of one than the options allow, gets a warning. The parser is
    deliberately cautious - anything it doesn't understand is not warned about."""
    footnotes = {}
    for w in wargear:
        m = re.match(r"\s*(\*+)\s*(.+)", w, re.S)
        if m:
            footnotes[m.group(1)] = m.group(2)
    opts = [o for o in (parse_wargear_option(w, models, model_counts, footnotes) for w in wargear) if o]
    if not opts:
        return []
    extra = {w: c - d for w, c, d in rows if c > d}
    defaults = {w: d for w, c, d in rows}
    counts = {w: c for w, c, d in rows}

    def offering(weapon):
        """[(option, qty)] for options that can add this weapon."""
        out = []
        for o in opts:
            qty = max((q for ch in o["choices"] for q, n in ch if _same_weapon(n, weapon)), default=0)
            if qty:
                out.append((o, qty))
        return out

    warnings = []
    for w, add in extra.items():
        offers = offering(w)
        if not offers:
            warnings.append(f"{w}: {counts[w]} fired, but the default loadout has {defaults[w]} and none of the "
                            f"wargear options seems to add one.")
            continue
        cap = defaults[w] + sum(min(o["takes"], o["per_choice"] or o["takes"]) * q for o, q in offers)
        if counts[w] > cap:
            warnings.append(f"{w}: {counts[w]} fired, but the wargear options seem to allow at most {cap}"
                            + (f" in a unit of {models}." if models > 1 else "."))
    # Several weapons from the same option ("up to 2 ... one of the following") share its limit
    for o in opts:
        only_here = [(w, add) for w, add in extra.items()
                     if (offs := offering(w)) and all(oo is o for oo, _ in offs)]
        if len(only_here) > 1:
            qty = {w: max(q for ch in o["choices"] for q, n in ch if _same_weapon(n, w)) for w, _ in only_here}
            used = sum(-(-add // qty[w]) for w, add in only_here)
            if used > o["takes"]:
                names = ", ".join(w for w, _ in only_here)
                warnings.append(f"{names}: these come from the same wargear option, which up to {o['takes']} "
                                f"model{'s' if o['takes'] != 1 else ''} can take in a unit of {models} "
                                f"({used} used).")
    # A weapon that is swapped out can't also fire at its full default count
    for w, d in defaults.items():
        if not d:
            continue
        added = 0
        for x, add in extra.items():
            offs = offering(x)
            if offs and all(any(_same_weapon(r, w) for r in oo["replaces"]) for oo, _ in offs):
                added += -(-add // max(q for _, q in offs))
        if added and counts[w] + added > d:
            what = "replacement weapons that are" if added != 1 else "replacement weapon that is"
            warnings.append(f"{w}: {counts[w]} fired plus {added} {what} swapped for it - more than the {d} "
                            f"in the default loadout.")
    return warnings


def _quick_expectation(w: Weapon, target: Target, sit: "Situation") -> float:
    """Expected wounds inflicted by one weapon profile; used only to choose between alternative profiles
    (e.g. bolt rifle focused/saturation, plasma standard/supercharge), the way a player would."""
    r = simulate([w], target, sit, trials=400, seed=1)
    return r["mean_wounds_lost"] * (0.9 if w.has("hazardous", target.keywords) else 1)


# ------------------------------------------------------------------ simulation


@dataclass
class Situation:
    phase: str = "shooting"         # "shooting" | "fight"
    half_range: bool = False        # target within half range ([RAPID FIRE], [MELTA]) for every weapon
    distance: int | None = None     # distance to target in inches: sets half range per weapon, drops out-of-range guns
    stationary: bool = False        # attacker remained stationary / moved <=3" ([HEAVY]; indirect 1-3)
    charged: bool = False           # attacker charged this turn ([LANCE])
    cover: bool = False             # target has the benefit of cover (13.08: worsen BS by 1)
    indirect: bool = False          # shooting with [INDIRECT FIRE] at a non-visible target (10.07)
    hit_mod: int = 0                # modifier to hit rolls (e.g. +1 / -1)
    wound_mod: int = 0              # modifier to wound rolls
    save_mod: int = 0               # modifier to the target's save rolls (e.g. +1 from an ability)
    ap_mod: int = 0                 # change to AP (e.g. -1 makes AP-1 into AP-2; +1 is 'worsen AP by 1')
    damage_mod: int = 0             # change to D per attack (e.g. -1 damage reduction on the target)
    strength_mod: int = 0           # change to S (e.g. +2 from an ability)
    attacks_mod: int = 0            # change to A per weapon per model (e.g. +3 from an ability)
    reroll_hits: str = "none"       # "none" | "ones" | "failed"
    reroll_wounds: str = "none"     # "none" | "ones" | "failed"
    crit_hit_on: int = 6            # e.g. 5 if an ability makes 5+ critical hits
    lethal_hits: bool = False       # grant [LETHAL HITS] (e.g. from an ability/stratagem)
    sustained_hits: int = 0         # grant [SUSTAINED HITS X]
    devastating_wounds: bool = False
    granted: tuple = ()             # other weapon abilities given to every weapon, e.g. ("ignores cover", "anti-infantry 4+")


class _UnitState:
    """Target unit during one simulated attack.

    Damage always goes to a model that has already lost wounds if possible (05.04), so each group has at most one
    wounded model: track it as (models at full wounds, remaining wounds of the wounded model or 0).
    """
    __slots__ = ("groups", "full", "wounded", "killed")

    def __init__(self, target: Target):
        self.groups = target.groups
        self.full = [g.count for g in target.groups]
        self.wounded = [0] * len(target.groups)
        self.killed = 0

    def current(self) -> int | None:
        """05.03 allocation order: wounded non-CHARACTER group, then other non-CHARACTER groups in the declared
        order, then CHARACTER groups (wounded first)."""
        first_char = first_char_wounded = None
        for i, g in enumerate(self.groups):
            if not g.is_character:
                if self.wounded[i]:
                    return i
            elif self.wounded[i] and first_char_wounded is None:
                first_char_wounded = i
        for i, g in enumerate(self.groups):
            if not g.is_character and self.full[i]:
                return i
            if g.is_character and first_char is None and (self.full[i] or self.wounded[i]):
                first_char = i
        return first_char_wounded if first_char_wounded is not None else first_char

    def apply(self, gi: int, wounds: int, rng: random.Random) -> tuple[int, bool]:
        """Inflict `wounds` on one model of group gi (Feel No Pain per wound, excess lost).
        Returns (wounds actually lost, model destroyed)."""
        g = self.groups[gi]
        if self.wounded[gi]:
            left = self.wounded[gi]
        else:
            self.full[gi] -= 1
            left = g.wounds
        lost = 0
        for _ in range(wounds):
            if left <= 0:
                break
            if g.fnp and rng.randint(1, 6) >= g.fnp:
                continue
            left -= 1
            lost += 1
        if left <= 0:
            self.wounded[gi] = 0
            self.killed += 1
            return lost, True
        if left == g.wounds:          # every wound was ignored: model is back among the unwounded ones
            self.full[gi] += 1
            self.wounded[gi] = 0
        else:
            self.wounded[gi] = left
        return lost, False

    def wounds_lost(self) -> int:
        total = 0
        for i, g in enumerate(self.groups):
            alive_w = self.full[i] * g.wounds + self.wounded[i]
            total += g.count * g.wounds - alive_w
        return total


def with_granted(w: Weapon, sit: Situation) -> Weapon:
    """The weapon with the situation's granted abilities added (ones it already has are not repeated)."""
    if not sit.granted:
        return w
    have = {(a.name, a.anti_keyword) for a in w.abilities}
    extra = [a for a in parse_abilities(", ".join(sit.granted)) if (a.name, a.anti_keyword) not in have]
    if not extra:
        return w
    from dataclasses import replace
    return replace(w, abilities=w.abilities + extra)


def _wound_needed(s: int, t: int) -> int:
    if s >= 2 * t:
        return 2
    if s > t:
        return 3
    if s == t:
        return 4
    if 2 * s <= t:
        return 6
    return 5


def _weapon_config(w: Weapon, target: Target, sit: Situation) -> dict:
    """Pre-compute everything about a weapon that is the same for every simulated attack sequence."""
    w = with_granted(w, sit)
    kw = target.keywords
    ranged = w.kind == "Ranged"
    start_models = target.models
    half = sit.half_range or (ranged and sit.distance is not None and w.range_in is not None
                              and sit.distance <= w.range_in / 2)
    flat = sit.attacks_mod
    if (b := w.has("blast", kw)) and ranged:
        flat += (_int(b.value, 1) if b.value else 1) * (start_models // 5)
    if c := w.has("cleave", kw):
        flat += _int(c.value, 1) * (start_models // 5)
    rf = w.has("rapid fire", kw)
    melta = w.has("melta", kw)

    # Hit outcome by unmodified roll (05.01; 13.08 cover; 24.16 heavy; 10.07 indirect)
    heavy = ranged and sit.phase == "shooting" and sit.stationary and w.has("heavy", kw) is not None
    in_cover = ranged and (sit.cover or sit.indirect) and w.has("ignores cover", kw) is None
    skill = (w.skill or 7) + (1 if in_cover else 0)
    hit_mod = sit.hit_mod + (1 if heavy else 0)
    indirect_fail = (3 if sit.stationary else 5) if (sit.indirect and ranged) else 0
    hit_table = [0] * 7
    for r in range(1, 7):
        if r == 1 or r <= indirect_fail:
            hit_table[r] = 0
        elif r >= sit.crit_hit_on:
            hit_table[r] = 2
        else:
            hit_table[r] = 1 if r + hit_mod >= skill else 0
    hit_policy = "none" if sit.indirect else sit.reroll_hits   # 10.07: no hit re-rolls for indirect fire

    # Wound outcome by unmodified roll (05.02; 24.03 anti; 24.21 lance; 19.02 attached-unit T)
    need = _wound_needed(w.strength + sit.strength_mod, target.toughness)
    wmod = sit.wound_mod + (1 if (w.has("lance", kw) is not None and sit.charged) else 0)
    anti = w.anti_threshold(kw)
    wound_table = [0] * 7
    for r in range(1, 7):
        if r == 1:
            wound_table[r] = 0
        elif r >= min(anti, 6):
            wound_table[r] = 2
        else:
            wound_table[r] = 1 if r + wmod >= need else 0
    twin = w.has("twin-linked", kw) is not None
    wound_policy = "failed" if twin else sit.reroll_wounds

    # Save outcome per group by unmodified roll (05.04): True = inflicts damage
    ap = w.ap + sit.ap_mod
    save_tables = []
    for g in target.groups:
        row = [True] * 7
        for r in range(2, 7):
            saved = (g.invuln is not None and r >= g.invuln) or (r + ap + sit.save_mod >= g.save)
            row[r] = not saved
        save_tables.append(row)

    sus = w.has("sustained hits", kw)
    return {
        "flat_bonus": flat,
        "rapid": Dice.parse(rf.value) if (rf and half) else None,
        "torrent": w.has("torrent", kw) is not None,
        "hit_table": hit_table,
        "hit_reroll": _reroll_values(hit_policy, hit_table),
        "sustained": Dice.parse(sus.value) if sus else (Dice.parse(sit.sustained_hits) if sit.sustained_hits else None),
        "lethal": sit.lethal_hits or w.has("lethal hits", kw) is not None,
        "wound_table": wound_table,
        "wound_reroll": _reroll_values(wound_policy, wound_table),
        "dev": sit.devastating_wounds or w.has("devastating wounds", kw) is not None,
        "melta": _int(melta.value, 0) if (melta and half) else 0,
        "half": half,
        "damage_mod": sit.damage_mod,
        "save_tables": save_tables,
    }


def _reroll_values(policy: str, table: list[int]) -> frozenset:
    """Unmodified die values that get re-rolled: 'ones' -> {1}; 'failed' -> every value that fails."""
    if policy in (None, "", "none"):
        return frozenset()
    if policy == "ones":
        return frozenset({1})
    if policy == "failed":
        return frozenset(r for r in range(1, 7) if table[r] == 0)
    raise ValueError(f"Unknown re-roll policy '{policy}' (use none / ones / failed)")


def simulate(weapons: list[Weapon], target: Target, sit: Situation, trials: int = DEFAULT_TRIALS, seed: int = SEED,
             sits: list[Situation] | None = None):
    """`sits` optionally gives each weapon its own situation (e.g. an attached leader's weapons get the leader's
    own "this model's attacks" abilities, the bodyguard's weapons don't); default: `sit` for every weapon."""
    rng = random.Random(seed)
    start_models = target.models
    configs = [_weapon_config(w, target, s) for w, s in zip(weapons, sits or [sit] * len(weapons))]
    per_weapon = [Counter() for _ in weapons]
    killed_hist: Counter = Counter()
    wounds_hist: Counter = Counter()
    wounds_lost_total = 0
    d6 = rng.randint

    for _ in range(trials):
        unit = _UnitState(target)
        for wi, (w, cfg) in enumerate(zip(weapons, configs)):
            if unit.killed >= start_models:
                break
            st = per_weapon[wi]
            # ---- gather attack dice (04.03 / 24.05 / 24.06 / 24.30)
            n_att = 0
            for _ in range(w.count):
                # A negative Attacks modifier can't take a model's attacks below 0.
                n_att += max(0, w.attacks.roll(rng) + cfg["flat_bonus"]
                             + (cfg["rapid"].roll(rng) if cfg["rapid"] is not None else 0))
            st["attacks"] += n_att

            # ---- hit rolls (05.01): outcome table 0 fail / 1 hit / 2 critical hit per unmodified roll
            hits = auto_wounds = 0
            if cfg["torrent"]:
                hits = n_att
            else:
                table, reroll = cfg["hit_table"], cfg["hit_reroll"]
                sus = cfg["sustained"]
                for _ in range(n_att):
                    r = d6(1, 6)
                    if r in reroll:
                        r = d6(1, 6)
                    o = table[r]
                    if o == 2:
                        st["crit_hits"] += 1
                        if sus is not None:
                            hits += sus.roll(rng)
                        if cfg["lethal"]:
                            auto_wounds += 1
                            continue
                        hits += 1
                    elif o == 1:
                        hits += 1
            st["hits"] += hits + auto_wounds

            # ---- wound rolls (05.02): 0 fail / 1 wound / 2 critical wound
            wounds, mortal_packets = auto_wounds, []
            table, reroll = cfg["wound_table"], cfg["wound_reroll"]
            for _ in range(hits):
                r = d6(1, 6)
                if r in reroll:
                    r = d6(1, 6)
                o = table[r]
                if o == 2:
                    st["crit_wounds"] += 1
                    if cfg["dev"]:
                        # The mortal wounds equal the attack's D (24.10), so Damage modifiers (e.g. -1 Damage)
                        # apply to them too, never below 1.
                        mortal_packets.append(max(1, w.damage.roll(rng) + cfg["melta"] + cfg["damage_mod"]))
                        continue
                    wounds += 1
                elif o == 1:
                    wounds += 1
            st["wounds"] += wounds + len(mortal_packets)

            # ---- save rolls (05.03) and inflict damage (05.04), lowest results first
            save_tables = cfg["save_tables"]
            for r in sorted(d6(1, 6) for _ in range(wounds)):
                gi = unit.current()
                if gi is None:
                    break
                if not save_tables[gi][r]:
                    continue
                st["unsaved"] += 1
                dmg = max(1, w.damage.roll(rng) + cfg["melta"] + cfg["damage_mod"])
                lost, dead = unit.apply(gi, dmg, rng)
                st["damage"] += lost
                st["kills"] += dead

            # ---- devastating wounds -> mortal wounds (24.10, 06.02): max one model per critical wound
            for mw in mortal_packets:
                gi = unit.current()
                if gi is None:
                    break
                st["mortal"] += mw
                lost, dead = unit.apply(gi, mw, rng)
                st["damage"] += lost
                st["kills"] += dead

        killed_hist[unit.killed] += 1
        lost = unit.wounds_lost()
        wounds_lost_total += lost
        wounds_hist[lost] += 1

    total_wounds = sum(g.count * g.wounds for g in target.groups)
    return {
        "trials": trials,
        "per_weapon": [{k: v / trials for k, v in st.items()} for st in per_weapon],
        "killed_dist": {k: killed_hist[k] / trials for k in range(start_models + 1)},
        "mean_killed": sum(k * v for k, v in killed_hist.items()) / trials,
        "mean_wounds_lost": wounds_lost_total / trials,
        "wounds_lost_dist": {k: wounds_hist[k] / trials for k in range(total_wounds + 1)},
    }


def percentile(dist: dict[int, float], p: float) -> int:
    """The smallest value whose cumulative chance reaches p (0..1), in a distribution {value: chance}."""
    cum = 0.0
    for k in sorted(dist):
        cum += dist[k]
        if cum >= p - 1e-9:
            return k
    return max(dist) if dist else 0


# ------------------------------------------------------------------ report


_REROLL_RANK = {"none": 0, "ones": 1, "failed": 2}


def _name_in(name: str, names: list[str] | None) -> bool:
    n = normalize_name(name)
    return any(normalize_name(x) and (normalize_name(x) in n or n in normalize_name(x)) for x in (names or []))


_NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten".split(), start=1)}


def stated_weapon_counts(text: str, attacker: str, faction: str | None = None) -> dict[str, int]:
    """How many of the attacker's weapons `text` says there are: "3x Heavy Bolters and two lascannons" ->
    {"heavy bolter": 3, "lascannon": 2}. Empty when the numbers are per model ("each with 2 ...")."""
    try:
        rows = _weapon_rows(_datasheet(attacker, faction)["id"])
    except LookupError:
        return {}
    t = " ".join(normalize_name(re.sub(r"(?<=\d)\s*[x×](?=\s)", " ", text, flags=re.I)).split())
    if re.search(r"\b(?:each|every|per model|apiece)\b", t):
        return {}
    number = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
    counts: dict[str, int] = {}
    for key in sorted({_base(r["name"]) for r in rows}, key=len, reverse=True):    # "twin heavy bolter" first
        name = r"\s+".join(map(re.escape, re.sub(r"s\b", "", key).split()))
        name = name.replace(r"\s+", r"s?\s+") + r"s?\b"
        # "3 heavy bolter shots" is not three heavy bolters
        m = re.search(rf"\b{number}\s+{name}(?!\s+(?:shots?|hits?|attacks?|wounds?|rounds?)\b)", t)
        if m:
            counts[key] = int(m[1]) if m[1].isdigit() else _NUMBER_WORDS[m[1]]
            t = t[:m.start()] + " " + t[m.end():]
    return {k: n for k, n in counts.items() if n}


def with_stated_counts(weapons: list[str], stated: dict[str, int]) -> list[str]:
    """`weapons` with the numbers from stated_weapon_counts(): ["heavy bolter"] -> ["3 heavy bolter"]."""
    split = []
    for spec in weapons:
        m = re.match(r"\s*(\d+)\s*x?\s+(.+)", spec)
        qty, name = (int(m[1]), m[2]) if m else (None, spec)
        split.append((_match(_base(name), list(stated)) if _base(name) else None, qty, name, spec))
    out, done = [], set()
    for key, qty, name, spec in split:
        same = [(q, _wkey(n)) for k, q, n, _ in split if k == key]
        if key is None or (len({n for _, n in same}) > 1 and all(q for q, _ in same)
                           and sum(q for q, _ in same) == stated[key]):
            out.append(spec)            # not mentioned, or split correctly over the weapon's profiles
        elif key not in done:
            done.add(key)
            out.append(f"{stated[key]} {name}")
    return out


def scenario_hints(text: str) -> dict:
    """Situation flags stated in plain English ("charges", "10 inches away", "in cover", "on an objective").
    Used to fill in arguments a language model forgot; deliberately only matches unambiguous phrasing."""
    t = text.lower().replace("”", '"').replace("″", '"')
    hints: dict = {}
    if re.search(r"\bcharg(?:e|es|ed|ing)\b", t) and not re.search(r"\b(?:no|not|without|didn'?t|did not) charg", t):
        hints["charged"] = True
        if not re.search(r"\b(?:shoots?|shooting|fires?|firing)\b", t):
            hints["phase"] = "fight"
    if re.search(r"\b(?:fights?|fighting|melee|close combat)\b", t):
        hints["phase"] = "fight"
    m = re.search(r"\b(\d{1,2})\s*(?:\"|inches|inch\b|in\b)", t)
    if m:
        hints["distance"] = int(m.group(1))
    if re.search(r"\b(?:stationary|did ?n[o']?t move|has ?n[o']?t moved|have ?n[o']?t moved|has not moved|"
                 r"did not move|without moving)\b", t):
        hints["stationary"] = True
    if re.search(r"\b(?:in|has|have|with|benefit of|behind|obscured by) (?:\w+ )?cover\b", t) and \
            not re.search(r"\b(?:not|no|out of|without) (?:\w+ )?cover\b", t):
        hints["cover"] = True
    if re.search(r"\bobjective", t):
        hints["objective"] = True
    if re.search(r"\bhalf (?:of (?:its|their|the) )?(?:range|distance)\b", t) and "distance" not in hints and \
            not re.search(r"\b(?:not|outside|beyond|over|more than)\b[^.,;]{0,20}\bhalf (?:range|distance)\b", t):
        hints["half_range"] = True
    return hints


def apply_abilities(sit: Situation, tgt: Target, attacker_abilities, use: list[str] | None = None,
                    ignore: list[str] | None = None, objective: bool = False, entries: list | None = None):
    """Interpret attacker (offensive) and target (defensive) datasheet abilities and fold the applicable ones into
    the situation. Returns (new situation, report lines). If `entries` is a list, one dict per interpreted ability
    is appended to it: {side, ability, effects, status: applied|unknown|not_applicable|ignored, reason, forced}."""
    record = entries.append if entries is not None else (lambda e: None)
    from dataclasses import replace

    ctx_base = dict(phase=sit.phase, charged=sit.charged, stationary=sit.stationary, half_range=sit.half_range,
                    distance=sit.distance, target_keywords=tgt.keywords,
                    target_unit_keywords=tgt.unit_keywords or tgt.keywords)
    applied, unknown, not_applicable = [], [], []
    changes: dict = {}
    fnp_values, invuln_values, grants = [], [], []

    def take(it: ab.Interpretation, side: str):
        for e in it.effects:
            k, v = e.kind, e.value
            if k in ("reroll_hits", "reroll_wounds"):
                cur = changes.get(k, getattr(sit, k))
                if _REROLL_RANK[v] > _REROLL_RANK[cur]:
                    changes[k] = v
            elif k in ("hit_mod", "wound_mod", "attacks_mod", "strength_mod", "damage_mod", "ap_mod"):
                changes[k] = changes.get(k, getattr(sit, k)) + int(v)
            elif k == "crit_hit_on":
                changes[k] = min(changes.get(k, sit.crit_hit_on), int(v))
            elif k in ("lethal_hits", "devastating_wounds"):
                changes[k] = True
            elif k == "sustained_hits":
                changes[k] = max(changes.get(k, sit.sustained_hits), int(v))
            elif k == "fnp":
                fnp_values.append(int(v))
            elif k == "invuln":
                invuln_values.append(int(v))
            elif k == "grant":
                grants.append(str(v))
            elif k == "cover" and sit.phase == "shooting":
                changes["cover"] = True
        applied.append(f"{side} – {it.ability}: {ab.describe_effects(it.effects)}"
                       + (" (forced by use_abilities)" if it.forced else f" ({it.reason})" if it.reason else ""))

    # attacker_abilities items: (name, text, type[, leading: bool[, side label]]) - an attached leader's abilities
    # come with leading=True and side "Leader".
    sources = [(a[4] if len(a) > 4 else "Attacker", "att", a[0], a[1], a[2], a[3] if len(a) > 3 else False)
               for a in attacker_abilities] + \
              [("Target", "def", n, d, t, lead) for n, d, t, lead in tgt.abilities]
    for side, role, name, desc, typ, from_leader in sources:
        if typ == "Core" and name.lower() != "stealth":
            continue
        if typ.lower().startswith("wargear profile"):
            continue
        ctx = ab.Context(leading=from_leader, **ctx_base)
        for it in ab.interpret(name, desc, ctx, typ):
            if it.role != role:
                continue
            label = f"{side} – {it.ability}: {ab.describe_effects(it.effects)}"
            entry = {"side": side, "ability": it.ability, "effects": ab.describe_effects(it.effects),
                     "status": it.status, "reason": it.reason, "forced": False}
            if _name_in(it.ability, ignore):
                not_applicable.append(f"{label} (ignored by request)")
                entry["status"] = "ignored"
            elif it.status == "applied" or _name_in(it.ability, use):
                it.forced = it.status != "applied"
                take(it, side)
                entry.update(status="applied", forced=it.forced)
            elif objective and it.status == "unknown" and "objective" in (it.reason + it.condition_text).lower() \
                    and "player's choice" not in it.reason:
                # The scenario says the fight is around an objective: apply objective-conditioned effects.
                it.forced = True
                take(it, side)
                applied[-1] = applied[-1].replace("forced by use_abilities", "scenario mentions an objective")
                entry.update(status="applied", forced=True, reason="scenario mentions an objective")
            elif it.status == "unknown":
                unknown.append(f"{label} – {it.reason}")
            else:
                not_applicable.append(f"{label} – {it.reason}")
            record(entry)

    if grants:
        changes["granted"] = tuple(dict.fromkeys(sit.granted + tuple(grants)))
    new_sit = replace(sit, **changes)
    if fnp_values:
        best = min(fnp_values)
        for g in tgt.groups:
            if g.fnp is None or best < g.fnp:
                g.fnp = best
    if invuln_values:
        best = min(invuln_values)
        for g in tgt.groups:
            if g.invuln is None or best < g.invuln:
                g.invuln = best

    lines = []
    if applied:
        lines.append("Datasheet abilities APPLIED automatically (already included in the numbers above):")
        lines += [f"  {x}" for x in applied]
    if unknown:
        lines.append("Abilities NOT applied because they depend on something the scenario does not state "
                     "(if it applies, re-run with use_abilities=[\"<ability name>\"]):")
        lines += [f"  {x}" for x in unknown[:8]]
    if not_applicable:
        lines.append("Abilities that do not apply in this situation:")
        lines += [f"  {x}" for x in not_applicable[:8]]
    return new_sit, lines


def attack_report(attacker: str, target: str, weapons: list[str] | None = None, attacker_faction: str | None = None,
                  target_faction: str | None = None, attacker_models: int | None = None,
                  target_models: int | None = None, target_leader: str | None = None,
                  target_fnp: int | None = None, target_invuln: int | None = None,
                  use_abilities: list[str] | None = None, ignore_abilities: list[str] | None = None,
                  objective: bool = False, trials: int = DEFAULT_TRIALS, attacker_leader: str | None = None,
                  leader_weapons: list[str] | None = None, **situation) -> str:
    """The calculation as text (what the chat agent's calculate_attack tool returns)."""
    return attack_analysis(attacker, target, weapons, attacker_faction, target_faction, attacker_models,
                           target_models, target_leader, target_fnp, target_invuln, use_abilities, ignore_abilities,
                           objective, trials, attacker_leader=attacker_leader, leader_weapons=leader_weapons,
                           **situation)["report"]


_MODEL_SUBJECT = re.compile(r"this model['’]s\b|each time this model makes|equipped by this model", re.I)
# Whose attacks an effect is about - NOT conditions like "if this unit made a charge move this turn"
_UNIT_SUBJECT = re.compile(r"models? in (?:this|that) unit|(?:this|that) unit['’]s (?:ranged |melee )?attacks|"
                           r"weapons equipped by models in|while this model is leading a unit", re.I)


def _model_specific(text: str) -> bool:
    """Does an ability affect only the model that has it ("this model's melee attacks have +3 A")? Such abilities
    only apply to that model's own weapons in an attached unit (19.04); unit-wide ones apply to every model.
    Decided by whose attacks are affected, not by conditions such as "if this unit made a charge move"."""
    return bool(_MODEL_SUBJECT.search(text)) and not _UNIT_SUBJECT.search(text)


def _abilities_of(did: str) -> list[tuple[str, str, str]]:
    return [(a["ability"] or "", a["description"] or "", a["type"] or "") for a in stats._rows(
        "SELECT ability, description, type FROM unit_abilities WHERE datasheet_id = ?", (did,))]


def _ability_report_lines(entries: list[dict]) -> list[str]:
    """Report lines (same format as apply_abilities) built from merged ability entries."""
    groups = {"applied": [], "unknown": [], "not_applicable": []}
    for e in entries:
        label = f"{e['side']} – {e['ability']}: {e['effects']}"
        if e["status"] == "applied":
            groups["applied"].append(label + (f" ({e['reason']})" if e["reason"] else ""))
        elif e["status"] == "unknown":
            groups["unknown"].append(f"{label} – {e['reason']}")
        else:
            groups["not_applicable"].append(f"{label} – {e['reason'] or 'ignored by request'}")
    lines = []
    if groups["applied"]:
        lines.append("Datasheet abilities APPLIED automatically (already included in the numbers above):")
        lines += [f"  {x}" for x in groups["applied"]]
    if groups["unknown"]:
        lines.append("Abilities NOT applied because they depend on something the scenario does not state "
                     "(if it applies, re-run with use_abilities=[\"<ability name>\"]):")
        lines += [f"  {x}" for x in groups["unknown"][:8]]
    if groups["not_applicable"]:
        lines.append("Abilities that do not apply in this situation:")
        lines += [f"  {x}" for x in groups["not_applicable"][:8]]
    return lines


BREAKDOWN_TITLE = "**Breakdown (written by the calculator)**"


def _num(x: float) -> str:
    return f"{x:.2f}" if 0 < x < 1 else f"{x:.1f}".removesuffix(".0")


def _count(x: float, one: str, many: str) -> str:
    n = _num(x)
    return f"{n} {one if n == '1' else many}"


def _needs(table) -> int | None:
    """Lowest unmodified roll that succeeds."""
    return next((r for r in range(2, 7) if table[r]), None)


def _roll_lines(w: Weapon, target: Target, sit: Situation) -> tuple[str, list[str]]:
    """What one weapon needed to roll and why, and what its abilities did: read from the same tables the
    simulation uses, so the words can't disagree with the numbers."""
    cfg, kw = _weapon_config(w, target, sit), target.keywords
    ranged = w.kind == "Ranged"
    each = "each weapon" if w.count > 1 else "the weapon"
    rerolls = {"ones": ", re-rolling 1s", "failed": ", re-rolling failures"}

    if cfg["torrent"]:
        hit = "hits automatically ([TORRENT])"
    else:
        why = [f"{'BS' if ranged else 'WS'} {w.skill}+" if w.skill else "no skill value"]
        if ranged and (sit.cover or sit.indirect):
            why.append("[IGNORES COVER], so cover has no effect" if w.has("ignores cover", kw)
                       else "made 1 worse by cover")
        if sit.hit_mod:
            why.append(f"{sit.hit_mod:+d} to the roll")
        if ranged and sit.stationary and sit.phase == "shooting" and w.has("heavy", kw):
            why.append("+1 to the roll from [HEAVY]")
        if ranged and sit.indirect:
            why.append(f"indirect fire: rolls of 1-{3 if sit.stationary else 5} always miss")
        hit = f"hits on {_needs(cfg['hit_table'])}+ ({', '.join(why)})"
        if cfg["hit_reroll"]:
            hit += rerolls.get(sit.reroll_hits, "")

    why = [f"S{w.strength + sit.strength_mod} against T{target.toughness}"]
    if sit.wound_mod:
        why.append(f"{sit.wound_mod:+d} to the roll")
    if sit.charged and w.has("lance", kw):
        why.append("+1 to the roll from [LANCE]")
    anti = w.anti_threshold(kw)
    if anti < 6:
        why.append(f"[ANTI] makes {anti}+ a critical wound")
    wound = f"wounds on {_needs(cfg['wound_table'])}+ ({', '.join(why)})"
    if cfg["wound_reroll"]:
        wound += rerolls["failed"] + " ([TWIN-LINKED])" if w.has("twin-linked", kw) else rerolls[sit.reroll_wounds]

    ap = w.ap + sit.ap_mod
    saves: dict[str, list[str]] = {}
    for g, row in zip(target.groups, cfg["save_tables"]):
        need = _needs([not x for x in row])
        by_invuln = g.invuln is not None and need == g.invuln and g.invuln < g.save - ap - sit.save_mod
        why = f"{g.invuln}+ invulnerable save" if by_invuln else f"Sv {g.save}+, AP {ap}" + \
            (f", {sit.save_mod:+d} to the roll" if sit.save_mod else "")
        text = (f"the target saves on {need}+" if need else "the target gets no save") + f" ({why})"
        if g.fnp:
            text += f", then ignores each wound on {g.fnp}+ (Feel No Pain)"
        saves.setdefault(text, []).append(g.name)
    save = "; ".join(saves) if len(saves) == 1 else "; ".join(
        text.replace("the target", " and ".join(names), 1)
        .replace(" saves on ", " save on " if len(names) > 1 else " saves on ", 1)
        .replace(" gets no ", " get no " if len(names) > 1 else " gets no ", 1) for text, names in saves.items())

    does = []
    if sit.attacks_mod:
        does.append(f"{sit.attacks_mod:+d} attacks for {each}")
    if (rf := w.has("rapid fire", kw)):
        does.append(f"[RAPID FIRE {rf.value}] adds {rf.value} attacks for {each} at half range" if cfg["half"]
                    else f"[RAPID FIRE {rf.value}] adds nothing: not within half range")
    for name in ("blast", "cleave"):
        a = w.has(name, kw)
        if a and (ranged or name == "cleave"):
            n = (_int(a.value, 1) if a.value else 1) * (target.models // 5)
            does.append(f"[{str(a).upper()}] adds {n} attack{'s' if n != 1 else ''} for {each} "
                        f"({target.models} models in the target)" if n else
                        f"[{str(a).upper()}] adds nothing: fewer than 5 models in the target")
    crit = f"{sit.crit_hit_on}+" if sit.crit_hit_on < 6 else "6"
    if cfg["sustained"] is not None and not cfg["torrent"]:
        does.append(f"[SUSTAINED HITS]: each hit roll of {crit} scores {cfg['sustained']} extra")
    if cfg["lethal"] and not cfg["torrent"]:
        does.append(f"[LETHAL HITS]: each hit roll of {crit} wounds without a wound roll")
    if cfg["dev"]:
        does.append("[DEVASTATING WOUNDS]: critical wounds become mortal wounds with no save, for one model at most each")
    if (m := w.has("melta", kw)):
        does.append(f"[MELTA {m.value}] adds {m.value} damage at half range" if cfg["half"]
                    else f"[MELTA {m.value}] adds nothing: not within half range")
    if sit.damage_mod:
        does.append(f"{sit.damage_mod:+d} damage for each attack")
    return f"{hit}; {wound}; {save}", does


def breakdown(weapons: list[Weapon], sits: list[Situation], target: Target, res: dict, entries: list[dict]) -> str:
    """The result in plain English. A small language model gets this wrong when it has to explain the figures
    itself (wounds reported as kills, cover said to change the save)."""
    out = [BREAKDOWN_TITLE]
    for w, sit, pw in zip(weapons, sits, res["per_weapon"]):
        rolls, does = _roll_lines(w, target, sit)
        get = lambda k, one, many: _count(pw.get(k, 0), one, many)  # noqa: E731
        mortal = f", plus {get('mortal', 'mortal wound', 'mortal wounds')}" if pw.get("mortal") else ""
        out.append(f"- **{w.count}x {w.name}** destroys **{pw.get('kills', 0):.2f} models** on average: "
                   f"{get('attacks', 'attack', 'attacks')} → {get('hits', 'hit', 'hits')} → "
                   f"{get('wounds', 'wound', 'wounds')} → {_num(pw.get('unsaved', 0))} not saved{mortal} → "
                   f"{get('damage', 'wound lost', 'wounds lost')}.")
        out.append(f"  - Rolls: {rolls}.")
        if does:
            out.append(f"  - Weapon effects: {'; '.join(does)}.")
    dist, n = res["killed_dist"], target.models
    low, mid, high = (percentile(dist, p) for p in (0.1, 0.5, 0.9))
    if n > 1:
        out.append(f"- **Spread:** the median is {mid} model{'s' if mid != 1 else ''} destroyed, and 80% of results are "
                   f"between {low} and {high}. Chance of destroying all {n}: {dist.get(n, 0):.0%}; "
                   f"none: {dist.get(0, 0):.0%}.")
    else:
        low, mid, high = (percentile(res["wounds_lost_dist"], p) for p in (0.1, 0.5, 0.9))
        out.append(f"- **Spread:** the target loses {_num(res['mean_wounds_lost'])} of its {target.groups[0].wounds} "
                   f"wounds on average (median {mid}), and 80% of results are between {low} and {high}. "
                   f"Chance of destroying it: {dist.get(1, 0):.0%}.")
    applied = [f"{e['ability']} ({e['effects']})" for e in entries if e["status"] == "applied"]
    for kind in ("hits", "wounds"):         # re-rolling every failure replaces re-rolling 1s
        if any(f"re-roll {kind} (failed)" in a for a in applied):
            applied = [a for a in applied if not a.endswith(f"(re-roll {kind} of 1)")]
    if applied:
        out.append(f"- **Unit abilities included:** {'; '.join(dict.fromkeys(applied))}.")
    return "\n".join(out)


def headline(attacker: str, target: Target, res: dict) -> str:
    """The result in one sentence."""
    n, killed, lost = target.models, res["mean_killed"], _num(res["mean_wounds_lost"])
    p = f"{res['killed_dist'].get(n, 0):.0%}"
    wipe = f"{'an' if p[0] == '8' or p in ('11%', '18%') else 'a'} {p} chance of destroying "
    if n == 1:
        return (f"On average, {target.name} loses {lost} of its {target.groups[0].wounds} wounds to {attacker}, "
                f"with {wipe}it.")
    return (f"On average, {attacker} destroys {killed:.2f} of the {n} models in {target.name} "
            f"({lost} wounds lost), with {wipe}all of them.")


def attack_analysis(attacker: str, target: str, weapons: list[str] | None = None, attacker_faction: str | None = None,
                    target_faction: str | None = None, attacker_models: int | None = None,
                    target_models: int | None = None, target_leader: str | None = None,
                    target_fnp: int | None = None, target_invuln: int | None = None,
                    use_abilities: list[str] | None = None, ignore_abilities: list[str] | None = None,
                    objective: bool = False, trials: int = DEFAULT_TRIALS, attacker_leader: str | None = None,
                    leader_weapons: list[str] | None = None, **situation) -> dict:
    """The full calculation as structured data (for the GUI), including the text report under "report".
    "ok" is False (with "error") when nothing could be calculated.

    attacker_leader: a leader attached to the attacking unit. Its weapons (leader_weapons, default: its loadout)
    fire too. Its "while leading" / unit-wide abilities apply to every model; abilities that say "this model's"
    apply only to the model that has them (19.04)."""
    base = Situation(**{k: v for k, v in situation.items() if v is not None})
    tgt = load_target(target, target_faction, target_models, target_leader, None, target_fnp, target_invuln)
    a_unit = _datasheet(attacker, attacker_faction)
    body_abil = _abilities_of(a_unit["id"])
    entries: list[dict] = []
    leader_unit = None
    if attacker_leader:
        leader_unit = _datasheet(attacker_leader, a_unit["faction"])
        lead_abil = _abilities_of(leader_unit["id"])
        # Bodyguard weapons: all bodyguard abilities + the leader's unit-wide ones
        body_sources = body_abil + [(n, d, t, True, "Leader") for n, d, t in lead_abil if not _model_specific(d)]
        # Leader weapons: all leader abilities + the bodyguard's unit-wide ones
        lead_sources = [(n, d, t, True, "Leader") for n, d, t in lead_abil] + \
                       [(n, d, t) for n, d, t in body_abil if not _model_specific(d)]
        body_entries, lead_entries = [], []
        sit, _ = apply_abilities(base, tgt, body_sources, use_abilities, ignore_abilities, objective, body_entries)
        lead_sit, _ = apply_abilities(base, tgt, lead_sources, use_abilities, ignore_abilities, objective,
                                      lead_entries)
        seen = set()
        for e in body_entries + lead_entries:
            key = (e["side"], e["ability"], e["effects"], e["status"])
            if key not in seen:
                seen.add(key)
                entries.append(e)
        ability_lines = _ability_report_lines(entries)
    else:
        sit, ability_lines = apply_abilities(base, tgt, body_abil, use_abilities, ignore_abilities, objective,
                                             entries)
        lead_sit = sit
    att_name, att_n, ws, notes = select_weapons(attacker, attacker_faction, attacker_models, sit, weapons, tgt)
    lead_name, lead_n, lws = None, 0, []
    if leader_unit:
        lead_name, lead_n, lws, lead_notes = select_weapons(leader_unit["name"], a_unit["faction"], None, lead_sit,
                                                            leader_weapons, tgt)
        from dataclasses import replace as _replace
        lws = [_replace(w, name=f"{w.name} [{lead_name}]") for w in lws]
        notes += [f"{lead_name}: {n}" for n in lead_notes if not n.startswith("Weapons: default loadout")]
    if not ws and not lws:
        msg = f"No {'melee' if sit.phase == 'fight' else 'ranged'} weapons selected for {att_name}. " + " ".join(notes)
        return {"ok": False, "error": msg, "report": msg, "abilities": entries, "notes": notes}
    all_ws = ws + lws
    sits = [sit] * len(ws) + [lead_sit] * len(lws)
    res = simulate(all_ws, tgt, sit, trials, sits=sits)

    led = f" led by {lead_name} ({lead_n} model{'s' if lead_n != 1 else ''})" if lead_name else ""
    lines = [f"ATTACK CALCULATION – {sit.phase} phase ({res['trials']:,} simulated attack sequences, fixed seed)",
             f"Attacker: {att_name} ({att_n} model{'s' if att_n != 1 else ''}){led}"]
    ws = [with_granted(w, s) for w, s in zip(all_ws, sits)]     # profiles as fired, with granted abilities
    tg = "; ".join(f"{g.count}x {g.name} (T{g.toughness} Sv{g.save}+"
                   + (f" InSv{g.invuln}+" if g.invuln else "") + (f" FNP{g.fnp}+" if g.fnp else "")
                   + f" W{g.wounds}{', CHARACTER' if g.is_character else ''})" for g in tgt.groups)
    lines.append(f"Target: {tgt.name}, {tgt.models} models: {tg}. Wound rolls use T{tgt.toughness}.")
    lines.append("Weapons fired:")
    for w in ws:
        lines.append(f"  {w.count}x {w.profile_str()}")

    cond = []
    if sit.phase == "shooting":
        kw = tgt.keywords
        if sit.distance is not None:
            cond.append(f"target {sit.distance}\" away")
        if any(w.has("rapid fire", kw) or w.has("melta", kw) for w in ws):
            halves = [w.name for w in ws if _weapon_config(w, tgt, sit)["half"]]
            cond.append(("within half range for: " + ", ".join(halves)) if halves else "target NOT within half range")
        if any(w.has("heavy", kw) for w in ws) or sit.indirect:
            cond.append("attacker stationary" if sit.stationary else "attacker moved more than 3\"")
        ignore = [w for w in ws if w.has("ignores cover", kw)]
        if not sit.cover:
            cond.append("target NOT in cover")
        elif len(ignore) == len(ws):
            cond.append("target in cover, but every weapon has [IGNORES COVER]")
        else:
            cond.append("target HAS benefit of cover (BS worsened by 1"
                        + (", except for [IGNORES COVER] weapons)" if ignore else ")"))
        if sit.indirect:
            cond.append("indirect fire")
    if sit.charged:
        cond.append("attacker charged this turn")
    for k in ("hit_mod", "wound_mod", "save_mod", "ap_mod", "damage_mod", "strength_mod", "attacks_mod"):
        if getattr(sit, k):
            cond.append(f"{k}={getattr(sit, k):+d}")
    if sit.reroll_hits != "none":
        cond.append(f"re-roll hits: {sit.reroll_hits}")
    if sit.reroll_wounds != "none":
        cond.append(f"re-roll wounds: {sit.reroll_wounds}")
    if sit.crit_hit_on != 6:
        cond.append(f"critical hits on {sit.crit_hit_on}+")
    for k in ("lethal_hits", "devastating_wounds"):
        if getattr(sit, k):
            cond.append(f"granted {k.replace('_', ' ')}")
    if sit.sustained_hits:
        cond.append(f"granted sustained hits {sit.sustained_hits}")
    if sit.granted:
        cond.append("weapons granted " + ", ".join(f"[{g.upper()}]" for g in sit.granted))
    lines.append("Situation assumed: " + ("; ".join(cond) or "no modifiers") + ".")
    if lead_name and lead_sit != sit:
        diff = []
        for k in ("hit_mod", "wound_mod", "ap_mod", "damage_mod", "strength_mod", "attacks_mod"):
            if getattr(lead_sit, k) != getattr(sit, k):
                diff.append(f"{k}={getattr(lead_sit, k):+d}")
        for k in ("reroll_hits", "reroll_wounds", "crit_hit_on", "lethal_hits", "devastating_wounds",
                  "sustained_hits", "granted"):
            if getattr(lead_sit, k) != getattr(sit, k):
                diff.append(f"{k.replace('_', ' ')}: {getattr(lead_sit, k)}")
        line = f"{lead_name}'s own weapons instead use: " + "; ".join(diff) + "."
        lines.append(line)
        cond.append(line)
    for n in notes:
        lines.append("Note: " + n)

    lines.append("\nAverages per weapon (attacks → hits → wounds → failed saves → wounds inflicted → models destroyed):")
    for w, pw in zip(ws, res["per_weapon"]):
        extra = []
        if pw.get("crit_hits"):
            extra.append(f"{pw['crit_hits']:.2f} critical hits")
        if pw.get("crit_wounds"):
            extra.append(f"{pw['crit_wounds']:.2f} critical wounds")
        if pw.get("mortal"):
            extra.append(f"{pw['mortal']:.2f} mortal wounds")
        lines.append(f"  {w.name}: {pw.get('attacks', 0):.2f} → {pw.get('hits', 0):.2f} → {pw.get('wounds', 0):.2f} → "
                     f"{pw.get('unsaved', 0):.2f} → {pw.get('damage', 0):.2f} → {pw.get('kills', 0):.2f}"
                     + (f"  ({'; '.join(extra)})" if extra else ""))
        if pw.get("attacks", 0) == 0 and w is not ws[0]:
            lines[-1] += "  (often nothing left to shoot by this point)"

    dist = res["killed_dist"]
    wdist = res["wounds_lost_dist"]
    wounds_pct = {p: percentile(wdist, p / 100) for p in (10, 25, 50, 75, 90)}
    lines.append(f"\nRESULT: on average {res['mean_killed']:.2f} of {tgt.models} models destroyed "
                 f"({res['mean_wounds_lost']:.1f} wounds lost in total).")
    lines.append(f"Wounds lost: median {wounds_pct[50]}; half of the results between {wounds_pct[25]} and "
                 f"{wounds_pct[75]}; 80% between {wounds_pct[10]} and {wounds_pct[90]}.")
    lines.append("Chance of exactly N models destroyed: " +
                 ", ".join(f"{k}: {v:.0%}" for k, v in dist.items() if v >= 0.005))
    at_least = []
    for k in range(1, tgt.models + 1):
        p = sum(v for kk, v in dist.items() if kk >= k)
        if p >= 0.005:
            at_least.append(f"≥{k}: {p:.0%}")
    lines.append("Chance of at least N destroyed: " + ", ".join(at_least))
    lines.append(f"Chance the unit is wiped out: {dist.get(tgt.models, 0):.0%}")

    haz = sum(w.count for w in ws if w.has("hazardous", tgt.keywords))
    if haz:
        lines.append(f"[HAZARDOUS]: the attacker then makes {haz} hazard roll(s) (06.03).")
    if any(w.has("one shot", tgt.keywords) for w in ws):
        lines.append("[ONE SHOT] weapon included – it can only be fired once per battle.")

    if ability_lines:
        lines.append("")
        lines += ability_lines
    lines.append("Stratagems, detachment rules and auras from OTHER units are never applied automatically; pass them "
                 "as modifiers.")
    lines.append("\nRules used: Core Rules 04.03, 05.01-05.04, 06.02, 13.08, 19.02 and weapon abilities (24). "
                 "Modifier caps are not in the indexed rules, so modifiers are applied exactly as given.")
    at_least_map = {k: sum(v for kk, v in dist.items() if kk >= k) for k in range(1, tgt.models + 1)}
    return {
        "ok": True, "error": "", "report": "\n".join(lines),
        "breakdown": breakdown(ws, sits, tgt, res, entries), "headline": headline(att_name + led, tgt, res),
        "phase": sit.phase, "trials": res["trials"],
        "attacker": att_name, "attacker_models": att_n,
        "attacker_leader": lead_name, "attacker_leader_models": lead_n,
        "target": tgt.name, "target_models": tgt.models, "target_toughness": tgt.toughness,
        "groups": [{"name": g.name, "count": g.count, "T": g.toughness, "Sv": g.save, "InSv": g.invuln,
                    "FNP": g.fnp, "W": g.wounds, "character": g.is_character} for g in tgt.groups],
        "weapons": [{"name": w.name, "count": w.count, "profile": w.profile_str()} for w in ws],
        "situation": cond, "notes": notes,
        "per_weapon": [{"weapon": w.name, **{k: round(pw.get(k, 0.0), 2) for k in
                        ("attacks", "hits", "wounds", "unsaved", "damage", "kills",
                         "crit_hits", "crit_wounds", "mortal")}}
                       for w, pw in zip(ws, res["per_weapon"])],
        "mean_killed": res["mean_killed"], "mean_wounds_lost": res["mean_wounds_lost"],
        "wounds_lost_dist": wdist, "wounds_percentiles": wounds_pct,
        "killed_dist": dist, "at_least": at_least_map, "wipe": dist.get(tgt.models, 0.0),
        "abilities": entries, "hazard_rolls": haz,
        "one_shot": any(w.has("one shot", tgt.keywords) for w in ws),
    }
