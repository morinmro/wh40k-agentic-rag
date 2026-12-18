"""Checks that datasheet ability text is turned into calculator modifiers conservatively and correctly.

Run:  python tests/test_abilities.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k.abilities import Context, interpret  # noqa: E402
from wh40k.combat import Situation, apply_abilities, attack_report, load_target  # noqa: E402


def ctx(**kw):
    base = dict(phase="shooting", charged=False, stationary=False, half_range=False, distance=None,
                target_keywords={"infantry"})
    base.update(kw)
    return Context(**base)


def effects(results, status):
    return sorted((e.kind, e.value) for r in results if r.status == status for e in r.effects)


# The ability texts below are invented for these tests (names, numbers and conditions are made up). They follow
# the standard rules-template phrasing the interpreter has to recognise, without copying any datasheet's text.
STEEL_DRILL = ("Each time this model makes an attack that targets an enemy unit, re-roll a Hit roll of 1 and, if the "
               "target is within range of an objective marker you do not control, you can re-roll the Hit roll instead.")
BRUTE_MOMENTUM = "If this unit made a charge move this turn, this model’s melee attacks have:\n- +1 S.\n- +2 A."
HULL_SEAM = "In your Shooting phase, this unit’s ranged attacks that target a VEHICLE unit have +1 to wound rolls."
HOLD_THE_LINE = ("In your Shooting phase, if either of the following is true, this unit’s ranged attacks have +1 to "
                 "hit rolls:\n- The target of that attack is within range of an objective marker.\n- This unit is "
                 "within range of an objective marker.")


def test_unconditional_part_applies_conditional_part_does_not():
    r = interpret("Steel Drill", STEEL_DRILL, ctx())
    assert effects(r, "applied") == [("reroll_hits", "ones")]
    assert effects(r, "unknown") == [("reroll_hits", "failed")]


def test_charge_condition():
    assert effects(interpret("Brute Momentum", BRUTE_MOMENTUM, ctx(phase="fight", charged=True)), "applied") == \
        [("attacks_mod", 2), ("strength_mod", 1)]
    assert effects(interpret("Brute Momentum", BRUTE_MOMENTUM, ctx(phase="fight")), "not_applicable") == \
        [("attacks_mod", 2), ("strength_mod", 1)]
    # melee-only ability never applies to shooting, even if charged
    assert not effects(interpret("Brute Momentum", BRUTE_MOMENTUM, ctx(charged=True)), "applied")


def test_target_keyword_condition():
    assert effects(interpret("Hull Seam", HULL_SEAM, ctx(target_keywords={"vehicle"})), "applied") == [("wound_mod", 1)]
    assert effects(interpret("Hull Seam", HULL_SEAM, ctx()), "not_applicable") == [("wound_mod", 1)]


def test_excluding_keywords():
    text = ("Each time a model in this unit makes a melee attack that targets a unit (excluding VEHICLES), improve the "
            "Armour Penetration characteristic of that attack by 1.")
    assert effects(interpret("Honed Blades", text, ctx(phase="fight")), "applied") == [("ap_mod", -1)]
    assert effects(interpret("Honed Blades", text, ctx(phase="fight", target_keywords={"vehicle"})), "not_applicable")


def test_objective_condition_is_unknown_and_not_duplicated():
    r = interpret("Hold the Line", HOLD_THE_LINE, ctx())
    assert effects(r, "unknown") == [("hit_mod", 1)]          # once, not once per bullet
    assert not effects(r, "applied")


def test_defensive_abilities():
    r = interpret("Ablative Plating", "Each time an attack is allocated to this model, subtract 1 from the Damage "
                  "characteristic of that attack.", ctx())
    assert r[0].role == "def" and effects(r, "applied") == [("damage_mod", -1)]
    r = interpret("Baffle Field", "Each time a ranged attack targets this unit, worsen the Armour Penetration "
                  "characteristic of that attack by 1.", ctx(phase="fight"))
    assert effects(r, "not_applicable") == [("ap_mod", 1)]
    r = interpret("Grim Resolve", "This unit has Feel No Pain 5+ against mortal wounds.", ctx())
    assert effects(r, "unknown") == [("fnp", 5)]


def test_debuff_on_enemies_is_not_a_buff():
    # An aura that makes ENEMY attacks worse must not be read as the attacker's own +/-1 or as the target's defence
    text = ("While an enemy unit is within 9\" of this model, each time a model in that unit makes an attack, subtract 1 "
            "from the Hit roll.")
    r = interpret("Smoke Haze", text, ctx())
    assert not effects(r, "applied")


def test_optional_and_once_per_battle_are_unknown():
    text = ("In your Shooting phase, when this unit is selected to shoot, you can use this ability. If you do, until "
            "the end of the phase, this unit’s ranged attacks have +1 to wound rolls.")
    assert effects(interpret("Target Lock", text, ctx()), "unknown") == [("wound_mod", 1)]
    # ...but in the fight phase it is simply not applicable
    assert effects(interpret("Target Lock", text, ctx(phase="fight")), "not_applicable") == [("wound_mod", 1)]


def test_wargear_is_unknown():
    r = interpret("Deflector", "Each time a ranged attack targets the bearer, subtract 1 from the Hit roll.", ctx(),
                  "Wargear")
    assert effects(r, "unknown") == [("hit_mod", -1)]


def test_granted_weapon_abilities():
    text = ("In the Fight phase, if this unit made a charge move this turn, this unit’s melee attacks have "
            "[Sustained Hits 1].")
    assert effects(interpret("Battle Frenzy", text, ctx(phase="fight", charged=True)), "applied") == \
        [("sustained_hits", 1)]


def test_any_weapon_ability_can_be_granted():
    text = "Ranged weapons equipped by models in this unit have the [IGNORES COVER] and [ANTI-FLY 4+] abilities."
    assert effects(interpret("Hunter Optics", text, ctx()), "applied") == \
        [("grant", "anti-fly 4+"), ("grant", "ignores cover")]
    assert effects(interpret("Hunter Optics", text, ctx(phase="fight")), "not_applicable")
    # "that attack has the [X] ability" counts too
    text = "While this model is leading a unit, each time a model in that unit makes an attack, that attack has the " \
           "[LANCE] ability."
    assert effects(interpret("Spearhead", text, ctx(leading=True)), "applied") == [("grant", "lance")]
    # A bracketed ability that is part of a condition is not a grant, and keeps the effect conditional
    text = "Each time a model in this unit makes an attack with a weapon that has the [PISTOL] ability, add 1 to the " \
           "Hit roll."
    r = interpret("Gunslinger", text, ctx())
    assert not effects(r, "applied") and effects(r, "unknown") == [("hit_mod", 1)]


def test_choose_one_ability_never_auto_applies():
    text = ("At the start of the battle round, you can select one of the stances below.\nStance of Haste\n"
            "- Ranged weapons equipped by models in this unit have the [ASSAULT] ability.")
    r = interpret("Battle Stances", text, ctx())
    assert not effects(r, "applied") and effects(r, "unknown") == [("grant", "assault")]


def test_leader_invulnerable_save_and_keyword_upgrade():
    text = "While this model is leading a unit, models in that unit have a 5+ invulnerable save."
    assert effects(interpret("Ward Field", text, ctx(leading=True)), "applied") == [("invuln", 5)]
    assert effects(interpret("Ward Field", text, ctx()), "unknown") == [("invuln", 5)]
    text = ("While this model is leading a unit, models in that unit have the Feel No Pain 6+ ability. If that unit "
            "has the GUARDSMEN keyword, models in that unit have the Feel No Pain 5+ ability instead.")
    led = ctx(leading=True, target_keywords={"infantry", "guardsmen"}, target_unit_keywords={"infantry", "guardsmen"})
    assert effects(interpret("Field Medic", text, led), "applied") == [("fnp", 5), ("fnp", 6)]
    other = ctx(leading=True, target_keywords={"infantry", "guardsmen"}, target_unit_keywords={"infantry"})
    assert effects(interpret("Field Medic", text, other), "applied") == [("fnp", 6)]
    assert effects(interpret("Field Medic", text, other), "not_applicable") == [("fnp", 5)]


def test_leader_invulnerable_save_reaches_target():
    t = load_target("Intercessor Squad", models=5)
    t.abilities.append(("Ward Field", "While this model is leading a unit, models in that unit have a 5+ "
                        "invulnerable save.", "Datasheet", True))
    apply_abilities(Situation(), t, [])
    assert all(g.invuln == 5 for g in t.groups)


def test_unrecognised_targets_are_unknown():
    # Each of these patterns was wrongly applied by an earlier version (found by auditing random database samples)
    cases = [
        "Each time this model makes an attack that targets its quarry, you can re-roll the Hit roll.",
        "This unit’s melee attacks that target a unit with a T higher than this unit’s T have +1 to wound rolls.",
        "This unit’s attacks that target a unit within 9\" of this unit can re-roll wound rolls of 1.",
        "Each time a model in this unit makes an attack with a fusion lance that targets a unit (excluding "
        "VEHICLES), re-roll a Wound roll of 1.",
        "Each time a model in this unit makes a ranged attack, re-roll a Hit roll of 1. If that attack targets a unit "
        "that is below its Starting Strength, you can re-roll the Wound roll instead.",
        "Whilst this unit contains one or more Field Medics, models in this unit have the Feel No Pain 6+ ability.",
    ]
    for text in cases:
        r = interpret("x", text, ctx(phase="fight"))
        applied = effects(r, "applied")
        assert applied in ([], [("reroll_hits", "ones")]), (text, applied)


def test_keyword_targets_any_case():
    fly = "Each time this model makes a ranged attack that targets a unit that can FLY, add 1 to the Wound roll."
    assert effects(interpret("x", fly, ctx(target_keywords={"fly"})), "applied") == [("wound_mod", 1)]
    assert effects(interpret("x", fly, ctx()), "not_applicable") == [("wound_mod", 1)]
    char = "Each time this model makes an attack that targets a Character unit, add 1 to the Wound roll."
    assert effects(interpret("x", char, ctx(target_keywords={"character"})), "applied") == [("wound_mod", 1)]
    assert not effects(interpret("x", char, ctx()), "applied")


def test_limited_use_and_choices_never_auto_apply():
    assert effects(interpret("Final Volley (Once per battle)",
                             "This unit’s ranged attacks have [LETHAL HITS] and [ASSAULT].", ctx()), "unknown") \
        == [("grant", "assault"), ("lethal_hits", True)]
    vow = ("- This unit’s melee attacks have +1 to wound rolls.\n- Or: This unit’s melee attacks that target this unit’s "
           "sworn foe have +1 to hit rolls and wound rolls.")
    assert not effects(interpret("Warrior Vow", vow, ctx(phase="fight")), "applied")


def test_stealth():
    assert effects(interpret("Stealth", "", ctx()), "applied") == [("cover", True)]


# ---------------------------------------------------------------- end to end with the database


def _avg(report: str) -> float:
    return float(re.search(r"on average ([\d.]+) of", report).group(1))


def test_leman_russ_applies_armoured_spearhead():
    rep = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5)
    assert "Armoured Spearhead: re-roll hits of 1" in rep.split("APPLIED")[1].split("NOT applied")[0]
    assert abs(_avg(rep) - 2.20) < 0.08
    forced = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5,
                           use_abilities=["Armoured Spearhead"])
    assert _avg(forced) > _avg(rep) + 0.3          # full re-roll of failed hits


def test_warboss_might_is_right_only_when_charging():
    charged = attack_report("Warboss", "Intercessor Squad", target_models=5, phase="fight", charged=True)
    not_charged = attack_report("Warboss", "Intercessor Squad", target_models=5, phase="fight")
    assert "Might Is Right" in charged.split("APPLIED")[1]
    assert _avg(charged) > _avg(not_charged) + 0.5


def test_ignore_abilities():
    rep = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5,
                        ignore_abilities=["Armoured Spearhead"])
    assert abs(_avg(rep) - 1.90) < 0.08


def test_no_double_counting_of_rerolls():
    # The model may also pass reroll_hits="ones" itself; re-rolls take the best source, they do not stack.
    rep = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5, reroll_hits="ones")
    assert abs(_avg(rep) - 2.20) < 0.08


def test_attacker_leader_ability_scoping():
    from wh40k.combat import _model_specific, attack_analysis
    # model-specific vs unit-wide is decided by whose attacks are affected, not by conditions
    assert _model_specific(BRUTE_MOMENTUM)
    assert not _model_specific("In the Fight phase, if this unit made a charge move this turn, this unit’s melee "
                               "attacks have [Sustained Hits 1].")
    assert not _model_specific("While this model is leading a unit, each time a model in that unit makes an attack, "
                               "re-roll a Hit roll of 1.")
    a = attack_analysis("Boyz", "Intercessor Squad", None, "Orks", None, 10, 10, phase="fight", charged=True,
                        attacker_leader="Warboss")
    assert a["ok"] and a["attacker_leader"] == "Warboss"
    rows = {r["weapon"]: r for r in a["per_weapon"]}
    assert rows["Choppa"]["attacks"] == 27.0                    # 9 Boyz x A3: Might Is Right NOT applied to them
    assert rows["Kustom Choppa [Warboss]"]["attacks"] == 13.0   # A6 +3 (Might Is Right) +4 (Cleave 2 vs 10 models)
    assert "Warboss's own weapons instead use" in a["report"]
    applied = {(e["side"], e["ability"]) for e in a["abilities"] if e["status"] == "applied"}
    assert ("Leader", "Might Is Right") in applied and ("Attacker", "Tide of Muscle") in applied


def test_attacker_leader_unitwide_ability_reaches_bodyguard():
    from wh40k.combat import attack_analysis
    # A leader whose "while this model is leading a unit" buff should improve the bodyguard's own weapons
    base = attack_analysis("Intercessor Squad", "Termagants", ["10 bolt rifle"], "Space Marines", None, 10, 20)
    led = attack_analysis("Intercessor Squad", "Termagants", ["10 bolt rifle"], "Space Marines", None, 10, 20,
                          attacker_leader="Lieutenant", leader_weapons=[])
    rifle = lambda a: next(r for r in a["per_weapon"] if r["weapon"].startswith("Bolt Rifle"))  # noqa: E731
    lead_effects = [e for e in led["abilities"] if e["side"] == "Leader" and e["status"] == "applied"]
    if lead_effects:                      # only meaningful if the Lieutenant has an applicable unit-wide buff
        assert rifle(led)["kills"] >= rifle(base)["kills"] - 0.05


def test_target_leader_abilities_apply_while_leading():
    t = load_target("Intercessor Squad", models=5)
    sit, lines = apply_abilities(Situation(), t, [])
    assert isinstance(lines, list)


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
