"""Checks the benchmark question file and grader, using real answers the assistant gave earlier.

Run:  python tests/test_bench.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from run import grade, load_cases, summarize  # noqa: E402

CASES = {c["id"]: c for c in load_cases(ROOT / "bench" / "questions.yaml")}


def passed(case_id, answer, tools=()):
    return all(c["passed"] for c in grade(CASES[case_id], answer, list(tools)))


def test_question_file_is_valid():
    assert len(CASES) >= 20
    assert {c["category"] for c in CASES.values()} == {"lookup", "sql", "rules", "scenario", "conversation"}


# The answer the user reported (wrong: "0 models will be revived")
KRIEG_WRONG = """**Answer: 0 models will be revived.**
The Death Korps of Krieg unit has a Death Korps Medi-pack ability ... 3. Half-strength calculation: With a starting
strength of 20, half-strength would be 10 models. The unit currently has exactly 10 models, so it is at half-strength,
not below starting strength. If the unit had fewer than 10 models, the Death Korps Medi-pack could return up to D3."""

# The --think answer after the fixes (correct in substance)
KRIEG_RIGHT = """1. Starting Strength: The attached unit has a starting strength of 26 models.
2. After suffering 10 wounds, the unit has 16 models remaining and is below its Starting Strength.
3. The Death Korps Medi-pack (optional wargear) ... If two models are equipped with medi-packs, it's D3+1.
Only Death Korps Troopers can be revived. If the unit does not have any medi-packs equipped, no models would be revived."""


def test_krieg_wrong_answer_fails_right_answer_passes():
    assert not passed("krieg-revive", KRIEG_WRONG)
    assert passed("krieg-revive", KRIEG_RIGHT)


def test_cut_off_answer_fails():
    from wh40k.agent import INCOMPLETE_NOTE
    good = "T11, 13 wounds."
    assert passed("conversation-follow-up", good)
    assert not passed("conversation-follow-up", good + "\n\n" + INCOMPLETE_NOTE)


def test_wrong_rules_claims_fail():
    """Sentences the assistant really added after a correct answer."""
    good = "The Leman Russ Battle Tank has Toughness 11 and 13 wounds."
    assert passed("conversation-follow-up", good)
    for claim in ("requiring an 11+ roll on a D6 to be destroyed",
                  "Toughness of 11 means it can sustain 13 wounds",
                  "it requires attacks with Strength 22+ to automatically wound it",
                  "it requires attacks with Strength 22+ (double the Toughness) to cause critical wounds",
                  "it requires attacks with Strength 12 or higher to wound it normally",
                  "the attached unit would use T4 for saves",
                  "The -1 AP means it ignores one level of armor (e.g., can wound T8 with a 5+)",
                  "The Blast ability means the attack can hit multiple models in the target unit",
                  "The Intercessors have cover, which worsens their save rolls by 1 (from 3+ to effectively 4+)",
                  "Despite the cover save, the heavy bolters are lethal",
                  "The target's cover saves reduced the effectiveness of the attack",
                  "Cover is assumed for the target, worsening BS by 1 (from 4+ to 3+)",
                  "Sustained Hits doesn't apply (it only triggers on critical hits at full range)",
                  "The autocannon's [TWIN-LINKED] ability allowed re-rolling failed hit rolls",
                  "It has CLEAVE 2, meaning it ignores 2 wounds before killing a model"):
        assert not passed("conversation-follow-up", f"{good} {claim}."), claim
    for right in ("[TWIN-LINKED] lets you re-roll wound rolls, not hit rolls",
                  "Cover worsens the BS by 1, it does not change the save", "Cover worsens BS from 4+ to 5+",
                  "Cover worsens the BS characteristic by 1. The save is unaffected",
                  "hits on 5+ (BS 4+, made 1 worse by cover); wounds on 4+ (S5 against T5); the target saves on 4+",
                  "Strength 22+ wounds it on 2+", "It takes Strength 22 or higher to wound it on a 2+", "[BLAST] adds one attack for every five models in the target unit",
                  "It has a 4+ invulnerable save, rolled on a D6", "An unmodified wound roll of 6 is a critical wound"):
        assert passed("conversation-follow-up", f"{good} {right}."), right


def test_necron_text_comparison_bug_fails():
    # The early SQL answer that compared T as text and listed every Necron unit
    wrong = "Necron units with Toughness 12+: Monolith, Obelisk, Necron Warriors, Immortals, Tesseract Vault, " \
            "Gauss Pylon, Seraptek Heavy Construct"
    right = "Monolith, Tesseract Vault, Obelisk, Gauss Pylon, Seraptek Heavy Construct, Tomb Citadel Walls"
    assert not passed("necron-t12", wrong)
    assert passed("necron-t12", right)


def test_scenario_number_and_tool_checks():
    good = "...\nCalculator output (exact figures):\nRESULT: on average 2.20 of 5 models destroyed (4.4 wounds lost)."
    assert passed("scenario-leman-russ", good, ["calculate_attack"])
    assert not passed("scenario-leman-russ", good, ["get_unit_datasheet"])           # calculator not used
    assert not passed("scenario-leman-russ", good.replace("2.20", "1.90"), ["calculate_attack"])  # re-roll missed


def test_cover_misconception_fails():
    assert not passed("cover-effect", "Cover gives +1 to the armour save of the target.")
    assert passed("cover-effect", "The benefit of cover worsens the BS characteristic of the attack by 1 (13.08).")


def test_any_of_items():
    assert passed("same-stratagem-twice", "No - you cannot use the same stratagem more than once per phase (15.01).")
    assert not passed("same-stratagem-twice", "No.")  # missing the citation


def test_fixed_checks_accept_correct_answers():
    # Both were wrongly failed in the first baseline run
    assert passed("battle-cannon-profile",
                  "Leman Russ battle cannon: 48\" range, A(D6+3), BS4, S10, AP-1, D3, blast")
    assert passed("twin-linked", "The [TWIN-LINKED] weapon ability allows you to re-roll wound rolls (Core Rules "
                                 "24.38). This applies regardless of whether the hit roll was successful or not.")
    assert not passed("twin-linked", "You can re-roll wound rolls of 1.")
    assert passed("battle-cannon-profile", "- **Range:** 48\"\n- **A (Attacks):** D6+3\n- **BS (Ballistic Skill):** "
                  "4+\n- **S (Strength):** 10\n- **AP (Armor Penetration):** -1\n- **D (Damage):** 3\n- Blast")
    assert not passed("battle-cannon-profile", "48\", A D6+3, BS 4+, S 10, AP -2, D 3, Blast")
    # Bold markdown between "BS" and its value must not matter
    assert passed("battle-cannon-profile", "- **Range:** 48\"\n- **A:** D6+3\n- **BS:** 4\n- **S:** 10\n- **AP:** -1\n"
                  "- **D:** 3\n- **Abilities:** Blast")


def test_dangling_answer_detection():
    from wh40k.agent import _announces_action
    assert _announces_action("Death Korps of Krieg is an Astra Militarum unit. Let me search for their units:")
    assert _announces_action("I have the datasheet. Now I'll calculate the attack.")
    for final in ("So the answer is 1 CP (Core Rules 08.02).",
                  "Would you like me to recalculate with cover?",
                  "Let me know if you want a different loadout.",
                  "If you tell me the distance I can recalculate."):
        assert not _announces_action(final), final


def test_summary():
    recs = [{"category": "rules", "passed": True, "score": 1.0, "seconds": 10},
            {"category": "rules", "passed": False, "score": 0.5, "seconds": 30},
            {"category": "sql", "passed": True, "score": 1.0, "seconds": 20}]
    s = summarize(recs)
    assert s["overall"] == {"cases": 3, "passed": 2, "score": 0.833, "median_seconds": 20}
    assert s["by_category"]["rules"]["passed"] == 1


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
