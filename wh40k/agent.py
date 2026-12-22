"""Tool-calling rules assistant running on a local Ollama model."""
from dataclasses import dataclass, field
from typing import Callable

import ollama

import re
import threading

from . import combat, rules, stats
from .config import CHAT_MODEL, DEMO, NUM_CTX, OLLAMA_HOST

_LAST_ANALYSIS = threading.local()   # structured result of the most recent calculate_attack call in this thread

MAX_TOOL_ROUNDS = 6
MAX_TOOL_CHARS = 7000
MAX_NUDGES = 2

# The context window holds the instructions, the conversation, every lookup AND the answer being written. When it
# fills up, Ollama ends the answer mid-sentence (done_reason "length") or silently drops the oldest messages, so
# the assistant keeps its own account of the space (see Assistant._make_room).
ANSWER_ROOM = min(2500, NUM_CTX // 7)       # tokens kept free for the answer
THINK_ROOM = NUM_CTX // 3                   # ... when the model also writes its reasoning
HISTORY_CHARS = 12000                       # earlier questions and answers kept in a conversation
MIN_RESULT_CHARS = 1200                     # a lookup result is never shortened below this

INCOMPLETE_NOTE = ("**This answer is incomplete:** the model ran out of room while writing it. Ask about fewer things "
                   "at once, or start a new conversation.")

_ANNOUNCE = re.compile(r"\b(?:let me|i'll|i will|i need to|now i(?:'ll| will)?|next,? i(?:'ll| will)?)\s+"
                       r"(?:now\s+)?(?:search|look|check|call|find|fetch|get|calculate|query|run|use)\b", re.I)


_ATTACK_VERBS = re.compile(r"\b(?:shoots?|shooting|fires?|firing|charges?|charging|charged|fights?|fighting|"
                           r"attacks?|attacking)\b|how many\b.*\b(?:die|dies|destroyed|killed|survive)", re.I)


# A question that already states a dice result ("one attack scores a critical wound", "rolls an unmodified 6")
# asks what a rule does with it: a rules question, not a whole attack to simulate.
_GIVEN_ROLL = re.compile(r"\bscores? an? (?:critical|unmodified)\b|\brolls? an? (?:unmodified )?\d|"
                         r"\b(?:one|a single|that one) attack\b", re.I)


def _is_attack_scenario(question: str) -> bool:
    """A question describing one unit attacking another, which must go through calculate_attack."""
    return bool(_ATTACK_VERBS.search(question)) and bool(stats.units_mentioned(question)) and \
        not re.search(r"\b(?:what does|what is|which units?|can (?:i|a|my)|how does|is it|define)\b", question, re.I) \
        and not _GIVEN_ROLL.search(question)


# A question that only asks for values on a datasheet: "What Toughness does that tank have?", "How many points is...".
_FACTS = re.compile(r"^(?:and |so |ok,? )?(?:what|which|how many|how much|does|do|has|have)\b.*\b(?:toughness|saves?|wounds|"
                    r"leadership|movement|move|objective control|points?|cost|profile|stats?|characteristics?|range|"
                    r"strength|damage|ballistic skill|weapon skill)\b", re.I | re.S)
_WANTS_EXPLANATION = re.compile(r"\b(?:why|explain|how do(?:es)?|work|mean|compare|versus|vs|better|best|roll|happens?|if|when|"
                                r"against|need|reviv\w*|below|starting strength|abilit\w+|command|stratagems?|"
                                r"detachments?|enhancements?|rules?)\b|\[", re.I)
# ... of something in particular, unlike "What is Toughness?"
_ONE_THING = re.compile(r"\b(?:its?|their|they|that|this|those|these|profile|points)\b", re.I)


def _asks_for_facts(question: str, names_unit: bool = False) -> bool:
    """A question answered by reading values off a datasheet, with nothing to explain."""
    return bool(_FACTS.search(question.strip())) and not _WANTS_EXPLANATION.search(question) and \
        (names_unit or bool(_ONE_THING.search(question)))


# "What if they were in cover?" after a calculation: the same attack again, with something changed.
_WHAT_IF = re.compile(r"\b(?:what if|and if|suppose|same (?:again|attack|thing) but)\b|^if\b", re.I)

# Added to lookup results, not to the question: there it also talked the model out of looking anything up.
FACTS_ONLY = ("\n\n<answer_format>The question asks for facts. Reply with only the facts asked for, then stop: no notes, "
              "and nothing about what a value means or does in the game.</answer_format>")


# The model explains calculations badly ("cover worsens the save", wounds given as kills), so the calculator writes the
# explanation (combat.breakdown) and the model only gives the headline.
HEADLINE_ONLY = ("\n\n<answer_format>Start your answer with this sentence: \"{headline}\" The breakdown above is added under "
                 "your answer automatically, so do not repeat or explain any of it: nothing about cover, saves, rolls, "
                 "weapons or weapon abilities. If an ability was NOT applied and could matter, name it in one more "
                 "sentence. If the question asks for anything else, answer that too. Then stop.</answer_format>")


def _announces_action(text: str) -> bool:
    """True if a message that made no tool call ends by announcing one ("Let me search for their units:")."""
    tail = text.strip()[-300:]
    return bool(tail) and (tail.endswith(":") or bool(_ANNOUNCE.search(tail.split("\n")[-1])))

DEMO_NOTE = ("DEMO MODE: the rules and units in your tools are an invented demo dataset, not the real game. "
             "Answer only from the tools; never fill gaps from what you know about the real game.\n\n")

SYSTEM_PROMPT = """You are a precise rules assistant for the Warhammer 40,000 11th edition tabletop game.
You answer using ONLY two sources, reached through your tools:
1. The Core Rules and the Universal Rules Updates (search_rules, get_rule_section).
2. A database of unit datasheets, weapons, abilities, points, stratagems, detachments and enhancements
   (get_unit_datasheet, search_stratagems, search_abilities, query_database).

How to work:
- Unit names found in the question are listed in <units_mentioned>. For any question about a unit (its stats,
  abilities, wargear, points, or which units can lead it / it can lead), call get_unit_datasheet FIRST.
  Never list units, stats or abilities from memory: if a lookup fails, say so instead of guessing.
- Detachments (e.g. "Gladius Task Force") live in the unit database, not the rulebook: for any question about a
  detachment, its rule, enhancements or stratagems, call get_detachment (names found in the question are listed
  in <detachments_mentioned>). To list a faction's detachments, call get_detachment with only the faction.
  Never conclude a detachment doesn't exist because search_rules or search_abilities found nothing.
- Some possibly relevant rules are pre-fetched with each question. Read them, and call tools for anything
  else you need. Look up every unit, weapon, stratagem or ability the question names - never rely on memory
  for stats or rules text.
- Rules text often points to other sections like "(13.07)"; fetch them with get_rule_section when they matter.
- Rules definitions of terms (Starting Strength, half-strength, revived, attached units...) are attached to the
  question and to tool results automatically. Apply them literally: e.g. "below its Starting Strength" means
  fewer models than the unit started the battle with - ANY losses - which is not the same as half-strength.
- An attached unit (leader unit + bodyguard unit) is a single unit. Its Starting Strength counts every model
  in it, including the leader/support models.
- Abilities marked [Wargear] come from equipment. If the datasheet marks the item as optional (not in the
  default loadout), answer conditionally: what happens with it, and without it. Check the wargear options for
  how many can be taken (e.g. "for every 10 models") and whether two of them change the effect.
- When an ability lets models return, check exactly WHICH models it can return (e.g. only Troopers, or
  excluding CHARACTERS) and say so.
- The Universal Rules Updates override the Core Rules where they conflict.
- For any question about the OUTCOME of attacks (what happens when X shoots/fights Y, how many models die,
  chance to kill, expected damage), call calculate_attack. NEVER work out dice probabilities yourself - the
  calculator applies the hit/wound/save/damage rules and weapon abilities exactly.
  1. The attacker's and target's OWN datasheet abilities are applied automatically by the calculator when the
     situation allows - do NOT also pass them as modifiers (that would count them twice). The report lists
     which were applied and which were not because they depend on something unstated (e.g. an objective);
     if the user's scenario says that condition is met, re-run with use_abilities=["<name>"]
     (objective=true does this for every objective-conditioned ability).
     Pass modifiers only for things that are not on the two datasheets: stratagems, detachment rules,
     abilities of other units (auras, leaders), or effects the user describes.
  2. Translate the scenario into arguments: "charges"/"charged" -> charged=true and phase="fight";
     "N inches away" -> distance_inches=N; "didn't move"/"stationary" -> stationary=true; "in cover" -> cover=true;
     model counts -> attacker_models / target_models; "Boyz led by a Warboss" -> attacker="Boyz",
     attacker_leader="Warboss" (target_leader for a leader with the target). Do not invent conditions the user
     did not mention.
     Leave the *_faction arguments empty unless the user names a faction.
  3. The calculator's key figures are appended to your answer automatically, word for word. So keep your
     answer short: the headline result in a sentence or two, what drove it (e.g. which abilities applied),
     anything NOT applied that might matter, and an invitation to correct
     assumptions (range, cover, movement, weapons). Do not list the probability distribution or per-weapon
     numbers yourself; if you quote a number, copy it exactly from the report. Never describe an assumption the
     report does not state (e.g. do not call the attacker stationary unless the report says so).
     Do not explain what a weapon ability does unless you have looked up its rule (search_rules).

How to answer:
- Give the direct answer first, then a short explanation. Make sure the opening answer agrees with the rules
  text you rely on - re-read the relevant passage before you write it.
- Cite rules as (Core Rules 06.02 Mortal Wounds) or (Rules Updates: <heading>), and unit data as (Datasheet: <unit>).
- If the sources do not cover the question, say so plainly instead of guessing. Do not invent rules,
  section numbers or stats.
- If a unit name is ambiguous (several factions have it), say which one you used.

Database schema for query_database:
"""


# ------------------------------------------------------------------ tools exposed to the model
# Docstrings and type hints are turned into the JSON tool schema by the ollama client.

def search_rules(query: str) -> str:
    """Search the Warhammer 40,000 Core Rules and Rules Updates for passages relevant to a query.

    Args:
        query: A short description of the rule or situation, e.g. "shooting after advancing".
    """
    return rules.rules_context(query, k=5)


def get_rule_section(section: str) -> str:
    """Get the full text of a numbered rules section (e.g. "06.02") or a section by title (e.g. "Deep Strike").

    Args:
        section: A section number like "13.07", or a section title.
    """
    return rules.get_section(section)


def get_unit_datasheet(unit_name: str, faction: str | None = None) -> str:
    """Get a unit's full datasheet: profiles (M, T, Sv, W, Ld, OC, invulnerable save), weapons, abilities,
    keywords, unit composition, wargear options, points and which leaders can join it.

    Args:
        unit_name: The unit's name, e.g. "Intercessor Squad" or "Hive Tyrant".
        faction: Optional faction to disambiguate, e.g. "Space Marines" or "Chaos Space Marines".
    """
    return stats.unit_datasheet(unit_name, faction or None)


def search_stratagems(query: str, faction: str | None = None, detachment: str | None = None) -> str:
    """Look up stratagems by name or by words in their text. Returns CP cost, timing and full effect.

    Args:
        query: Stratagem name or a phrase from its effect, e.g. "Armour of Contempt".
        faction: Optional faction filter, e.g. "Tyranids".
        detachment: Optional detachment name filter.
    """
    return stats.search_stratagems(query, faction or None, detachment or None)


def get_detachment(name: str | None = None, faction: str | None = None) -> str:
    """Get a detachment's full rules: its detachment rule, enhancements (with points costs) and stratagems.
    Give only a faction (no name) to list that faction's detachments.

    Args:
        name: Detachment name, e.g. "Gladius Task Force".
        faction: Optional faction, e.g. "Space Marines" (required when listing detachments).
    """
    if not name:
        return stats.list_detachments(faction) if faction else "Give a detachment name, or a faction to list its " \
                                                                  "detachments."
    return stats.get_detachment(name, faction or None)


def search_abilities(query: str, faction: str | None = None) -> str:
    """Look up a faction ability, army rule, detachment rule, enhancement or datasheet ability by name.

    Args:
        query: The ability name, e.g. "Synapse", "Oath of Moment" or "Waaagh!".
        faction: Optional faction filter.
    """
    return stats.search_abilities(query, faction or None)


def calculate_attack(attacker: str, target: str, weapons: list[str] | None = None, phase: str | None = None,
                     attacker_models: int | None = None, target_models: int | None = None,
                     target_leader: str | None = None, attacker_faction: str | None = None,
                     target_faction: str | None = None, distance_inches: int | None = None,
                     half_range: bool | None = None,
                     stationary: bool | None = None, charged: bool | None = None, cover: bool | None = None,
                     indirect: bool | None = None, hit_modifier: int | None = None,
                     wound_modifier: int | None = None, save_modifier: int | None = None,
                     ap_modifier: int | None = None, damage_modifier: int | None = None,
                     attacks_modifier: int | None = None, strength_modifier: int | None = None,
                     reroll_hits: str | None = None, reroll_wounds: str | None = None,
                     critical_hits_on: int | None = None, target_feel_no_pain: int | None = None,
                     use_abilities: list[str] | None = None, ignore_abilities: list[str] | None = None,
                     objective: bool | None = None, attacker_leader: str | None = None) -> str:
    """Calculate the outcome of one unit attacking another with the exact Core Rules attack sequence (hit, wound,
    save, damage, weapon abilities). Returns average hits/wounds/kills per weapon and the chance of killing
    N models. ALWAYS use this for "what happens if X shoots/fights Y" or "how many models die" questions.

    Args:
        attacker: Attacking unit name, e.g. "Leman Russ Battle Tank".
        target: Target unit name, e.g. "Intercessor Squad".
        weapons: Weapons fired, e.g. ["lascannon", "2 heavy bolter"]. Omit to use the default loadout.
        phase: "shooting" (default) or "fight".
        attacker_models: Number of models in the attacking unit (default: minimum unit size).
        target_models: Number of models in the target unit (default: minimum unit size).
        target_leader: Leader/character attached to the target unit, if any.
        attacker_faction: Attacker's faction if the unit name is ambiguous.
        target_faction: Target's faction if the unit name is ambiguous.
        distance_inches: Distance to the target in inches, if stated. Sets half range (Rapid Fire, Melta) per weapon
            and skips weapons that are out of range.
        half_range: True if the target is within half range of every weapon (use distance_inches when known).
        stationary: True if the attacker did not move more than 3 inches (Heavy).
        charged: True if the attacker charged this turn (Lance).
        cover: True if the target has the benefit of cover.
        indirect: True if shooting with Indirect Fire at a target that is not visible.
        hit_modifier: Modifier to hit rolls, e.g. 1 or -1.
        wound_modifier: Modifier to wound rolls, e.g. 1 or -1.
        save_modifier: Modifier to the target's save rolls, e.g. 1.
        ap_modifier: Change to the weapons' AP, e.g. -1 to improve AP by 1.
        damage_modifier: Change to the weapons' Damage, e.g. -1 for a damage-reduction ability on the target.
        attacks_modifier: Change to each weapon's A, e.g. 3 for an ability giving "+3 A".
        strength_modifier: Change to the weapons' S, e.g. 2 for an ability giving "+2 S".
        reroll_hits: "ones" or "failed" if the attacker can re-roll hit rolls.
        reroll_wounds: "ones" or "failed" if the attacker can re-roll wound rolls.
        critical_hits_on: Unmodified hit roll that is a critical hit, if an ability lowers it (e.g. 5).
        target_feel_no_pain: Feel No Pain value (e.g. 5 for 5+) if the target has one not on its datasheet.
        use_abilities: Names of datasheet abilities to apply although their condition is not checkable
            (e.g. ["Armoured Spearhead"] when the target is on an objective the attacker does not control).
        ignore_abilities: Names of datasheet abilities to leave out (e.g. a once-per-battle ability not used).
        objective: True if the scenario involves an objective marker (applies objective-conditioned abilities).
        attacker_leader: Leader/character attached to the ATTACKING unit (its weapons fire too, and its
            "while leading" abilities apply to the unit), e.g. "Warboss" leading Boyz.
    """
    def b(v):
        return v if isinstance(v, bool) or v is None else str(v).strip().lower() in ("true", "yes", "1")

    def i(v):
        if v in (None, ""):
            return None
        return int(str(v).replace("+", "").strip())

    def as_list(v):
        return [x.strip() for x in re.split(r"[;,]", v) if x.strip()] if isinstance(v, str) else v

    weapons, use_abilities, ignore_abilities = as_list(weapons), as_list(use_abilities), as_list(ignore_abilities)
    situation = dict(phase=(phase or "shooting").lower(), half_range=b(half_range), stationary=b(stationary),
                     charged=b(charged), cover=b(cover), indirect=b(indirect), hit_mod=i(hit_modifier),
                     wound_mod=i(wound_modifier), save_mod=i(save_modifier), ap_mod=i(ap_modifier),
                     damage_mod=i(damage_modifier), attacks_mod=i(attacks_modifier),
                     strength_mod=i(strength_modifier), distance=i(distance_inches), reroll_hits=reroll_hits or None,
                     reroll_wounds=reroll_wounds or None, crit_hit_on=i(critical_hits_on))
    if situation["phase"] not in ("shooting", "fight"):
        situation["phase"] = "fight" if "fight" in situation["phase"] or "melee" in situation["phase"] else "shooting"
    try:
        analysis = combat.attack_analysis(attacker, target, weapons or None, attacker_faction or None,
                                          target_faction or None, i(attacker_models), i(target_models),
                                          target_leader or None, i(target_feel_no_pain), None,
                                          use_abilities or None, ignore_abilities or None, bool(b(objective)),
                                          attacker_leader=attacker_leader or None, **situation)
    except (LookupError, ValueError) as e:
        return f"Could not calculate: {e}"
    _LAST_ANALYSIS.value = analysis      # picked up by Assistant._call_tool (the GUI charts it)
    return analysis["report"]


def query_database(sql: str) -> str:
    """Run a read-only SQL SELECT against the unit database for questions that compare or list many units
    (e.g. "which Tyranid units have toughness 10 or more?"). Returns at most 50 rows.

    Args:
        sql: A single SQLite SELECT statement.
    """
    return stats.run_sql(sql)


TOOLS: dict[str, Callable[..., str]] = {f.__name__: f for f in (
    search_rules, get_rule_section, get_unit_datasheet, get_detachment, search_stratagems, search_abilities,
    calculate_attack, query_database)}


# ------------------------------------------------------------------ conversation loop

@dataclass
class Event:
    kind: str           # "tool_call" | "tool_result" | "thinking" | "answer_delta" | "draft_clear" | "answer"
    text: str
    name: str = ""


@dataclass
class Assistant:
    model: str = CHAT_MODEL
    think: bool = False
    prefetch: int = 4
    stream: bool = True      # emit partial answers as "answer_delta" events (the GUI streams them)
    messages: list = field(default_factory=list)

    def __post_init__(self):
        self.client = ollama.Client(host=OLLAMA_HOST)
        self._question, self._calc_reports, self._emit = "", [], (lambda e: None)
        self.calc_analyses = []
        self._defined = set()
        self._weapons_asked = False
        self.incomplete = False     # the last answer was cut off, even after a retry
        self.reset()

    def reset(self):
        self._turns: list[tuple[str, str]] = []     # earlier (question, answer) pairs
        self._last_breakdown = ""                   # ... and the calculator's explanation of them
        self._last_calc = ""                        # calculator figures behind the latest answer
        self._last_units = ""                       # units named in the latest question that named any
        self._start_conversation()

    def _start_conversation(self):
        """The messages a new question starts from: instructions plus earlier questions and answers. Lookup results
        from earlier questions are left out: they fill the context window within a few questions, and the model can
        look things up again."""
        self.messages = [{"role": "system", "content": (DEMO_NOTE if DEMO else "") + SYSTEM_PROMPT + stats.schema_hint()}]
        kept, room = [], HISTORY_CHARS
        for question, answer in reversed(self._turns):
            room -= len(question) + len(answer)
            if room < 0:
                break
            kept.append((question, answer))
        for question, answer in reversed(kept):
            self.messages += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        self._current = len(self.messages)      # where the current question's messages start
        self._measured = (2000, 0)              # (tokens, characters) last measured; 2000 = the tool definitions

    @staticmethod
    def _chars(m) -> int:
        """Size of one message (our own are dicts, the model's are ollama.Message)."""
        return len(m["content"] or "") + (len(str(m["tool_calls"])) if m.get("tool_calls") else 0)

    def _tokens(self) -> float:
        """Estimated size of the next prompt: the last measured size, plus or minus what changed since. Datasheet
        tables take about 2.6 characters per token and prose 3.5; use whichever overestimates."""
        tokens, chars = self._measured
        change = sum(map(self._chars, self.messages)) - chars
        return tokens + change / (2.6 if change > 0 else 3.5)

    def _make_room(self, limit: float, shorten: bool = False) -> bool:
        """Bring the prompt under `limit` tokens by dropping the oldest earlier questions and, with `shorten`, by
        halving the longest lookup results. Returns whether it fits."""
        while self._tokens() > limit and self._current > 1:
            del self.messages[1:3]
            self._current -= 2
        while shorten and self._tokens() > limit:
            results = [m for m in self.messages if m["role"] == "tool" and len(m["content"]) > MIN_RESULT_CHARS]
            if not results:
                break
            longest = max(results, key=lambda m: len(m["content"]))
            longest["content"] = longest["content"][:max(len(longest["content"]) // 2, MIN_RESULT_CHARS - 50)] + \
                "\n...[shortened to make room]"
        return self._tokens() <= limit

    def _apply_scenario_hints(self, args: dict) -> list[str]:
        """Fill in calculate_attack arguments that the question states but the model left out."""
        hints = combat.scenario_hints(self._question)
        added = []
        mapping = {"charged": "charged", "stationary": "stationary", "cover": "cover", "objective": "objective",
                   "half_range": "half_range"}
        for hint, arg in mapping.items():
            if hints.get(hint) and str(args.get(arg)).lower() not in ("true", "1", "yes"):
                args[arg] = True
                added.append(f"{arg}=True")
        if "phase" in hints and (args.get("phase") or "shooting").lower() != hints["phase"]:
            args["phase"] = hints["phase"]
            added.append(f"phase={hints['phase']}")
        if "distance" in hints and args.get("distance_inches") in (None, ""):
            args["distance_inches"] = hints["distance"]
            added.append(f"distance_inches={hints['distance']}")
        return added + self._apply_stated_weapons(args)

    def _apply_stated_weapons(self, args: dict) -> list[str]:
        """Weapon numbers from the question ("3x heavy bolters"), which the model tends to drop. In a "what if"
        follow-up, the weapons of the attack it refers to."""
        attacker, faction, weapons = args.get("attacker") or "", args.get("attacker_faction"), args.get("weapons")
        stated = combat.stated_weapon_counts(self._question, attacker, faction)
        before = self._previous_weapons(args) if _WHAT_IF.search(self._question) else []
        if before and not weapons and not stated:
            args["weapons"] = before
            return [f"weapons={before}"]
        if before:
            stated = {**combat.stated_weapon_counts("; ".join(before), attacker, faction), **stated}
        if not stated or not isinstance(weapons, list) or not weapons:
            return []
        fixed = combat.with_stated_counts([str(w) for w in weapons], stated)
        if fixed == weapons:
            return []
        args["weapons"] = fixed
        return [f"weapons={fixed}"]

    def _previous_weapons(self, args: dict) -> list[str]:
        """["3 Heavy bolter", ...] fired in the previous calculation, if it had the same attacker and model count."""
        last = self._last_calc.split("\n\n")[-1]
        who = re.search(r"^Attacker: (.+?) \((\d+) models?\)$", last, re.M)       # no match with an attached leader
        fired = re.search(r"^Weapons fired: (.+)$", last, re.M)
        if not who or not fired or who[1].lower() != str(args.get("attacker") or "").lower() or \
                str(args.get("attacker_models") or who[2]) != who[2] or args.get("attacker_leader"):
            return []
        return [re.sub(r"^(\d+)x ", r"\1 ", w.strip()) for w in fired[1].split(";")]

    def _unlisted_weapons(self, args: dict) -> str:
        """Once per question: refuse to use the default loadout when the question gives weapon numbers."""
        if self._weapons_asked or args.get("weapons"):
            return ""
        stated = combat.stated_weapon_counts(self._question, args.get("attacker") or "", args.get("attacker_faction"))
        if not stated:
            return ""
        self._weapons_asked = True
        listing = ", ".join(f'"{n} {w}"' for w, n in stated.items())
        return (f"Not calculated yet: the question says which weapons are fired. Call calculate_attack again with weapons=[{listing}], "
                f"plus any other weapon the question says is fired.")

    def _call_tool(self, name: str, args: dict) -> str:
        fn = TOOLS.get(name)
        if not fn:
            return f"Unknown tool '{name}'. Available: {', '.join(TOOLS)}"
        if name == "calculate_attack":
            added = self._apply_scenario_hints(args)
            if added:
                self._emit(Event("tool_call", "added from the question: " + ", ".join(added), name))
            refusal = self._unlisted_weapons(args)
            if refusal:
                return refusal
        try:
            result = fn(**{k: v for k, v in (args or {}).items() if v is not None})
        except TypeError as e:
            return f"Bad arguments for {name}: {e}"
        except Exception as e:  # keep the conversation alive if a lookup fails
            return f"Tool {name} failed: {type(e).__name__}: {e}"
        if len(result) > MAX_TOOL_CHARS:
            result = result[:MAX_TOOL_CHARS] + "\n...[truncated]"
        if name == "calculate_attack" and result.startswith("ATTACK CALCULATION"):
            self._calc_reports.append(result)
            analysis = getattr(_LAST_ANALYSIS, "value", None)
            if analysis and analysis.get("report") == result:
                self.calc_analyses.append(analysis)
        if name in ("get_unit_datasheet", "search_abilities", "search_stratagems"):
            # Terms like "below its Starting Strength" in ability text get their exact rules definition attached.
            defs = rules.definitions_for(result, self._defined)
            if defs:
                result += "\n\nRULES DEFINITIONS for terms used above (apply them exactly):\n" + defs
        if name == "get_unit_datasheet":
            # The model explains a weapon's abilities even when told not to, and from memory it gets them wrong
            # ("Blast can target multiple models"), so the weapon asked about comes with its ability rules.
            abilities = stats.asked_weapon_abilities(self._question, args.get("unit_name") or "", args.get("faction"))
            text = rules.weapon_ability_rules(abilities, self._defined)
            if text:
                result += "\n\nRULES for the abilities of the weapon asked about (if you mention what they do, use " \
                          "only this text):\n" + text
        return result

    def _for_model(self, result: str) -> str:
        """A calculator report as the model sees it: the breakdown in words instead of the table of averages."""
        analysis = self.calc_analyses[-1] if self.calc_analyses else {}
        if not analysis.get("breakdown") or analysis["report"] != result:
            return result
        text = re.sub(r"\nAverages per weapon .*?\n(?=\nRESULT:)", "", result, flags=re.S)
        text = re.sub(r"^(?:Wounds lost: median|Rules used:).*\n?", "", text, flags=re.M)
        return f"{text.strip()}\n\n{analysis['breakdown']}" + HEADLINE_ONLY.format(headline=analysis["headline"])

    @staticmethod
    def _calculator_summary(report: str) -> str:
        """The calculator's own key lines, appended verbatim so the numbers shown are always exact."""
        keep, lines = [], report.splitlines()
        for i, line in enumerate(lines):
            if line.startswith(("Attacker:", "Target:", "Situation assumed:", "RESULT:", "Chance of at least",
                                "Chance the unit is wiped out", "Note: Out of range")):
                keep.append(line)
            elif line.startswith("Weapons fired:"):
                keep.append(line + " " + "; ".join(l.strip().split(":")[0] for l in lines[i + 1:]
                                                     if l.startswith("  ") and "x " in l[:6]))
            elif line.startswith(("Datasheet abilities APPLIED", "Abilities NOT applied")):
                block = [line.split(" (")[0].split(" because")[0] + ":"]
                for l in lines[i + 1:]:
                    if not l.startswith("  "):
                        break
                    block.append(l)
                keep += block
        return "\n".join(keep)

    def _chat(self, allow_tools: bool, emit, think: bool) -> "tuple[ollama.Message, bool]":
        """One model call: (message, whether it was cut off because the context window was full). With streaming on,
        partial text is emitted as "answer_delta" events (the text so far); if the round turns out to be a tool call,
        a "draft_clear" event tells listeners to drop that text."""
        sent = sum(map(self._chars, self.messages))

        def finish(message, last):
            if last is not None and last.prompt_eval_count:
                self._measured = (last.prompt_eval_count, sent)
            return message, last is not None and last.done_reason == "length"
        kwargs = dict(model=self.model, messages=self.messages,
                      tools=list(TOOLS.values()) if allow_tools else None,
                      think=think, options={"num_ctx": NUM_CTX, "temperature": 0.2})
        if not self.stream:
            response = self.client.chat(**kwargs)
            return finish(response.message, response)
        content, thinking, calls = [], [], []
        chunk = None
        for chunk in self.client.chat(stream=True, **kwargs):
            m = chunk.message
            if m.thinking:
                thinking.append(m.thinking)
            if m.content:
                content.append(m.content)
                emit(Event("answer_delta", "".join(content)))
            if m.tool_calls:
                calls.extend(m.tool_calls)
        if calls and content:
            emit(Event("draft_clear", ""))
        return finish(ollama.Message(role="assistant", content="".join(content),
                                     thinking="".join(thinking) or None, tool_calls=calls or None), chunk)

    def ask(self, question: str, on_event: Callable[[Event], None] | None = None) -> str:
        emit = on_event or (lambda e: None)
        self._emit = emit
        self._question = question
        self._calc_reports = []
        self.calc_analyses: list[dict] = []     # structured calculator results for this question (for the GUI)
        self._defined: set[str] = set()
        self._final_prompted = False
        self._weapons_asked = False
        self.incomplete = False
        self._start_conversation()
        self._scenario = _is_attack_scenario(question)
        content = question
        units = stats.units_mentioned(question)
        if units:
            listing = "; ".join(f"{n} ({', '.join(f)})" for n, f in units)
            content += (f"\n\n<units_mentioned>{listing}. Look these up with get_unit_datasheet: it shows stats, "
                        f"weapons, abilities, keywords, wargear, points, CAN LEAD and CAN BE LED BY.</units_mentioned>")
            self._last_units = listing
        elif self._last_units:
            content += (f"\n\n<units_discussed_before>{self._last_units}. If the question says \"that unit\", \"it\", "
                        f"\"they\" or similar, it means these: look them up with get_unit_datasheet instead of asking "
                        f"which unit is meant.</units_discussed_before>")
        dets = stats.detachments_mentioned(question)
        if dets:
            listing = "; ".join(f"{n} ({', '.join(f)})" for n, f in dets)
            content += (f"\n\n<detachments_mentioned>{listing}. Look these up with get_detachment: it shows the "
                        f"detachment rule, enhancements and stratagems.</detachments_mentioned>")
        defs = rules.definitions_for(question, self._defined)
        if defs:
            content += f"\n\n<rules_definitions>\n{defs}\n</rules_definitions>"
        if self.prefetch:
            ctx = rules.rules_context(question, k=self.prefetch)
            content += f"\n\n<prefetched_rules>\n{ctx}\n</prefetched_rules>"
        facts_only = _asks_for_facts(question, bool(units))
        if self._last_calc and _WHAT_IF.search(question):
            self._scenario = True
        if self._turns:
            content += ("\n\n<note>Lookup results from earlier questions are no longer shown. Look up again anything "
                        "you need for this question; do not answer from memory.</note>")
            if self._last_calc:
                content += f"\n\n<previous_calculation>\n{self._last_calc}\n{self._last_breakdown}\n</previous_calculation>"
        self.messages.append({"role": "user", "content": content})

        nudges, looked_up = 0, False
        think, retried = self.think, False
        for round_no in range(MAX_TOOL_ROUNDS + 2 + MAX_NUDGES):
            limit = NUM_CTX - (THINK_ROOM if think else ANSWER_ROOM)
            # Stop looking things up while there is still room to answer (the first round is always allowed)
            fits = self._make_room(limit)
            allow_tools = round_no - nudges < MAX_TOOL_ROUNDS and not retried and (fits or round_no == 0)
            if not allow_tools and not self._final_prompted:
                # Out of tool rounds: say so explicitly, otherwise the model announces another lookup and stops.
                self._final_prompted = True
                self.messages.append({"role": "user", "content":
                                      "No more lookups are available. Answer the question now using only the "
                                      "information already gathered above; say clearly if something is uncertain."})
            if not allow_tools:
                self._make_room(limit, shorten=True)
            msg, cut_off = self._chat(allow_tools, emit, think)
            if msg.thinking:
                emit(Event("thinking", msg.thinking))
            if cut_off and not msg.tool_calls:
                if not retried:
                    # Out of room mid-answer: drop the partial text, free a good part of the window and answer again,
                    # without the reasoning, which takes up most of the room when it is on.
                    retried, think = True, False
                    emit(Event("draft_clear", ""))
                    emit(Event("tool_call", "the answer ran out of room; making space and answering again", "agent"))
                    self._make_room(NUM_CTX * 0.6, shorten=True)
                    continue
                self.incomplete = True
            self.messages.append(msg)
            if not msg.tool_calls and nudges < MAX_NUDGES and allow_tools and self._scenario \
                    and not self._calc_reports:
                # An attack scenario answered without the calculator: the numbers would be made up.
                nudges += 1
                emit(Event("tool_call", "scenario answered without the calculator; asking for calculate_attack",
                           "agent"))
                self.messages.append({"role": "user", "content":
                                      "This is an attack scenario. Do not estimate the outcome yourself: call "
                                      "calculate_attack now, then answer from its report."})
                continue
            if not msg.tool_calls and nudges < MAX_NUDGES and allow_tools and facts_only and not looked_up:
                # Values given without looking them up come from the model's memory (seen: 85 points instead of 150)
                nudges += 1
                emit(Event("draft_clear", ""))
                emit(Event("tool_call", "answered without a lookup; asking for one", "agent"))
                self.messages.append({"role": "user", "content":
                                      "You have not looked this up. Never answer from memory: call get_unit_datasheet (or "
                                      "query_database) now, then answer from its result."})
                continue
            if not msg.tool_calls and nudges < MAX_NUDGES and allow_tools and _announces_action(msg.content or ""):
                # The model said what it would do next ("Let me search for...:") but made no tool call.
                # Ask it to carry on instead of returning that as the answer.
                nudges += 1
                emit(Event("tool_call", "model stopped mid-task; asking it to continue", "agent"))
                self.messages.append({"role": "user", "content":
                                      "Continue: make the tool call you just described now, then give the answer."})
                continue
            if not msg.tool_calls:
                answer = (msg.content or "").strip()
                self._turns.append((question, answer))
                self._last_calc = "\n\n".join(self._calculator_summary(r) for r in self._calc_reports[-2:])
                self._last_breakdown = "\n\n".join(a["breakdown"] for a in self.calc_analyses[-2:])
                if self.incomplete:
                    answer += "\n\n" + INCOMPLETE_NOTE
                if self._last_breakdown:
                    answer += "\n\n" + self._last_breakdown
                if self._last_calc:
                    answer += "\n\n---\nCalculator output (exact figures):\n" + self._last_calc
                emit(Event("answer", answer))
                return answer
            for call in msg.tool_calls:
                name, args = call.function.name, dict(call.function.arguments or {})
                emit(Event("tool_call", ", ".join(f"{k}={v!r}" for k, v in args.items()), name))
                result = self._call_tool(name, args)
                emit(Event("tool_result", result, name))
                looked_up = True
                self.messages.append({"role": "tool", "content": self._for_model(result) + (FACTS_ONLY if facts_only else ""),
                                      "tool_name": name})

        return "(No answer: tool-call limit reached.)"
