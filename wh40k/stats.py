"""Unit/stratagem/ability lookups against the local SQLite database built by build_db."""
import difflib
import re
import sqlite3
from functools import lru_cache

from .config import DB_PATH
from .text import normalize_name

MAX_SQL_ROWS = 50


def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"{DB_PATH} not found - run `python build.py` first.")
    # Read-only connection: the LLM can run SQL, so it must not be able to modify data.
    con = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


_con = None


def db() -> sqlite3.Connection:
    global _con
    if _con is None:
        _con = connect()
    return _con


def _rows(sql: str, params=()) -> list[sqlite3.Row]:
    return db().execute(sql, params).fetchall()


@lru_cache(maxsize=1)
def _factions() -> dict[str, str]:
    return {r["id"]: r["name"] for r in _rows("SELECT id, name FROM factions")}


def _faction_id(faction: str | None) -> str | None:
    if not faction:
        return None
    f = normalize_name(faction)
    for fid, name in _factions().items():
        if f in (fid.lower(), normalize_name(name)) or f in normalize_name(name):
            return fid
    return None


# ---------------------------------------------------------------- unit search

def find_units(name: str, faction: str | None = None, limit: int = 8) -> list[dict]:
    """Fuzzy-match a unit name. Returns candidates sorted best-first."""
    q = normalize_name(name)
    q_sing = re.sub(r"s\b", "", q)
    fid = _faction_id(faction)
    rows = _rows("SELECT id, name, name_norm, faction_id, role FROM datasheets WHERE virtual <> 'true'")
    scored = []
    for r in rows:
        if fid and r["faction_id"] != fid:
            continue
        n = r["name_norm"]
        n_sing = re.sub(r"s\b", "", n)
        if n == q:
            score = 1.0
        elif n_sing == q_sing or n_sing in (q_sing + " squad", "squad " + q_sing):
            score = 0.97  # "Intercessors" -> "Intercessor Squad"
        else:
            score = difflib.SequenceMatcher(None, q_sing, n_sing).ratio()
            if q_sing and q_sing in n_sing:
                score = max(score, 0.75 + 0.2 * len(q_sing) / len(n_sing))
        if score >= 0.55:
            scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], len(x[1]["name"])))
    return [{"id": r["id"], "name": r["name"], "faction": _factions().get(r["faction_id"], r["faction_id"]),
             "role": r["role"], "score": round(s, 2)} for s, r in scored[:limit]]


@lru_cache(maxsize=1)
def _unit_name_index() -> list[tuple[str, str, str]]:
    """(normalized name, display name, faction) for every real datasheet, longest names first."""
    rows = _rows("SELECT DISTINCT name, faction_id FROM datasheets WHERE virtual <> 'true'")
    seen, out = set(), []
    for r in rows:
        key = (normalize_name(r["name"]), r["faction_id"])
        if key not in seen and len(key[0]) >= 5:
            seen.add(key)
            out.append((key[0], r["name"], _factions().get(r["faction_id"], r["faction_id"])))
    return sorted(out, key=lambda x: -len(x[0]))


def units_mentioned(text: str, limit: int = 4) -> list[tuple[str, list[str]]]:
    """Datasheet names that appear in `text` (whole words, optional plural 's'), longest match first,
    as [(name, [factions])]. Used to point the model at get_unit_datasheet."""
    t = " " + normalize_name(text) + " "
    found: dict[str, list[str]] = {}
    taken: list[tuple[int, int]] = []
    for norm, name, faction in _unit_name_index():
        m = re.search(r"(?<=\s)" + re.escape(norm) + r"s?(?=\s)", t)
        if not m or any(m.start() < e and s < m.end() for s, e in taken):
            if m and name in found and faction not in found[name]:
                found[name].append(faction)
            continue
        taken.append((m.start(), m.end()))
        found.setdefault(name, []).append(faction)
        if len(found) >= limit:
            break
    return list(found.items())


def faction_names() -> list[str]:
    return sorted(_factions().values())


def unit_choices(faction: str | None = None) -> list[tuple[str, str]]:
    """(label, value) pairs for unit pickers. value is "Name||Faction" so same-named units in different factions
    (e.g. Rhino) stay distinct; split it with split_unit_value()."""
    fid = _faction_id(faction) if faction else None
    rows = _rows("SELECT DISTINCT name, faction_id FROM datasheets WHERE virtual <> 'true'" +
                 (" AND faction_id = ?" if fid else "") + " ORDER BY name", (fid,) if fid else ())
    out = []
    for r in rows:
        fac = _factions().get(r["faction_id"], r["faction_id"])
        out.append((r["name"] if fid else f"{r['name']} ({fac})", f"{r['name']}||{fac}"))
    return out


def split_unit_value(value: str) -> tuple[str, str | None]:
    name, _, faction = (value or "").partition("||")
    return name, (faction or None)


def _resolve_unit(name: str, faction: str | None):
    cands = find_units(name, faction)
    if faction and (not cands or cands[0]["score"] < 0.9):
        # A wrong faction guess (e.g. Leman Russ "Space Marines") must not hide an exact match elsewhere.
        unfiltered = find_units(name)
        if unfiltered and (not cands or unfiltered[0]["score"] > cands[0]["score"]):
            cands = unfiltered
    if not cands:
        return None, []
    best = cands[0]
    # Same name in several factions (e.g. Rhino) -> ambiguous unless a faction was given.
    same = [c for c in cands if c["name"] == best["name"]]
    others = [c for c in cands[1:] if c["score"] >= best["score"] - 0.05 and c["name"] != best["name"]]
    return best, [c for c in same[1:]] + others


# ---------------------------------------------------------------- datasheet

def _fmt_table(rows, cols, headers=None) -> str:
    headers = headers or cols
    out = [" | ".join(headers)]
    for r in rows:
        out.append(" | ".join(str(r[c]) if r[c] not in (None, "") else "-" for c in cols))
    return "\n".join(out)


def _skill(v) -> str | None:
    """BS/WS as written on a datasheet: '4' -> '4+'; 'N/A', '-' and empty unchanged."""
    s = str(v).strip() if v is not None else ""
    return f"{s}+" if s.isdigit() else (v if s else None)


_DICE = re.compile(r"(\d*)D(\d+)(?:\+(\d+))?", re.I)
_COUNT_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}


def _dice_note(values) -> str:
    """Spell out the dice values in `values`: "D6+3 = roll one D6, then add 3 to the result (4 to 9, average 6.5)".
    Without it the model sometimes explains D6+3 as "roll 3D6 and add 3". Plain D3/D6 and fixed numbers are skipped."""
    out = {}
    for v in values:
        m = _DICE.fullmatch(str(v or "").strip())
        if not m or not (m[1] or m[3]):
            continue
        n, sides, add = int(m[1] or 1), int(m[2]), int(m[3] or 0)
        text = f"roll {_COUNT_WORDS.get(n, n)} D{sides}" + (" and add them together" if n > 1 else "")
        if add:
            text += f", then add {add} to the result"
        average = n * (sides + 1) / 2 + add
        out.setdefault(m[0].upper(), f"{m[0].upper()} = {text} ({n + add} to {n * sides + add}, average {average:g})")
    return "; ".join(out.values())


def unit_datasheet(name: str, faction: str | None = None, include_ability_text: bool = True) -> str:
    """Full datasheet for a unit as plain text."""
    best, alternatives = _resolve_unit(name, faction)
    if not best:
        return f"No unit matching '{name}' found." + (f" (faction filter: {faction})" if faction else "")
    did = best["id"]
    d = _rows("SELECT * FROM datasheets WHERE id = ?", (did,))[0]
    parts = [f"UNIT: {d['name']}  (faction: {best['faction']}, role: {d['role'] or '-'})"]
    if alternatives:
        parts.append("NOTE: other close matches: " + "; ".join(f"{a['name']} ({a['faction']})" for a in alternatives[:5]))

    models = _rows("SELECT * FROM datasheets_models WHERE datasheet_id = ? ORDER BY CAST(line AS INT)", (did,))
    if models:
        parts.append("PROFILES:\n" + _fmt_table(models, ["name", "M", "T", "Sv", "inv_sv", "W", "Ld", "OC"],
                                                ["Model", "M", "T", "Sv", "Invuln", "W", "Ld", "OC"]))
        inv = {m["inv_sv_descr"] for m in models if m["inv_sv_descr"]}
        if inv:
            parts.append("Invulnerable save note: " + " ".join(inv))

    weapons = _rows("SELECT * FROM datasheets_wargear WHERE datasheet_id = ? ORDER BY CAST(line AS INT), "
                    "CAST(line_in_wargear AS INT)", (did,))
    for kind in ("Ranged", "Melee"):
        # BS/WS is stored as a bare number ("4"); show it the way Sv and Ld are shown ("4+"), or the model
        # copies "BS 4" into its answers.
        ws = [{**dict(w), "BS_WS": _skill(w["BS_WS"])} for w in weapons if w["type"] == kind]
        if ws:
            parts.append(f"{kind.upper()} WEAPONS:\n" + _fmt_table(
                ws, ["name", "range", "A", "BS_WS", "S", "AP", "D", "description"],
                ["Weapon", "Range", "A", "BS" if kind == "Ranged" else "WS", "S", "AP", "D", "Abilities"]))
    dice = _dice_note(w[col] for w in weapons for col in ("A", "D"))
    if dice:
        parts.append("DICE VALUES: " + dice)

    abil = _rows("SELECT * FROM unit_abilities WHERE datasheet_id = ? ORDER BY CAST(line AS INT)", (did,))
    if abil:
        lines = []
        loadout = normalize_name(d["loadout"] or "")
        for a in abil:
            label = a["ability"] + (f" {a['parameter']}" if a["parameter"] else "")
            kind = a["type"]
            if kind == "Wargear":
                # Is the item part of the default loadout, or an optional upgrade from the wargear options?
                item = normalize_name(re.sub(r"\(.*?\)", "", a["ability"] or ""))
                kind = "Wargear – in default loadout" if item and item in loadout else \
                    "Wargear – OPTIONAL, only if the unit takes it"
            if include_ability_text and a["description"] and a["type"] not in ("Core",):
                lines.append(f"- [{kind}] {label}: {a['description']}")
            else:
                lines.append(f"- [{a['type']}] {label}")
        parts.append("ABILITIES:\n" + "\n".join(lines))

    if d["damaged_w"]:
        parts.append(f"DAMAGED ({d['damaged_w']} wounds remaining): {d['damaged_description']}")

    kws = _rows("SELECT keyword, model, is_faction_keyword FROM datasheets_keywords WHERE datasheet_id = ?", (did,))
    if kws:
        fk = [k["keyword"] for k in kws if k["is_faction_keyword"] == "true"]
        ok = [k["keyword"] + (f" ({k['model']})" if k["model"] else "") for k in kws if k["is_faction_keyword"] != "true"]
        parts.append(f"KEYWORDS: {', '.join(ok)}\nFACTION KEYWORDS: {', '.join(fk)}")

    comp = _rows("SELECT description FROM datasheets_unit_composition WHERE datasheet_id = ? "
                 "ORDER BY CAST(line AS INT)", (did,))
    if comp:
        parts.append("UNIT COMPOSITION: " + "; ".join(c["description"] for c in comp))
    if d["loadout"]:
        parts.append("LOADOUT: " + d["loadout"])
    opts = _rows("SELECT description FROM datasheets_options WHERE datasheet_id = ? ORDER BY CAST(line AS INT)", (did,))
    if opts:
        parts.append("WARGEAR OPTIONS:\n" + "\n".join("- " + o["description"] for o in opts))
    if d["transport"]:
        parts.append("TRANSPORT: " + d["transport"])

    costs = _rows("SELECT models, points FROM unit_costs WHERE datasheet_id = ?", (did,))
    if costs:
        parts.append("POINTS: " + "; ".join(f"{c['models']}: {c['points']} pts" for c in costs))

    leads = _rows("SELECT d.name FROM datasheets_leader l JOIN datasheets d ON d.id = l.attached_id "
                  "WHERE l.leader_id = ?", (did,))
    if leads:
        parts.append("CAN LEAD: " + ", ".join(sorted({r["name"] for r in leads})))
    led_by = _rows("SELECT d.name FROM datasheets_leader l JOIN datasheets d ON d.id = l.leader_id "
                   "WHERE l.attached_id = ?", (did,))
    if led_by:
        parts.append("CAN BE LED BY: " + ", ".join(sorted({r["name"] for r in led_by})))
    if d["link"]:
        parts.append(f"SOURCE: {d['link']}")
    return "\n\n".join(parts)


def asked_weapon_abilities(question: str, unit: str, faction: str | None = None) -> list[str]:
    """Abilities of the unit's weapons that `question` names, without their values: ["blast", "sustained hits"].
    The unit's own words are optional: "battle cannon" finds the "Leman Russ battle cannon" of a Leman Russ."""
    best, _ = _resolve_unit(unit, faction)
    if not best:
        return []
    asked = {w for word in normalize_name(question).split() for w in (word, word.removesuffix("s"))}
    unit_words = set(normalize_name(best["name"]).split())
    out = []
    for w in _rows("SELECT name, description FROM datasheets_wargear WHERE datasheet_id = ?", (best["id"],)):
        words = set(normalize_name(re.split(r"\s[–-]\s", w["name"] or "")[0]).split())     # "Plasma cannon – standard"
        if not words or not (words - unit_words or words) <= asked:
            continue
        for a in (w["description"] or "").split(","):
            a = re.sub(r"\s+(?:\d*D?\d+)\+?$", "", a.split(":")[0].strip(), flags=re.I).lower()
            if a and a != "-" and a not in out:
                out.append(a)
    return out


# ---------------------------------------------------------------- stratagems / abilities / enhancements

def _like(term: str) -> str:
    return "%" + term.strip().replace("%", "") + "%"


def search_stratagems(query: str, faction: str | None = None, detachment: str | None = None, limit: int = 6) -> str:
    """Search stratagems by name (or, failing that, by text)."""
    where, params = [], []
    fid = _faction_id(faction)
    if faction and not fid:
        return f"Unknown faction '{faction}'. Known factions: {', '.join(sorted(_factions().values()))}"
    if fid:
        where.append("faction_id = ?")
        params.append(fid)
    if detachment:
        where.append("detachment LIKE ?")
        params.append(_like(detachment))
    base = "SELECT * FROM stratagems" + (" WHERE " + " AND ".join(where) if where else "")
    joiner = " AND " if where else " WHERE "
    rows = _rows(base + joiner + "name_norm LIKE ? LIMIT ?", (*params, _like(normalize_name(query)), limit))
    if not rows:
        rows = _rows(base + joiner + "description LIKE ? LIMIT ?", (*params, _like(query), limit))
    if not rows and not detachment:
        # Asked by DETACHMENT name ("Gladius Task Force stratagems"): list that detachment's stratagems
        det = find_detachments(re.sub(r"(?i)\bstratagems?\b", "", query).strip(), faction)
        if det and det[0]["score"] >= 0.9:
            rows = _rows("SELECT * FROM stratagems WHERE detachment_id = ? ORDER BY name LIMIT ?",
                         (det[0]["id"], max(limit, 12)))
    if not rows:
        return f"No stratagem matching '{query}'."
    out = []
    for r in rows:
        fac = _factions().get(r["faction_id"], "Core/Universal") if r["faction_id"] else "Core/Universal"
        det = f", detachment: {r['detachment']}" if r["detachment"] else ""
        out.append(f"STRATAGEM: {r['name']} ({r['cp_cost']}CP) – {r['type']}\nFaction: {fac}{det}\n"
                   f"Turn: {r['turn'] or '-'}; Phase: {r['phase'] or '-'}\n{r['description']}")
    return "\n\n".join(out)


def search_abilities(query: str, faction: str | None = None, limit: int = 5) -> str:
    """Search faction/core abilities, detachment rules and enhancements by name."""
    fid = _faction_id(faction)
    q = _like(normalize_name(query))
    out = []
    fsql, fparams = (" AND faction_id = ?", (fid,)) if fid else ("", ())
    seen = set()
    for r in _rows(f"SELECT * FROM abilities WHERE name_norm LIKE ?{fsql} LIMIT ?", (q, *fparams, limit)):
        key = (r["name"], r["description"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f"ABILITY: {r['name']} ({_factions().get(r['faction_id'], 'Core')})\n{r['description']}")
    for r in _rows(f"SELECT * FROM detachment_abilities WHERE name_norm LIKE ?{fsql} LIMIT ?", (q, *fparams, limit)):
        out.append(f"DETACHMENT RULE: {r['name']} ({_factions().get(r['faction_id'], '')}, "
                   f"detachment: {r['detachment']})\n{r['description']}")
    for r in _rows(f"SELECT * FROM enhancements WHERE name_norm LIKE ?{fsql} LIMIT ?", (q, *fparams, limit)):
        out.append(f"ENHANCEMENT: {r['name']} ({r['cost']} pts; {_factions().get(r['faction_id'], '')}, "
                   f"detachment: {r['detachment']})\n{r['description']}")
    if not out:  # fall back to datasheet-specific abilities
        for r in _rows("SELECT DISTINCT unit, ability, description FROM unit_abilities WHERE ability LIKE ? LIMIT ?",
                       (_like(query), limit)):
            out.append(f"DATASHEET ABILITY: {r['ability']} (on {r['unit']})\n{r['description']}")
    if out:
        return "\n\n".join(out)
    # Asked by DETACHMENT name ("Gladius Task Force") rather than a rule name: return the whole detachment
    det = find_detachments(query, faction)
    if det and det[0]["score"] >= 0.9:
        return get_detachment(det[0]["name"], det[0]["faction"])
    units = find_units(query, limit=3)
    hint = (" Units with similar names: " + "; ".join(f"{u['name']} ({u['faction']})" for u in units)
            + " - use get_unit_datasheet for a unit's abilities, keywords and leaders.") if units else ""
    return f"No ability, detachment rule or enhancement matching '{query}'.{hint}"


# ---------------------------------------------------------------- detachments

MAX_DETACHMENT_CHARS = 6500   # stay under the agent's tool-result limit


@lru_cache(maxsize=1)
def _detachment_index() -> list[dict]:
    return [{"id": r["id"], "name": r["name"], "norm": normalize_name(r["name"]), "faction_id": r["faction_id"],
             "type": r["type"]} for r in _rows("SELECT id, name, faction_id, type FROM detachments")]


def find_detachments(name: str, faction: str | None = None, limit: int = 5) -> list[dict]:
    """Fuzzy-match a detachment name, best first: [{id, name, faction, type, score}]."""
    q = normalize_name(name)
    q = re.sub(r"\s+detachment$", "", q)
    fid = _faction_id(faction)
    scored = []
    for d in _detachment_index():
        if fid and d["faction_id"] != fid:
            continue
        if d["norm"] == q:
            score = 1.0
        else:
            score = difflib.SequenceMatcher(None, q, d["norm"]).ratio()
            if q and (q in d["norm"] or d["norm"] in q):
                score = max(score, 0.8 + 0.15 * min(len(q), len(d["norm"])) / max(len(q), len(d["norm"])))
        if score >= 0.6:
            scored.append((score, d))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    return [{"id": d["id"], "name": d["name"], "faction": _factions().get(d["faction_id"], d["faction_id"]),
             "type": d["type"], "score": round(s, 2)} for s, d in scored[:limit]]


def list_detachments(faction: str) -> str:
    fid = _faction_id(faction)
    if not fid:
        return f"Unknown faction '{faction}'. Known factions: {', '.join(sorted(_factions().values()))}"
    rows = _rows("SELECT name, type FROM detachments WHERE faction_id = ? ORDER BY type, name", (fid,))
    main = [r["name"] for r in rows if r["type"] in ("", "-")]
    other = [f"{r['name']} ({r['type']})" for r in rows if r["type"] not in ("", "-")]
    out = f"DETACHMENTS for {_factions()[fid]} ({len(rows)}):\n" + "\n".join(f"- {n}" for n in main)
    if other:
        out += "\nOther game types:\n" + "\n".join(f"- {n}" for n in other)
    return out + "\nUse get_detachment with a name for its rule, enhancements and stratagems."


def get_detachment(name: str, faction: str | None = None) -> str:
    """A detachment's full rules: description, detachment rule(s), enhancements with points, and stratagems."""
    cands = find_detachments(name, faction)
    if faction and not cands:
        cands = find_detachments(name)     # a wrong faction guess must not hide the detachment
    if not cands:
        return f"No detachment matching '{name}'" + (f" for {faction}" if faction else "") + "."
    best = cands[0]
    d = _rows("SELECT * FROM detachments WHERE id = ?", (best["id"],))[0]
    parts = [f"DETACHMENT: {d['name']} (faction: {best['faction']}"
             + (f", game type: {d['type']}" if d["type"] not in ("", "-") else "") + ")"]
    others = [c for c in cands[1:] if c["score"] >= best["score"] - 0.05]
    if others:
        parts.append("NOTE: other close matches: " + "; ".join(f"{c['name']} ({c['faction']})" for c in others))
    extra = [f"{label}: {d[col]}" for col, label in (("dp", "DP"), ("force_disposition", "Force disposition"))
             if d[col] not in ("", "-", None)]
    if extra:
        parts.append(" · ".join(extra))
    if d["legend"] not in ("", "-"):
        parts.append(f"DESCRIPTION: {d['legend']}")

    rules = _rows("SELECT name, description FROM detachment_abilities WHERE detachment_id = ?", (d["id"],))
    if not rules:   # a few rules lack the id: match by detachment name within the faction
        rules = _rows("SELECT name, description FROM detachment_abilities WHERE detachment = ? AND faction_id = ?",
                      (d["name"], d["faction_id"]))
    parts.append("DETACHMENT RULE:\n" + ("\n\n".join(f"{r['name']}: {r['description']}" for r in rules)
                                         if rules else "(no detachment rule in the data for this detachment)"))

    def nested(text: str) -> str:
        """Indent an entry's own lines/bullets so they don't read as separate entries."""
        return re.sub(r"\n+", "\n    ", (text or "").strip())

    enh = _rows("SELECT name, cost, description FROM enhancements WHERE detachment_id = ? ORDER BY name", (d["id"],))
    if enh:
        parts.append("ENHANCEMENTS:\n" + "\n".join(f"- {e['name']} ({e['cost']} pts): {nested(e['description'])}"
                                                    for e in enh))
    strats = _rows("SELECT name, cp_cost, turn, phase, description FROM stratagems WHERE detachment_id = ? "
                   "ORDER BY name", (d["id"],))
    if strats:
        lines = [f"- {s['name']} ({s['cp_cost']}CP; {s['turn'] or '-'}; {s['phase'] or '-'}): "
                 f"{nested(s['description'])}" for s in strats]
        text = "\n".join(lines)
        if len("\n\n".join(parts)) + len(text) > MAX_DETACHMENT_CHARS:   # keep names + timing, shorten effects
            lines = [l if len(l) < 260 else l[:257] + "..." for l in lines]
            text = "\n".join(lines) + "\n(Effects shortened - use search_stratagems for a stratagem's full text.)"
        parts.append(f"STRATAGEMS ({len(strats)}):\n{text}")
    return "\n\n".join(parts)


def detachments_mentioned(text: str, limit: int = 3) -> list[tuple[str, list[str]]]:
    """Detachment names that appear in `text` (whole words), as [(name, [factions])]."""
    t = " " + normalize_name(text) + " "
    found: dict[str, list[str]] = {}
    for d in sorted(_detachment_index(), key=lambda x: -len(x["norm"])):
        if len(d["norm"]) < 6:
            continue
        if re.search(r"(?<=\s)" + re.escape(d["norm"]) + r"(?=\s)", t):
            found.setdefault(d["name"], [])
            fac = _factions().get(d["faction_id"], d["faction_id"])
            if fac not in found[d["name"]]:
                found[d["name"]].append(fac)
            if len(found) >= limit:
                break
    return list(found.items())


# ---------------------------------------------------------------- raw SQL

_QUOTED_NUMBER = re.compile(r"(>=|<=|<>|!=|=|>|<)\s*'(-?\d+)'")
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum)\b", re.I)


def run_sql(query: str) -> str:
    """Run a read-only SELECT and return up to MAX_SQL_ROWS rows as text."""
    q = query.strip().rstrip(";")
    # Check keywords outside quoted strings only: "LIKE '%detach%'" or "name = 'Create'" are harmless text,
    # while a real ATTACH/DETACH/CREATE... can't run anyway inside a single SELECT on a read-only connection.
    code = re.sub(r"'(?:[^']|'')*'", "''", q)
    if not re.match(r"^(select|with)\b", q, re.I) or ";" in code or _FORBIDDEN.search(code):
        return "Only a single read-only SELECT statement is allowed."
    # Models often write T >= '12'; in SQLite an INTEGER never compares equal/greater to TEXT, so unquote.
    q = _QUOTED_NUMBER.sub(lambda m: f"{m.group(1)} {m.group(2)}", q)
    try:
        cur = db().execute(q)
        rows = cur.fetchmany(MAX_SQL_ROWS + 1)
    except sqlite3.Error as e:
        return f"SQL error: {e}"
    cols = [c[0] for c in cur.description]
    if not rows:
        return ("Query returned no rows. Before concluding that nothing matches, check any name filters: "
                "faction names must match exactly (e.g. 'Necrons', not 'Necron'), or use LIKE '%necron%'. "
                "Many names are UNITS, not factions (e.g. 'Death Korps of Krieg' is an Astra Militarum unit): "
                "look units up with get_unit_datasheet, which also lists who can lead them.")
    text = _fmt_table(rows[:MAX_SQL_ROWS], cols)
    if len(rows) > MAX_SQL_ROWS:
        text += f"\n(truncated to {MAX_SQL_ROWS} rows)"
    return text


SCHEMA_HINT = """SQLite tables/views (all columns TEXT unless noted; join datasheets.id = <table>.datasheet_id):
- unit_stats(datasheet_id, unit, faction, role, model, M TEXT '6"', M_inches INT, T INT, Sv TEXT '3+', Sv_num INT,
             inv_sv TEXT, inv_sv_num INT, W INT, Ld TEXT '6+', Ld_num INT, OC INT, base_size)
- unit_weapons(datasheet_id, unit, faction, weapon, type['Ranged'|'Melee'], range TEXT, range_inches INT,
               A TEXT (may be 'D6'), A_num INT, BS_WS INT, S INT, AP INT (e.g. -2), D TEXT, D_num INT, weapon_abilities)
  (*_num / INT columns are NULL when the value is random like 'D6' or '-')
- unit_abilities(datasheet_id, unit, type['Core'|'Faction'|'Datasheet'|...], ability, description, parameter)
- unit_keywords(datasheet_id, unit, keyword, model, is_faction_keyword['true'|'false'])
- unit_costs(datasheet_id, unit, faction, models, points INTEGER)
- datasheets(id, name, faction_id, role, loadout, transport, damaged_w, damaged_description, link)
- factions(id, name); stratagems(faction_id, name, type, cp_cost, turn, phase, detachment, description)
- detachments(id, faction_id, name, type); detachment_abilities(faction_id, name, detachment, description)
- enhancements(faction_id, name, cost, detachment, description); datasheets_leader(leader_id, attached_id)
Use the INT columns for numeric comparisons (e.g. WHERE T >= 12). Use SELECT DISTINCT unit when listing units,
because units with several model profiles have one row per profile. Prefer LIKE '%...%' over = when filtering on unit or faction names."""


def schema_hint() -> str:
    """SCHEMA_HINT plus the exact faction names in the database."""
    try:
        names = ", ".join(sorted(_factions().values()))
    except Exception:
        return SCHEMA_HINT
    return f"{SCHEMA_HINT}\nExact faction names: {names}"
