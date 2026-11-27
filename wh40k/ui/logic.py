"""GUI logic that doesn't depend on Gradio, so it can be unit-tested: status checks, calculator form handling,
result formatting, chat progress-step titles and cited sources."""
from __future__ import annotations

import re

import pandas as pd

from .. import combat, rules, stats
from ..config import CHAT_MODEL, DB_PATH, OLLAMA_HOST, RULES_CHUNKS, RULES_EMBEDDINGS
from .strings import TERMINAL, step_title, t


# ------------------------------------------------------------------ status

def status(model: str = CHAT_MODEL) -> dict:
    """Is everything the app needs available? Never raises."""
    missing = [p.name for p in (DB_PATH, RULES_CHUNKS, RULES_EMBEDDINGS) if not p.exists()]
    info = {"online": False, "model_present": False, "gpu": "", "missing_data": missing, "model": model}
    try:
        import ollama
        client = ollama.Client(host=OLLAMA_HOST, timeout=3)
        names = {m.model for m in client.list().models}
        info["online"] = True
        info["model_present"] = model in names or f"{model}:latest" in names
        for m in client.ps().models:
            if m.model == model and m.size:
                info["gpu"] = f"{100 * m.size_vram / m.size:.0f}% GPU"
    except Exception:
        pass
    return info


def chat_models(default: str = CHAT_MODEL) -> list[str]:
    """Installed Ollama models the chat agent can use: they must support chat ("completion") and tool calling.
    Embedding-only models (e.g. nomic-embed-text) are left out. Never raises; falls back to the default."""
    try:
        import ollama
        client = ollama.Client(host=OLLAMA_HOST, timeout=5)
        out = []
        for m in client.list().models:
            caps = set(getattr(client.show(m.model), "capabilities", None) or [])
            if {"completion", "tools"} <= caps:
                out.append(m.model)
        if out:
            return sorted(out, key=lambda n: (n != default, n))
    except Exception:
        pass
    return [default]


def status_markdown(mode: str, info: dict) -> str:
    parts = [f"**{t(mode, 'status_online' if info['online'] else 'status_offline')}** · `{info['model']}`"]
    if info["gpu"]:
        parts.append(t(mode, "status_gpu", gpu=info["gpu"]))
    return " · ".join(parts)


def warnings_markdown(mode: str, info: dict) -> str:
    out = []
    if info["missing_data"]:
        out.append(t(mode, "data_missing", what=", ".join(info["missing_data"])))
    if not info["online"]:
        out.append(t(mode, "ollama_down"))
    elif not info["model_present"]:
        out.append(t(mode, "model_missing", model=info["model"]))
    return "\n\n".join(f"⚠ {w}" for w in out)


def boot_html(mode: str, info: dict) -> str:
    from .strings import BOOT_LINES, thought
    status_word = "OK" if info["online"] else "NO RESPONSE"
    lines = [l.format(status=status_word) for l in BOOT_LINES] + [f"+++ THOUGHT FOR THE DAY: {thought()} +++"]
    return '<div class="wh-boot">' + "".join(f"<div>{l}</div>" for l in lines) + "</div>"


# ------------------------------------------------------------------ chat helpers

def step_for_event(mode: str, name: str, text: str) -> str:
    """Title for a progress step shown while the agent works."""
    if text.startswith("added from the question:"):
        return t(mode, "step_hints", arg=text.split(":", 1)[1].strip())
    if name == "agent":
        return step_title(mode, "agent", text)
    arg = ""
    # Prefer the most specific argument, whatever order the model sent them in (e.g. name over faction)
    m = None
    for key in ("unit_name", "name", "query", "section", "attacker", "faction"):
        m = re.search(rf"\b{key}='([^']*)'", text)
        if m:
            break
    if m:
        arg = m.group(1)
        if name == "calculate_attack":
            tm = re.search(r"target='([^']*)'", text)
            arg = f"{arg} → {tm.group(1)}" if tm else arg
    return step_title(mode, name, arg)


def format_answer(answer: str) -> str:
    """Show the appended calculator lines as a monospace block so the figures line up."""
    marker = "\n---\nCalculator output (exact figures):\n"
    if marker in answer:
        head, calc = answer.split(marker, 1)
        return f"{head}\n\n**Calculator output (exact figures)**\n```text\n{calc.strip()}\n```"
    return answer


def sources_markdown(mode: str, answer: str) -> str:
    srcs = rules.cited_sources(answer)
    if not srcs:
        return f"_{t(mode, 'sources_none')}_"
    out = []
    for s in srcs:
        out.append(f"<details><summary><b>{s['ref']}</b> — {s['source']}, p.{s['page']}</summary>\n\n"
                   f"{s['text']}\n\n</details>")
    return "\n".join(out)


# ------------------------------------------------------------------ calculator form

def unit_choices(faction_label: str | None, all_label: str) -> list[tuple[str, str]]:
    fac = None if not faction_label or faction_label == all_label else faction_label
    return stats.unit_choices(fac)


def unit_setup(unit_value: str | None, phase: str, models: int | None = None) -> dict:
    """Model range, weapon checkbox choices (default loadout pre-ticked, counts scaled to `models`) and leaders."""
    if not unit_value:
        return {"min": 1, "max": 20, "models": None, "choices": [], "selected": [], "leaders": [], "rows": [],
                "wargear": [], "sizes": [], "model_counts": {}}
    name, faction = stats.split_unit_value(unit_value)
    opts = combat.unit_options(name, faction, _num(models))   # snaps to a legal size; loadout counts for it
    n = opts["size"]
    weapons = opts["melee"] if phase == "Fight" else opts["ranged"]
    # 24.07: non-MONSTER/VEHICLE models fire either their close-quarters/pistol weapons or their other guns, so
    # pistols start unticked when the unit has other ranged weapons in its loadout.
    has_other_guns = any(w["default_count"] and not w["close_quarters"] for w in weapons)
    skip_pistols = phase != "Fight" and has_other_guns and not opts["monster_or_vehicle"]
    choices, selected, rows = [], [], []
    for w in weapons:
        count = w["default_count"]
        label = f"{count}x {w['name']}" if count else f"1x {w['name']}"
        choices.append(label)
        fire = bool(count) and not (skip_pistols and w["close_quarters"])
        if fire:
            selected.append(label)
        # weapon-count table rows: [count to fire, weapon, default-loadout count]
        rows.append([count if fire else 0, w["name"], count])
    return {"min": opts["min_models"], "max": opts["max_models"], "models": n, "choices": choices,
            "selected": selected, "leaders": opts["leaders"], "rows": rows, "wargear": opts["wargear"],
            "sizes": opts["sizes"], "model_counts": opts["model_counts"]}


def size_info(s: dict) -> str | None:
    """Help text under a 'Models in unit' field, e.g. 'Full strength: 10 or 20 models (fewer = casualties)'."""
    return f"Full strength: {combat.sizes_text(s['sizes'])} (fewer = casualties)" if s.get("sizes") else None


def clamp_models(unit_value: str | None, models) -> dict:
    """Limit a typed model count to 1..the unit's full strength. Returns {"value", "changed", "note"}.
    Fewer models than the smallest starting size are allowed (casualties). An empty field stays empty (= the
    unit's minimum size). Done in code, not with the number field's own minimum/maximum: Gradio rejects an
    out-of-range or empty field before our code runs."""
    n = _num(models)
    if not unit_value or n is None:
        return {"value": n, "changed": False, "note": None}
    name, faction = stats.split_unit_value(unit_value)
    try:
        sizes = combat.unit_sizes(combat._datasheet(name, faction)["id"])
    except LookupError:
        return {"value": n, "changed": False, "note": None}
    capped = combat.capped_size(sizes, n)
    if capped == n:
        return {"value": n, "changed": False, "note": None}
    why = (f"more than {name} can have ({capped} at full strength)" if n > capped else "fewer than 1")
    return {"value": capped, "changed": True, "note": f"{n} is {why}; using {capped}."}


def loadout_warnings(unit_value: str | None, phase: str, models, table) -> list[str]:
    """Wargear-limit warnings for the weapon-count table (warnings only - counts are never capped)."""
    if not unit_value or table is None:
        return []
    s = unit_setup(unit_value, phase, models)
    defaults = {r[1]: r[2] for r in s["rows"]}
    rows = []
    for row in (table.values.tolist() if hasattr(table, "values") else table) or []:
        if isinstance(row, str) or len(row) < 2 or str(row[1]).strip() not in defaults:
            continue
        try:
            n = int(float(row[0]))
        except (TypeError, ValueError):
            continue
        rows.append((str(row[1]).strip(), n, defaults[str(row[1]).strip()] or 0))
    # Limits like "for every 10 models" depend on the size the unit started at, not on its casualties: assume the
    # smallest full-strength size it could have started at (15 Krieg left -> a 20-model unit).
    now = s["models"] or 1
    start = combat.starting_size(s["sizes"], now) if s["sizes"] else now
    warn = combat.loadout_warnings(s["wargear"], start, rows, s["model_counts"])
    if start != now:
        warn = [f"{w} (Limits for a unit that started with {start} models.)" for w in warn]
    return warn


def warnings_list_markdown(warnings: list[str]) -> str:
    return "\n".join(f"⚠ {w}  " for w in warnings)


WEAPON_HEADERS = ["Count", "Weapon", "Default loadout"]


def weapons_from_table(table) -> list[str]:
    """Weapon specs ("2 Meltagun") from the weapon-count table (a DataFrame or list of rows), or pass through a
    list of spec strings. Rows with a count of 0 or less are not fired; counts are free-form (not capped by
    wargear rules)."""
    if table is None:
        return []
    if isinstance(table, list) and all(isinstance(x, str) for x in table):
        return table
    rows = table.values.tolist() if hasattr(table, "values") else table
    specs = []
    for row in rows or []:
        if len(row) < 2 or not str(row[1]).strip():
            continue
        try:
            n = int(float(row[0]))
        except (TypeError, ValueError):
            continue
        if n > 0:
            specs.append(f"{n} {str(row[1]).strip()}")
    return specs


def _is_specs(x) -> bool:
    """A plain list of weapon specs ("1x Lascannon") rather than a count table (nothing to check)."""
    return x is None or (isinstance(x, list) and all(isinstance(i, str) for i in x))


def wargear_markdown(wargear: list[str]) -> str:
    if not wargear:
        return "_No wargear options on this datasheet._"
    return "\n".join(f"- {w}" if not w.lstrip().startswith("-") else w for w in wargear)


def leader_setup(attacker_value: str | None, leader: str | None, phase: str) -> dict:
    """Weapons for a leader attached to the attacker: count-table rows (default loadout filled in), plus the
    same choices/selected lists as unit_setup."""
    if not attacker_value or not leader or leader == "None":
        return {"choices": [], "selected": [], "rows": [], "wargear": []}
    _, faction = stats.split_unit_value(attacker_value)
    return unit_setup(f"{leader}||{faction or ''}", phase, None)


def _num(v):
    if v in (None, "", 0) or (isinstance(v, float) and v != v):
        return None
    return int(v)


def run_calculation(attacker_value: str, attacker_models, weapons: list[str], extra_weapons: str,
                    target_value: str, target_models, leader: str | None, phase: str,
                    charged: bool, stationary: bool, cover: bool, objective: bool, indirect: bool, distance,
                    hit_mod, wound_mod, save_mod, ap_mod, damage_mod, attacks_mod, strength_mod,
                    reroll_hits: str, reroll_wounds: str, crit_on, target_fnp,
                    use_abilities: list[str] | None = None, ignore_abilities: list[str] | None = None,
                    attacker_leader: str | None = None, leader_weapons: list[str] | None = None) -> dict:
    """Run the attack calculator from form values. Returns attack_analysis()'s dict (ok=False on problems)."""
    if not attacker_value or not target_value:
        return {"ok": False, "error": "pick_units"}
    a_name, a_fac = stats.split_unit_value(attacker_value)
    t_name, t_fac = stats.split_unit_value(target_value)
    specs = weapons_from_table(weapons)
    specs += [s.strip() for s in re.split(r"[,;\n]", extra_weapons or "") if s.strip()]
    lead = attacker_leader if attacker_leader and attacker_leader not in ("None", "") else None
    lead_specs = weapons_from_table(leader_weapons) if lead else []
    if not specs and not lead_specs:
        return {"ok": False, "error": "No weapons selected."}
    # Check the model counts again (the field may not have been left yet) and the loadouts against wargear limits
    size_notes = []
    a_clamp, t_clamp = clamp_models(attacker_value, attacker_models), clamp_models(target_value, target_models)
    for c in (a_clamp, t_clamp):
        if c["changed"]:
            size_notes.append(c["note"])
    attacker_models, target_models = a_clamp["value"], t_clamp["value"]
    warn = [] if _is_specs(weapons) else loadout_warnings(attacker_value, phase, attacker_models, weapons)
    if lead and not _is_specs(leader_weapons):
        _, fac = stats.split_unit_value(attacker_value)
        warn += [f"{lead}: {w}" for w in loadout_warnings(f"{lead}||{fac or ''}", phase, None, leader_weapons)]
    try:
        a = combat.attack_analysis(
            a_name, t_name, specs, a_fac, t_fac, _num(attacker_models), _num(target_models),
            leader if leader and leader not in ("None", "") else None, _num(target_fnp), None,
            use_abilities or None, ignore_abilities or None, bool(objective),
            phase=phase.lower(), charged=bool(charged), stationary=bool(stationary), cover=bool(cover),
            indirect=bool(indirect), distance=_num(distance),
            hit_mod=_num(hit_mod) or 0, wound_mod=_num(wound_mod) or 0, save_mod=_num(save_mod) or 0,
            ap_mod=_num(ap_mod) or 0, damage_mod=_num(damage_mod) or 0, attacks_mod=_num(attacks_mod) or 0,
            strength_mod=_num(strength_mod) or 0,
            reroll_hits=(reroll_hits or "none").lower(), reroll_wounds=(reroll_wounds or "none").lower(),
            crit_hit_on=_num(crit_on) or 6,
            attacker_leader=lead, leader_weapons=lead_specs if lead else None)
    except (LookupError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    a["size_notes"], a["loadout_warnings"] = size_notes, warn
    return a


def summary_markdown(mode: str, a: dict) -> str:
    if not a.get("ok"):
        err = a.get("error", "")
        return f'<div class="wh-warning">{t(mode, err) if err == "pick_units" else err}</div>'
    groups = "; ".join(f"{g['count']}× {g['name']} (T{g['T']} Sv{g['Sv']}+"
                       + (f" InSv{g['InSv']}+" if g["InSv"] else "") + (f" FNP{g['FNP']}+" if g["FNP"] else "")
                       + f" W{g['W']})" for g in a["groups"])
    at_least = " · ".join(f"≥{k}: {p:.0%}" for k, p in a["at_least"].items() if p >= 0.005)
    led = (f" led by **{a['attacker_leader']}**" if a.get("attacker_leader") else "")
    lines = [
        f"### {a['mean_killed']:.2f} of {a['target_models']} models destroyed on average",
        f"**Chance to wipe the unit:** {a['wipe']:.0%}  ·  **Wounds lost (avg):** {a['mean_wounds_lost']:.1f}",
        f"**Chance of at least N destroyed:** {at_least}",
        "",
        f"**{a['attacker']}** ({a['attacker_models']} model{'s' if a['attacker_models'] != 1 else ''}){led} → "
        f"**{a['target']}**: {groups}",
        f"**Weapons:** " + "; ".join(f"{w['count']}× {w['profile']}" for w in a["weapons"]),
        f"**Situation:** " + ("; ".join(a["situation"]) or "no modifiers"),
    ]
    for n in a.get("size_notes", []):
        lines.append(f"_Note: {n}_")
    for w in a.get("loadout_warnings", []):
        lines.append(f"_⚠ Loadout check (warning only, the calculation used your counts): {w}_")
    for n in a.get("notes", []):
        if not n.startswith("Weapons: default loadout"):
            lines.append(f"_Note: {n}_")
    if a.get("hazard_rolls"):
        lines.append(f"_[HAZARDOUS]: the attacker then makes {a['hazard_rolls']} hazard roll(s)._")
    return "\n\n".join(lines)


# Category order for the casualty chart's x-axis. The labels are text, and the chart would otherwise sort them
# alphabetically (0, 1, 10, 11, ..., 2). Set once when the chart is created, never sent with new data (see
# the y_lim note in app.py).
CASUALTY_ORDER = [str(i) for i in range(501)]


def distribution_frame(a: dict) -> pd.DataFrame:
    if not a.get("ok"):
        return pd.DataFrame({"Models destroyed": [], "Chance (%)": []})
    return pd.DataFrame({"Models destroyed": [str(k) for k in a["killed_dist"]],
                         "Chance (%)": [round(100 * v, 1) for v in a["killed_dist"].values()]})


def per_weapon_frame(a: dict) -> pd.DataFrame:
    cols = ["Weapon", "Attacks", "Hits", "Wounds", "Failed saves", "Wounds inflicted", "Models destroyed"]
    if not a.get("ok"):
        return pd.DataFrame(columns=cols)
    return pd.DataFrame([[r["weapon"], r["attacks"], r["hits"], r["wounds"], r["unsaved"], r["damage"], r["kills"]]
                         for r in a["per_weapon"]], columns=cols)


def ability_choices(a: dict) -> tuple[list[str], list[str], list[str]]:
    """(abilities that could be forced on, abilities currently applied, applied abilities to keep ticked).
    Names are unique ability names."""
    unknown, applied = [], []
    for e in a.get("abilities", []):
        if e["status"] == "unknown" and e["ability"] not in unknown:
            unknown.append(e["ability"])
        if e["status"] == "applied" and e["ability"] not in applied:
            applied.append(e["ability"])
    unknown = [u for u in unknown if u not in applied or any(
        e["ability"] == u and e["status"] == "unknown" for e in a.get("abilities", []))]
    return unknown, applied, []


def abilities_markdown(mode: str, a: dict) -> str:
    rows = {"applied": [], "unknown": [], "not_applicable": [], "ignored": []}
    for e in a.get("abilities", []):
        rows.setdefault(e["status"], []).append(e)
    out = []
    labels = {"applied": "Applied", "unknown": "Not applied – depends on something not stated",
              "not_applicable": "Doesn't apply here", "ignored": "Left out by you"}
    for status in ("applied", "unknown", "not_applicable", "ignored"):
        if rows[status]:
            out.append(f"**{labels[status]}**\n")       # blank line keeps the heading out of the previous list
            for e in rows[status]:
                why = f" — _{e['reason']}_" if e["reason"] else ""
                out.append(f"- {e['side']}: **{e['ability']}** ({e['effects']}){why}")
            out.append("")
    return "\n".join(out).strip() if out else "_No datasheet abilities affect this attack._"
