"""Interpret datasheet ability text into attack-calculator modifiers.

Abilities are free text, so this is deliberately conservative. Each ability is split into sentences, each
effect phrase ("re-roll a Hit roll of 1", "+3 A", "subtract 1 from the Damage characteristic", ...) is found,
and the text leading up to it is checked for conditions:

- conditions the calculator can check (charged, stationary, phase, target keywords, distance) decide whether the
  effect applies;
- anything else ("within range of an objective", "once per battle", auras, "select one unit", "the bearer"...)
  makes the effect UNKNOWN. Unknown effects are not applied but reported by ability name, and can be forced on
  with `use_abilities`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- effects

# (regex, effect kind, value or group index, role) - role "att" = helps the attacker, "def" = protects the target.
_EFFECTS = [
    (r"re-roll (?:a|the) hit roll of 1|re-roll hit rolls of 1", "reroll_hits", "ones", "att"),
    (r"re-roll the hit roll(?! of)|re-roll hit rolls(?! of)", "reroll_hits", "failed", "att"),
    (r"re-roll (?:a|the) wound roll of 1|re-roll wound rolls of 1", "reroll_wounds", "ones", "att"),
    (r"re-roll the wound roll(?! of)|re-roll wound rolls(?! of)", "reroll_wounds", "failed", "att"),
    (r"add 1 to the hit roll|\+1 to hit rolls?", "hit_mod", 1, "att"),
    (r"add 1 to the wound roll|\+1 to wound rolls?", "wound_mod", 1, "att"),
    (r"\+(\d+) a and s\b", "attacks_strength", 1, "att"),
    (r"\+(\d+) s and d\b", "strength_damage", 1, "att"),
    (r"\+(\d+) a\b(?! and)", "attacks_mod", 1, "att"),
    (r"\+(\d+) s\b(?! and)", "strength_mod", 1, "att"),
    (r"\+(\d+) d\b", "damage_mod", 1, "att"),
    (r"\+(\d+) ap\b", "ap_improve", 1, "att"),
    (r"improve the armour penetration characteristic of (?:that|those|the) attacks? by (\d)", "ap_improve", 1, "att"),
    (r"add 1 to the damage characteristic", "damage_mod", 1, "att"),
    (r"unmodified hit roll of (\d)\+ scores? a critical hit", "crit_hit_on", 1, "att"),
    (r"\[lethal hits\]", "lethal_hits", True, "att"),
    (r"\[sustained hits (\d)\]", "sustained_hits", 1, "att"),
    (r"\[devastating wounds\]", "devastating_wounds", True, "att"),
    # any other weapon ability given to the unit's attacks ([IGNORES COVER], [ANTI-INFANTRY 4+], [LANCE], ...)
    (r"\[([a-z][a-z0-9 +'-]*)\]", "grant", 1, "att"),
    # defensive
    (r"subtract 1 from the hit roll", "hit_mod", -1, "def"),
    (r"subtract 1 from the wound roll", "wound_mod", -1, "def"),
    (r"subtract 1 from the damage characteristic", "damage_mod", -1, "def"),
    (r"worsen the armour penetration characteristic of (?:that|those|the) attacks? by (\d)", "ap_worsen", 1, "def"),
    (r"feel no pain (\d)\+", "fnp", 1, "def"),
    (r"\b(?:an?|the) (\d)\+ invulnerable save", "invuln", 1, "def"),
]
_GRANTS = ("lethal_hits", "sustained_hits", "devastating_wounds", "grant")
# Effect text removed before looking for conditions. Not the generic [X] pattern: a bracketed ability can also
# be part of a condition ("weapons that have [PISTOL]").
_EARLIER_EFFECTS = re.compile("|".join(p for p, k, *_ in _EFFECTS if k != "grant"), re.I)
_EFFECT_RE = [(re.compile(p, re.I), k, v, r) for p, k, v, r in _EFFECTS]

# Context telling us whose attacks a sentence talks about.
_ATT_CONTEXT = re.compile(r"(this|that) (model|unit) makes? an? |models? in (this|that) unit makes?|"
                          r"(this|that) (model|unit)[’']s? (ranged |melee )?attacks|weapons equipped by models in "
                          r"(this|that) unit|(this|that) model[’']s melee attacks|this unit[’']s melee attacks|"
                          r"this unit[’']s ranged attacks|equipped by (this|that) model", re.I)
_DEF_CONTEXT = re.compile(r"targets? (this|that) (unit|model)|targets? the bearer|allocated to (this|that) model|"
                          r"models in (this|that) unit have the feel no pain|(this|that) (unit|model) has feel no pain|"
                          r"have the feel no pain|models in (this|that) unit have\b[^.]*\binvulnerable save|"
                          r"(this|that) model has an? \d\+ invulnerable save", re.I)

# Conditions the calculator understands. Each is (regex, checker-name, argument group).
_KNOWN_CONDITIONS = [
    (r"(?:if|in a turn) (?:this|that) (?:unit|model) made a charge move this turn,?", "charged"),
    (r"if it made a charge move this turn,?", "charged"),
    (r"in a turn (?:this|that) unit remained stationary,?", "stationary"),
    (r"in your shooting phase,?", "shooting"),
    (r"in the fight phase,?", "fight"),
    (r"\branged attacks?\b|\branged weapons\b", "shooting"),
    (r"\bmelee attacks?\b|\bmelee weapons\b", "fight"),
    (r"while this model is leading a unit,?", "leading"),
    # A Leader's better value for some units: "If that unit has the X keyword, ... instead."
    (r"if that unit has the ([a-z][\w' -]*?) keyword,?", "unit_keyword"),
    (r"within half range", "half_range"),
    (r"each time (?:a|this) (?:model|unit)(?: in (?:this|that) unit)? makes an? (?:ranged |melee )?attack,?", None),
    (r"each time an attack is allocated to (?:this|that) model,?", None),
    (r"you can\b", None),
]
_KNOWN_RE = [(re.compile(p, re.I), name) for p, name in _KNOWN_CONDITIONS]

# "...attack(s) that target(s) <object>" - the object is parsed by _target_condition.
_TARGET_RE = re.compile(r"\btargets? (?P<obj>[^,.;:]*?)(?=,|\.|;|:| have\b| has\b| add\b| re-roll\b| you can\b|"
                        r" subtract\b| improve\b| worsen\b|$)", re.I)

# Anything left over that signals a condition we cannot check.
_UNKNOWN = re.compile(r"\b(if|while|whilst|unless|provided|select|selected|once per|you can use|until|after|when|aura|bearer|"
                      r"within range of an objective|spotted|psychic attacks?|against mortal wounds|"
                      r"below|half-strength|starting strength|battle-shocked|instead|prey|friendly|"
                      r"set up on the battlefield)\b|"
                      r"within \d+\"|that have \[|\bwith (?:its|their|this|an?|the) \S", re.I)


def _known_keywords() -> set[str]:
    global _KEYWORDS
    if _KEYWORDS is None:
        try:
            from . import stats
            _KEYWORDS = {r["keyword"].lower() for r in stats._rows("SELECT DISTINCT keyword FROM datasheets_keywords")}
        except Exception:
            _KEYWORDS = {"infantry", "vehicle", "monster", "character", "fly", "beasts", "mounted", "swarm",
                         "walker", "titanic", "psyker", "battleline"}
    return _KEYWORDS


_KEYWORDS: set[str] | None = None


def _kw_list(text: str) -> list[str] | None:
    """'MONSTER/VEHICLE', 'Monster or Vehicle', 'MONSTERS and VEHICLES' -> ['monster', 'vehicle'];
    None if any word is not a real keyword."""
    out = []
    for w in re.split(r"/| or | and |,", text.lower()):
        w = w.strip()
        if not w:
            continue
        for cand in (w, w.rstrip("s"), w[:-2] if w.endswith("es") else w):
            if cand in _known_keywords():
                out.append(cand)
                break
        else:
            return None
    return out or None


def _target_condition(obj: str, ctx: Context) -> tuple[bool | None, str]:
    """Evaluate the object of 'targets ...'. Only forms we fully understand are checkable."""
    o = re.sub(r"\s+", " ", obj.strip())
    o = re.sub(r"^(?:an? |the )", "", o, flags=re.I)
    o = re.sub(r"^enemy ", "", o, flags=re.I)
    low = o.lower()
    kws = {k.lower() for k in ctx.target_keywords}
    if low in ("unit", "model", "this unit", "this model", "that model", "it"):
        return True, ""
    m = re.fullmatch(r"unit \(excluding (?:units that can )?(.+)\)", low)
    if m and (kw := _kw_list(m.group(1))):
        return not any(k in kws for k in kw), f"target is not {'/'.join(kw).upper()}"
    m = re.fullmatch(r"unit that (can|cannot) (\w+)", low)
    if m and (kw := _kw_list(m.group(2))):
        has = any(k in kws for k in kw)
        return (has if m.group(1) == "can" else not has), f"target {'can' if m.group(1) == 'can' else 'cannot'} " \
                                                           f"{kw[0].upper()}"
    m = re.fullmatch(r"(.+?) units?", low)
    if m and (kw := _kw_list(m.group(1))):
        return any(k in kws for k in kw), f"target is {'/'.join(kw).upper()}"
    return None, f"targets {o}"


@dataclass
class Effect:
    kind: str
    value: object


@dataclass
class Interpretation:
    ability: str
    role: str                      # "att" | "def"
    effects: list[Effect]
    status: str                    # "applied" | "not_applicable" | "unknown"
    reason: str = ""
    forced: bool = False
    condition_text: str = ""       # the raw text the conditions were read from


@dataclass
class Context:
    phase: str                     # "shooting" | "fight"
    charged: bool
    stationary: bool
    half_range: bool
    distance: int | None
    target_keywords: set[str] = field(default_factory=set)
    leading: bool = False          # ability source is a leader attached to the unit being described
    target_unit_keywords: set[str] | None = None   # the led target unit's own keywords (None: target_keywords)


def _sentences(text: str) -> list[str]:
    """Split into sentences; bullet lines inherit the lead-in sentence that introduced them."""
    out, lead = [], ""
    for para in re.split(r"\n+", text):
        para = para.strip()
        if not para:
            continue
        if para.startswith("- "):
            out.append(lead + " " + para[2:])
            continue
        parts = re.split(r"(?<=[.!])\s+(?=[A-Z])", para)
        for p in parts:
            out.append(p)
        lead = parts[-1] if parts[-1].rstrip().endswith(":") else ""
    return out


def _check(cond: str, arg: str | None, ctx: Context, role: str = "att") -> tuple[bool | None, str]:
    """Return (True/False/None=unknown, description)."""
    if cond is None:
        return True, ""
    if cond == "unit_keyword":
        desc = f"the unit has the {arg.upper()} keyword"
        # Only checkable for a Leader's defensive ability: "that unit" is then the target unit it leads.
        if role != "def" or not ctx.leading:
            return None, desc
        kws = {k.lower() for k in (ctx.target_unit_keywords or ctx.target_keywords)}
        return any(k in kws for k in (_kw_list(arg) or [arg.lower().strip()])), desc
    if cond == "charged":
        return ctx.charged, "attacker charged this turn"
    if cond == "stationary":
        return ctx.stationary, "attacker remained stationary"
    if cond == "shooting":
        return ctx.phase == "shooting", "shooting / ranged attacks"
    if cond == "fight":
        return ctx.phase == "fight", "fight phase / melee attacks"
    if cond == "leading":
        return (True if ctx.leading else None), "while leading a unit"
    if cond == "half_range":
        return ctx.half_range, "target within half range"
    if cond == "distance":
        if ctx.distance is None:
            return None, f"target within {arg}\""
        return ctx.distance <= int(arg), f"target within {arg}\""
    return None, cond


def interpret(name: str, description: str, ctx: Context, ability_type: str = "") -> list[Interpretation]:
    """Interpret one ability. Returns one Interpretation per (role, condition-set) found."""
    results: list[Interpretation] = []
    if name.lower() == "stealth":
        status = "applied" if ctx.phase == "shooting" else "not_applicable"
        return [Interpretation(name, "def", [Effect("cover", True)], status, "Stealth: cover against ranged attacks")]
    if not description:
        return results
    wargear = ability_type.lower().startswith("wargear")
    for sentence in _sentences(description):
        found = []
        for rx, kind, val, role in _EFFECT_RE:
            for m in rx.finditer(sentence):
                if not any(m.start() < f[0].end() and f[0].start() < m.end() for f in found):  # no overlaps
                    found.append((m, kind, val, role))
        found.sort(key=lambda f: f[0].start())
        for i, (match, kind, val, role) in enumerate(found):
            # Whose attacks? Effects in the wrong role (e.g. a debuff placed on enemy units) are ignored.
            if role == "att" and not _ATT_CONTEXT.search(sentence):
                continue
            if role == "def" and not _DEF_CONTEXT.search(sentence):
                continue
            prefix = sentence[:match.start()]
            # Weapon abilities count only when given ("... have the [X] ability", "that attack has the [X] ability"),
            # not when they name a condition ("an attack with a [PISTOL] weapon").
            if kind in _GRANTS and (not re.search(r"\b(?:have|has)\b", prefix, re.I)
                                    or re.search(r"\b(?:that (?:have|has)(?: the)?|with (?:an?|the))\s*$", prefix, re.I)):
                continue
            if kind == "grant":
                value = match.group(1).strip().lower()
            else:
                value = int(match.group(1)) if match.groups() else val
            effects = _expand(kind, value)

            # Condition text: everything before the effect, plus the tail of the sentence if this is its last
            # effect (a condition between two effects belongs to the second one).
            tail = sentence[match.end():] if i == len(found) - 1 else ""
            text = prefix + " " + tail
            raw_conditions = text
            verdicts = []
            for tm in list(_TARGET_RE.finditer(text)):
                verdicts.append(_target_condition(tm.group("obj"), ctx))
            text = _TARGET_RE.sub(" ", text)
            keyword_upgrade = False
            for rx, cond in _KNOWN_RE:
                for cm in rx.finditer(text):
                    ok, desc = _check(cond, cm.group(1) if cm.groups() else None, ctx, role)
                    if desc:
                        verdicts.append((ok, desc))
                    keyword_upgrade |= cond == "unit_keyword"
                text = rx.sub(" ", text)
            if keyword_upgrade:     # "... instead" of the value for other units: the better value wins anyway
                text = re.sub(r"\binstead\b", " ", text, flags=re.I)
            text = _EARLIER_EFFECTS.sub(" ", text)  # earlier effects
            unknown = _UNKNOWN.search(text)
            if unknown:
                # Quote the actual condition clause from the ability text, e.g. "if that unit is within range of
                # an objective marker you do not control", rather than just the trigger word.
                at = raw_conditions.lower().find(unknown.group(0).strip().lower())
                clause = re.split(r"[,.;:]", raw_conditions[at:])[0] if at >= 0 else unknown.group(0)
                why = re.sub(r"\s+", " ", clause).strip()[:90]
            elif wargear:
                why = "optional wargear"
            elif any(ok is None for ok, _ in verdicts):
                why = next(d for ok, d in verdicts if ok is None)
            else:
                why = ""
            if any(ok is False for ok, _ in verdicts):   # a checkable condition fails: rules it out regardless
                status, reason = "not_applicable", "needs: " + "; ".join(d for ok, d in verdicts if ok is False)
            elif why:
                status, reason = "unknown", f"depends on '{why}'"
            elif all(ok for ok, _ in verdicts):
                status, reason = "applied", "; ".join(d for _, d in verdicts)
            else:
                status, reason = "not_applicable", "needs: " + "; ".join(d for ok, d in verdicts if not ok)
            results.append(Interpretation(name, role, effects, status, reason, condition_text=raw_conditions))

    # Whole-ability gates: optional / limited-use / choose-one / aura abilities are never applied automatically,
    # however their individual sentences read.
    gate = _ABILITY_GATE.search(name + " \n" + description)
    if gate:
        for it in results:
            if it.status == "applied":
                it.status, it.reason = "unknown", f"depends on '{gate.group(0).strip()}' (player's choice)"
    return _merge(results)


_ABILITY_GATE = re.compile(r"you can use this ability|you can select one of|once per (?:battle|turn|phase|game|round)|"
                           r"(?:^|\n)\s*-?\s*or:|\(aura\b|\baura\)", re.I)


def _expand(kind: str, value) -> list[Effect]:
    if kind == "attacks_strength":
        return [Effect("attacks_mod", value), Effect("strength_mod", value)]
    if kind == "strength_damage":
        return [Effect("strength_mod", value), Effect("damage_mod", value)]
    if kind == "ap_improve":
        return [Effect("ap_mod", -int(value))]
    if kind == "ap_worsen":
        return [Effect("ap_mod", int(value))]
    return [Effect(kind, value)]


def _merge(items: list[Interpretation]) -> list[Interpretation]:
    """Combine effects of one ability that share the same role and status."""
    merged: dict[tuple, Interpretation] = {}
    for it in items:
        it.reason = "; ".join(dict.fromkeys(r for r in it.reason.split("; ") if r))   # dedupe reasons
        key = (it.ability, it.role, it.status, it.reason)
        if key in merged:
            merged[key].effects += it.effects
            merged[key].condition_text += " " + it.condition_text
        else:
            merged[key] = it
    for it in merged.values():
        # Bullet lists repeat the lead-in sentence, which can repeat the same effect: keep one of each.
        seen, unique = set(), []
        for e in it.effects:
            if (e.kind, e.value) not in seen:
                seen.add((e.kind, e.value))
                unique.append(e)
        it.effects = unique
    return list(merged.values())


def describe_effects(effects: list[Effect]) -> str:
    out = []
    for e in effects:
        if e.kind.startswith("reroll"):
            out.append(f"re-roll {e.kind.split('_')[1]} {'of 1' if e.value == 'ones' else '(failed)'}")
        elif e.kind in ("lethal_hits", "devastating_wounds", "cover"):
            out.append(e.kind.replace("_", " "))
        elif e.kind == "sustained_hits":
            out.append(f"sustained hits {e.value}")
        elif e.kind == "crit_hit_on":
            out.append(f"critical hits on {e.value}+")
        elif e.kind == "fnp":
            out.append(f"Feel No Pain {e.value}+")
        elif e.kind == "invuln":
            out.append(f"{e.value}+ invulnerable save")
        elif e.kind == "grant":
            out.append(f"[{str(e.value).upper()}]")
        else:
            out.append(f"{e.kind.replace('_mod', '').replace('_', ' ')} {int(e.value):+d}")
    return ", ".join(out)
