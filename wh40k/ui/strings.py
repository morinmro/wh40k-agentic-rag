"""Every user-facing piece of GUI text, in two voices: an in-universe "knowledge terminal" and plain wording.

Rules for both voices: anything the user needs to act on (answers, numbers, errors, citations) stays plainly
readable; the terminal voice only re-words labels, headers and progress messages. All flavour text here is
original homage writing - no Games Workshop text, logos or artwork.
"""
from __future__ import annotations

import random

TERMINAL, PLAIN = "Terminal", "Plain"
MODES = [TERMINAL, PLAIN]

STRINGS: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------- page
    "title": {TERMINAL: "++ COGITATOR KNOWLEDGE TERMINAL ++",
              PLAIN: "Warhammer 40,000 Rules Assistant"},
    "subtitle": {TERMINAL: "Datavault access granted. Query the codices of war, and the Machine Spirit shall answer.",
                 PLAIN: "Ask rules questions or calculate attacks (11th edition core rules + unit data)."},
    "mode_label": {TERMINAL: "Display mode", PLAIN: "Display mode"},
    "tab_chat": {TERMINAL: "VOX-QUERY", PLAIN: "Chat"},
    "tab_calc": {TERMINAL: "BALLISTIC CALCULUS", PLAIN: "Attack calculator"},

    # ------------------------------------------------------------- status
    "status_online": {TERMINAL: "MACHINE SPIRIT: AWAKE", PLAIN: "Model online"},
    "status_offline": {TERMINAL: "MACHINE SPIRIT: SILENT", PLAIN: "Model offline"},
    "status_gpu": {TERMINAL: "{gpu} on cogitator core", PLAIN: "{gpu}"},
    "ollama_down": {
        TERMINAL: "The Machine Spirit does not answer. Start Ollama (`ollama serve`) and reload. "
                  "The ballistic calculus still works without it.",
        PLAIN: "Ollama isn't reachable, so the chat can't answer. Start it with `ollama serve` and reload the page. "
               "The attack calculator works without it."},
    "model_missing": {TERMINAL: "Model `{model}` is not installed. Run `ollama pull {model}`.",
                      PLAIN: "Model `{model}` isn't installed. Run `ollama pull {model}`."},
    "data_missing": {
        TERMINAL: "The datavaults are empty: {what}. Run `python build.py` to sanctify them.",
        PLAIN: "Data not built yet: {what}. Run `python build.py`."},

    # ------------------------------------------------------------- chat
    "ask_placeholder": {TERMINAL: "Enter query for the Machine Spirit...",
                        PLAIN: "Ask a rules question, or describe an attack..."},
    "ask_button": {TERMINAL: "TRANSMIT", PLAIN: "Ask"},
    "new_chat": {TERMINAL: "PURGE LOG", PLAIN: "New conversation"},
    "careful": {TERMINAL: "Deep cogitation (slower)", PLAIN: "Careful mode (slower)"},
    "careful_info": {TERMINAL: "The Machine Spirit reasons at length before answering.",
                     PLAIN: "The model reasons before answering: often more accurate, 2-3x slower."},
    "chat_label": {TERMINAL: "VOX LOG", PLAIN: "Conversation"},
    "model_label": {TERMINAL: "Machine Spirit (model)", PLAIN: "Model"},
    "model_info": {TERMINAL: "Installed cogitator cores able to wield tools",
                   PLAIN: "Installed Ollama models that support tool calling"},
    "examples_label": {TERMINAL: "Sample queries", PLAIN: "Examples"},
    "thinking": {TERMINAL: "Contemplating...", PLAIN: "Thinking..."},
    "waiting": {TERMINAL: "Awaiting the Machine Spirit...", PLAIN: "Working..."},
    "sources_title": {TERMINAL: "CITED CANON", PLAIN: "Rules cited in the last answer"},
    "sources_none": {TERMINAL: "No canon was cited.", PLAIN: "No rules sections were cited."},
    "calc_panel_title": {TERMINAL: "BALLISTIC CALCULUS RESULT", PLAIN: "Calculation in the last answer"},
    "calc_panel_none": {TERMINAL: "No ballistic calculus was performed.",
                        PLAIN: "The last answer didn't use the attack calculator."},
    "exact_figures": {TERMINAL: "Calculator output (exact figures)", PLAIN: "Calculator output (exact figures)"},
    "error_answer": {TERMINAL: "The cogitation failed: {error}", PLAIN: "Something went wrong: {error}"},

    # ------------------------------------------------------------- progress steps (per tool)
    "step_get_unit_datasheet": {TERMINAL: "Consulting the datavaults: {arg}", PLAIN: "Looking up datasheet: {arg}"},
    "step_search_rules": {TERMINAL: "Searching the rule-scrolls: {arg}", PLAIN: "Searching rules: {arg}"},
    "step_get_rule_section": {TERMINAL: "Retrieving canon section {arg}", PLAIN: "Opening rules section {arg}"},
    "step_search_stratagems": {TERMINAL: "Sifting the stratagem archives: {arg}", PLAIN: "Searching stratagems: {arg}"},
    "step_search_abilities": {TERMINAL: "Cross-referencing ability codices: {arg}", PLAIN: "Searching abilities: {arg}"},
    "step_get_detachment": {TERMINAL: "Retrieving battle doctrine: {arg}", PLAIN: "Looking up detachment: {arg}"},
    "step_calculate_attack": {TERMINAL: "Invoking the ballistic calculus: {arg}", PLAIN: "Running attack calculator: {arg}"},
    "step_query_database": {TERMINAL: "Interrogating the cogitator archive", PLAIN: "Querying the unit database"},
    "step_agent": {TERMINAL: "Correcting cogitation path: {arg}", PLAIN: "Nudging the model: {arg}"},
    "step_hints": {TERMINAL: "Parsing battlefield conditions: {arg}", PLAIN: "Read from your question: {arg}"},
    "step_other": {TERMINAL: "Executing rite {name}", PLAIN: "Running {name}"},

    # ------------------------------------------------------------- calculator
    "calc_intro": {TERMINAL: "Designate attacker and target. The calculus runs ten thousand engagements in an instant.",
                   PLAIN: "Pick an attacker and a target. Results come from 10,000 simulated attack sequences "
                          "(no language model involved, about a second)."},
    "attacker": {TERMINAL: "ATTACKER", PLAIN: "Attacker"},
    "target": {TERMINAL: "TARGET", PLAIN: "Target"},
    "faction_filter": {TERMINAL: "Faction filter", PLAIN: "Faction (filters the unit list)"},
    "all_factions": {TERMINAL: "All factions", PLAIN: "All factions"},
    "unit": {TERMINAL: "Unit designation", PLAIN: "Unit"},
    "models": {TERMINAL: "Models in unit", PLAIN: "Number of models"},
    "leader": {TERMINAL: "Attached leader", PLAIN: "Attached leader (optional)"},
    "no_leader": {TERMINAL: "None", PLAIN: "None"},
    "leader_weapons": {TERMINAL: "Leader's armaments (edit the counts)",
                       PLAIN: "Leader's weapons - edit the Count column (0 = don't fire)"},
    "swap": {TERMINAL: "⇄ Exchange attacker and target", PLAIN: "⇄ Swap attacker and target"},
    "phase": {TERMINAL: "Engagement type", PLAIN: "Phase"},
    "phase_shooting": {TERMINAL: "Shooting", PLAIN: "Shooting"},
    "phase_fight": {TERMINAL: "Fight", PLAIN: "Fight"},
    "weapons": {TERMINAL: "Armaments to fire (edit the counts)",
                PLAIN: "Weapons to fire - edit the Count column (0 = don't fire)"},
    "wargear_title": {TERMINAL: "Wargear options (from the datasheet)",
                      PLAIN: "Wargear options from the datasheet (counts over these limits get a warning)"},
    "extra_weapons": {TERMINAL: "Additional armaments", PLAIN: "Other weapons (optional)"},
    "extra_weapons_info": {TERMINAL: "e.g. 2 plasma gun, 1 meltagun", PLAIN: "e.g. 2 plasma gun, 1 meltagun"},
    "situation": {TERMINAL: "BATTLEFIELD CONDITIONS", PLAIN: "Situation"},
    "charged": {TERMINAL: "Attacker charged", PLAIN: "Attacker charged this turn"},
    "stationary": {TERMINAL: "Attacker held position", PLAIN: "Attacker stationary (moved 3\" or less)"},
    "cover": {TERMINAL: "Target in cover", PLAIN: "Target has benefit of cover"},
    "objective": {TERMINAL: "Contested objective", PLAIN: "Fight is on/around an objective"},
    "indirect": {TERMINAL: "Indirect fire", PLAIN: "Indirect fire (target not visible)"},
    "distance": {TERMINAL: "Range to target (inches)", PLAIN: "Distance to target in inches (optional)"},
    "advanced": {TERMINAL: "ADVANCED RITES (stratagems, auras, other modifiers)",
                 PLAIN: "Advanced modifiers (stratagems, auras, detachment rules)"},
    "calculate": {TERMINAL: "COMMENCE CALCULUS", PLAIN: "Calculate"},
    "recalculate": {TERMINAL: "RECALCULATE", PLAIN: "Recalculate with these abilities"},
    "abilities_use": {TERMINAL: "Also apply (condition not stated)",
                      PLAIN: "Also apply these abilities (their condition isn't covered by the options above)"},
    "abilities_ignore": {TERMINAL: "Exclude", PLAIN: "Leave out these applied abilities"},
    "calc_result_title": {TERMINAL: "CALCULUS RESULT", PLAIN: "Result"},
    "dist_title": {TERMINAL: "Probability of casualties", PLAIN: "Chance of destroying N models"},
    "per_weapon_title": {TERMINAL: "Per-armament breakdown (averages)", PLAIN: "Per weapon (averages)"},
    "full_report": {TERMINAL: "Full calculus log", PLAIN: "Full calculator report"},
    "pick_units": {TERMINAL: "Designate both attacker and target.", PLAIN: "Pick both an attacker and a target."},
}

# Original homage lines in the spirit of an in-universe terminal greeting.
THOUGHTS = [
    "Knowledge unverified is knowledge unproven. Check the cited canon.",
    "The dice are fickle; the probabilities are not.",
    "A rule half-remembered is a battle half-lost.",
    "Measure twice. Charge once.",
    "Every datasheet is a prayer; read it in full.",
    "Trust the calculus, but read its assumptions.",
    "Starting Strength counts every soul that began the battle.",
    "The Machine Spirit answers best when the question is precise.",
]

BOOT_LINES = [
    "INITIALISING COGITATOR ARRAY ......... OK",
    "LOADING DATAVAULT INDICES ............ OK",
    "VERIFYING RULE-SCROLL CHECKSUMS ...... OK",
    "MACHINE SPIRIT HANDSHAKE ............. {status}",
]


def t(mode: str, key: str, **fmt) -> str:
    """Text for `key` in the given mode (falls back to plain wording)."""
    entry = STRINGS[key]
    text = entry.get(mode) or entry[PLAIN]
    return text.format(**fmt) if fmt else text


def thought() -> str:
    return random.choice(THOUGHTS)


def step_title(mode: str, tool: str, arg: str = "") -> str:
    key = f"step_{tool}"
    if key in STRINGS:
        return t(mode, key, arg=arg, name=tool).rstrip(": ")
    return t(mode, "step_other", name=tool)
