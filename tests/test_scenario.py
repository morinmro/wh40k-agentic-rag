"""Checks scenario parsing and the exact-figures summary (no language model needed).

Run:  python tests/test_scenario.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k.agent import Assistant  # noqa: E402
from wh40k.combat import (attack_report, scenario_hints, stated_weapon_counts,  # noqa: E402
                          with_stated_counts)


def test_hints():
    assert scenario_hints("A Warboss charges into 5 Intercessors and fights. What happens?") == \
        {"charged": True, "phase": "fight"}
    assert scenario_hints("10 Intercessors shoot 20 Termagants that are 10 inches away") == {"distance": 10}
    assert scenario_hints('Hellblasters 8" away from Boyz in cover, having remained stationary') == \
        {"distance": 8, "cover": True, "stationary": True}
    assert scenario_hints("A tank shoots Intercessors that are not in cover")  == {}
    assert scenario_hints("Intercessors standing on an objective marker") == {"objective": True}
    assert scenario_hints("It fires from half distance") == {"half_range": True}
    assert scenario_hints("It fires from outside half range") == {}
    assert "charged" not in scenario_hints("Assault Intercessors that did not charge fight Boyz")


def test_hints_fill_missing_arguments_only():
    bot = Assistant()
    bot._question = "A Warboss charges into 5 Intercessors 3 inches away. What happens?"
    args = {"attacker": "Warboss", "target": "Intercessor Squad", "phase": "shooting"}
    added = bot._apply_scenario_hints(args)
    assert args["charged"] is True and args["phase"] == "fight" and args["distance_inches"] == 3
    assert set(added) == {"charged=True", "phase=fight", "distance_inches=3"}
    args = {"distance_inches": 5}
    bot._apply_scenario_hints(args)
    assert args["distance_inches"] == 5          # the model's explicit value wins


EXTERMINATOR = ("A Leman Russ Exterminator with 3x Heavy Bolters and 1x Exterminator Autocannon fires on a 5-man "
                "Intercessor Squad from half distance. The Intercessors are in cover. What is the outcome")


def test_stated_weapon_counts():
    counts = lambda q, unit="Leman Russ Exterminator": stated_weapon_counts(q, unit)  # noqa: E731
    assert counts(EXTERMINATOR) == {"heavy bolter": 3, "exterminator autocannon": 1}
    assert counts("It fires three heavy bolters, 2 multi-meltas and 1 plasma cannon") == \
        {"heavy bolter": 3, "multi-melta": 2, "plasma cannon": 1}
    assert counts("It fires its heavy bolters at 5 Intercessors") == {}
    assert counts("It scores 3 heavy bolter hits") == {}
    assert counts("Each with 2 heavy bolters") == {}
    assert counts("anything", "No Such Unit At All") == {}


def test_stated_counts_override_the_model():
    stated = {"heavy bolter": 3, "exterminator autocannon": 1}
    fix = lambda *w: with_stated_counts(list(w), stated)  # noqa: E731
    assert fix("heavy bolter", "exterminator autocannon") == ["3 heavy bolter", "1 exterminator autocannon"]
    assert fix("1 Heavy Bolters", "lascannon") == ["3 Heavy Bolters", "lascannon"]
    assert fix("3x heavy bolter") == ["3 heavy bolter"]
    # listed once per weapon: one entry, with the number spelled out so the default count isn't used for each
    assert fix("heavy bolter", "heavy bolter", "heavy bolter") == ["3 heavy bolter"]
    plasma = ["1 plasma cannon - standard", "1 plasma cannon - supercharge"]
    assert with_stated_counts(plasma, {"plasma cannon": 2}) == plasma


def test_reported_exterminator_question():
    """The model passed ["heavy bolter", "exterminator autocannon"], so only one heavy bolter was fired."""
    bot = Assistant()
    bot._question = EXTERMINATOR
    unit = {"attacker": "Leman Russ Exterminator", "target": "Intercessor Squad", "target_models": 5}
    report = bot._call_tool("calculate_attack", {**unit, "weapons": ["heavy bolter", "exterminator autocannon"]})
    assert "3x Heavy bolter" in report and "1x Exterminator autocannon" in report
    assert "within half range" in report and "HAS benefit of cover" in report
    assert "on average 2.25 of 5" in report
    # no weapons passed: asked for them once, then the default loadout is accepted
    assert '"3 heavy bolter"' in bot._call_tool("calculate_attack", dict(unit))
    assert "ATTACK CALCULATION" in bot._call_tool("calculate_attack", dict(unit))


def test_what_if_keeps_the_weapons():
    bot = Assistant()
    bot._question = EXTERMINATOR
    unit = {"attacker": "Leman Russ Exterminator", "target": "Intercessor Squad", "target_models": 5}
    bot._last_calc = bot._calculator_summary(
        bot._call_tool("calculate_attack", {**unit, "weapons": ["heavy bolter", "exterminator autocannon"]}))
    bot._question = "What if they were not in cover?"
    for weapons in ({}, {"weapons": ["heavy bolter", "exterminator autocannon"]}):
        assert "3x Heavy bolter" in bot._call_tool("calculate_attack", {**unit, **weapons}), weapons
    bot._question = "What if it had 2 heavy bolters?"
    assert "2x Heavy bolter" in bot._call_tool("calculate_attack", {**unit, "weapons": ["heavy bolter"]})
    bot._question = "What if a Leman Russ Battle Tank did it?"
    assert "Lascannon" in bot._call_tool("calculate_attack", {**unit, "attacker": "Leman Russ Battle Tank"})


def test_summary_is_verbatim():
    rep = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5)
    s = Assistant._calculator_summary(rep)
    for line in s.splitlines():
        if line.startswith(("RESULT", "Chance", "Situation", "Attacker", "Target", "  ")):
            assert line in rep, line
    assert "RESULT: on average 2.20 of 5" in s
    assert "Armoured Spearhead: re-roll hits of 1" in s
    assert "Weapons fired: 1x Lascannon; 1x Leman Russ battle cannon" in s


def test_the_calculator_explains_the_result():
    """The model used to explain the table of averages itself: wounds given as kills, cover "worsening the save"."""
    bot = Assistant()
    bot._question = EXTERMINATOR
    report = bot._call_tool("calculate_attack", {
        "attacker": "Leman Russ Exterminator", "target": "Intercessor Squad", "target_models": 5,
        "weapons": ["heavy bolter", "exterminator autocannon"]})
    text = bot.calc_analyses[-1]["breakdown"]
    assert "**3x Heavy bolter** destroys **1.12 models**" in text
    assert "hits on 5+ (BS 4+, made 1 worse by cover)" in text and "saves on 4+ (Sv 3+, AP -1)" in text
    assert "the median is 2 models destroyed" in text
    seen = bot._for_model(report)
    assert text in seen and "RESULT: on average 2.25 of 5" in seen and seen.endswith("</answer_format>")
    assert "Averages per weapon" not in seen and "Wounds lost: median" not in seen
    assert "On average, Leman Russ Exterminator destroys 2.25 of the 5 models in Intercessor Squad (4.5 wounds lost), " \
           "with an 8% chance of destroying all of them." in seen
    assert bot._for_model("Could not calculate: no such unit") == "Could not calculate: no such unit"


def test_questions_that_only_ask_for_facts():
    from wh40k.agent import _asks_for_facts
    for q in ("What Toughness does that tank have, and how many wounds?", "What is that unit's Toughness?",
              "What is the profile of the Leman Russ battle cannon?", "How many points does a 10-model squad cost?",
              "Does a Hive Tyrant have an invulnerable save?"):
        assert _asks_for_facts(q, names_unit="Hive Tyrant" in q), q
    for q in ("What does the [DEVASTATING WOUNDS] ability do?", "What happens if a unit is below Starting Strength?",
              "What do I need to roll to wound Toughness 4 with Strength 8?", "Compare the stats of the Warboss and Boyz",
              "Why is its save better?", "A Warboss charges 5 Intercessors. How many wounds are lost?",
              "How does the Strength characteristic work?", "What is Toughness?",
              "How many Command Points does each player gain?", "Which enhancements can it take, for how many points?"):
        assert not _asks_for_facts(q), q
    assert not _asks_for_facts("What does the Warboss's Might Is Right ability do to its Strength?", names_unit=True)


def test_units_mentioned():
    from wh40k.stats import units_mentioned
    names = [n for n, _ in units_mentioned("A 20-man unit of Death Korps of Krieg, with an attached Krieg Command Squad")]
    # The export's capitalisation varies between versions ("Of"/"of")
    assert [n.lower() for n in names] == ["death korps of krieg", "krieg command squad"]
    assert [n for n, _ in units_mentioned("A Warboss charges into 5 Intercessors")] == ["Warboss"]
    assert units_mentioned("How many CP does each player gain in the Command phase?") == []
    assert units_mentioned("What does the [TWIN-LINKED] weapon ability do?") == []


def test_attack_scenario_detection():
    from wh40k.agent import _is_attack_scenario
    for q in ("A Warboss charges into 5 Intercessors and fights. What happens?",
              "A Leman Russ Battle Tank fires on a 5-man squad of Intercessors. Describe the outcome.",
              "10 Intercessors shoot a unit of 20 Termagants that is 10 inches away. How many Termagants die?"):
        assert _is_attack_scenario(q), q
    for q in ("What does the Tyranids Synapse ability do?", "Which units can lead a Death Korps of Krieg unit?",
              "What is the profile of the Leman Russ battle cannon?", "How many CP does each player gain?",
              "Can I use the same stratagem twice in the same phase?",
              # A dice result is given: a question about what the rule does, not an attack to simulate
              "A Devastating Wounds weapon with Damage 3 scores a critical wound against an Intercessor Squad. How "
              "many Intercessors can that one attack destroy?",
              "A Leman Russ Battle Tank rolls an unmodified 6 to hit Intercessors. What happens?"):
        assert not _is_attack_scenario(q), q


def test_objective_applies_objective_abilities():
    import re
    base = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5)
    obj = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5, objective=True)
    avg = lambda r: float(re.search(r"on average ([\d.]+) of", r).group(1))  # noqa: E731
    assert avg(obj) > avg(base) + 0.3
    assert "scenario mentions an objective" in obj


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
