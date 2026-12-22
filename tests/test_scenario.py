"""Checks scenario parsing and the exact-figures summary (no language model needed).

Run:  python tests/test_scenario.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k.agent import Assistant  # noqa: E402
from wh40k.combat import attack_report, scenario_hints  # noqa: E402


def test_hints():
    assert scenario_hints("A Warboss charges into 5 Intercessors and fights. What happens?") == \
        {"charged": True, "phase": "fight"}
    assert scenario_hints("10 Intercessors shoot 20 Termagants that are 10 inches away") == {"distance": 10}
    assert scenario_hints('Hellblasters 8" away from Boyz in cover, having remained stationary') == \
        {"distance": 8, "cover": True, "stationary": True}
    assert scenario_hints("A tank shoots Intercessors that are not in cover")  == {}
    assert scenario_hints("Intercessors standing on an objective marker") == {"objective": True}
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


def test_summary_is_verbatim():
    rep = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5)
    s = Assistant._calculator_summary(rep)
    for line in s.splitlines():
        if line.startswith(("RESULT", "Chance", "Situation", "Attacker", "Target", "  ")):
            assert line in rep, line
    assert "RESULT: on average 2.20 of 5" in s
    assert "Armoured Spearhead: re-roll hits of 1" in s
    assert "Weapons fired: 1x Lascannon; 1x Leman Russ battle cannon" in s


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
