"""Checks the attack calculator against hand-computed expected values.

Run:  python -m pytest tests   (or)   python tests/test_combat.py
Monte-Carlo noise with 40k trials is ~1%, so tolerances are a few percent.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k.combat import (Dice, ModelGroup, Situation, Target, Weapon, attack_report, load_target,  # noqa: E402
                          parse_abilities, select_weapons, simulate)

N = 40000


def weapon(a="6", skill=3, s=4, ap=0, d="1", abil="", count=1, kind="Ranged", rng=24):
    return Weapon("test gun", kind, rng, Dice.parse(a), skill, s, ap, Dice.parse(d), parse_abilities(abil), count)


def target(n=20, t=4, w=1, sv=4, inv=None, fnp=None, kws=("infantry",)):
    return Target("dummies", [ModelGroup("dummy", n, t, w, sv, inv, fnp, False)], set(kws))


def close(actual, expected, tol=0.03):
    assert abs(actual - expected) <= max(tol * abs(expected), 0.02), f"{actual:.4f} != {expected:.4f}"


def run(w, t, **sit):
    return simulate([w], t, Situation(**sit), trials=N)


def test_dice_parse():
    assert Dice.parse("D6+3").mean == 6.5
    assert Dice.parse("2D6").mean == 7
    assert Dice.parse("3").mean == 3
    assert str(Dice.parse("D3+1")) == "D3+1"


def test_basic_sequence():
    # 6 attacks, 3+ to hit, S4 v T4 (4+), Sv4+ AP0 -> 6 * 4/6 * 1/2 * 1/2 = 1.0
    r = run(weapon(), target())
    close(r["per_weapon"][0]["hits"], 4.0)
    close(r["mean_killed"], 1.0)


def test_wound_table():
    for s, t, p in [(10, 5, 5 / 6), (6, 5, 4 / 6), (5, 5, 3 / 6), (4, 5, 2 / 6), (4, 8, 1 / 6), (3, 7, 1 / 6)]:
        r = run(weapon(abil="torrent", s=s), target(t=t))
        close(r["per_weapon"][0]["wounds"], 6 * p)


def test_ap_and_invuln():
    # Sv3+ with AP-2 -> needs 5+ ; invuln 4+ is better -> fails save on 1-3 = 1/2
    r = run(weapon(abil="torrent", s=8, ap=-2), target(sv=3, inv=4))
    close(r["per_weapon"][0]["unsaved"], 6 * 5 / 6 * 1 / 2)
    # AP-4 on Sv3+ with no invuln -> 7+ needed, only... unmodified 1 always fails save; 6-4=2<3 -> all fail
    r = run(weapon(abil="torrent", s=8, ap=-4), target(sv=3))
    close(r["per_weapon"][0]["unsaved"], 6 * 5 / 6)


def test_cover_worsens_bs():
    r = run(weapon(skill=3), target(), cover=True)
    close(r["per_weapon"][0]["hits"], 6 * 3 / 6)
    r = run(weapon(skill=3, abil="ignores cover"), target(), cover=True)
    close(r["per_weapon"][0]["hits"], 6 * 4 / 6)


def test_heavy_and_hit_mod():
    r = run(weapon(skill=4, abil="heavy"), target(), stationary=True)
    close(r["per_weapon"][0]["hits"], 6 * 4 / 6)
    r = run(weapon(skill=4, abil="heavy"), target())
    close(r["per_weapon"][0]["hits"], 6 * 3 / 6)


def test_unmodified_six_always_hits():
    # BS 6+ worsened to 7+ by cover: only unmodified 6s (critical hits) succeed
    r = run(weapon(skill=6), target(), cover=True)
    close(r["per_weapon"][0]["hits"], 1.0)


def test_rerolls():
    # 4+ to hit re-rolling 1s: 1/2 + 1/6*1/2 = 7/12
    r = run(weapon(skill=4), target(), reroll_hits="ones")
    close(r["per_weapon"][0]["hits"], 6 * 7 / 12)
    # twin-linked re-rolls failed wounds: S4 v T4 -> 1/2 + 1/2*1/2
    r = run(weapon(abil="torrent, twin-linked"), target())
    close(r["per_weapon"][0]["wounds"], 6 * 3 / 4)


def test_sustained_and_lethal():
    # 6 attacks at 4+: normal hits 2/6, crits 1/6 each worth 2 hits -> 6*(2/6 + 2/6) = 4
    r = run(weapon(skill=4, abil="sustained hits 1"), target())
    close(r["per_weapon"][0]["hits"], 4.0)
    # lethal: crits (1) auto-wound; 2 normal hits wound on 4+ -> 1 + 1 = 2 wounds
    r = run(weapon(skill=4, abil="lethal hits"), target())
    close(r["per_weapon"][0]["wounds"], 2.0)


def test_conditional_ability():
    # LETHAL HITS: non-MONSTER/VEHICLE does nothing against a vehicle
    r = run(weapon(skill=4, abil="lethal hits: non-monster/vehicle"), target(kws=("vehicle",)))
    close(r["per_weapon"][0]["wounds"], 6 * 3 / 6 * 1 / 2)


def test_anti_and_devastating():
    # anti-infantry 4+ with devastating wounds, torrent, S3 v T6 (6+ normally):
    # every unmodified 4+ is a critical wound -> 3 mortal-wound packets, each kills one W1 model
    r = run(weapon(abil="torrent, anti-infantry 4+, devastating wounds", s=3), target(t=6))
    close(r["per_weapon"][0]["crit_wounds"], 3.0)
    close(r["mean_killed"], 3.0)


def test_devastating_max_one_model_per_crit():
    # 24.10 example: D3 devastating vs W2 Intercessors kills exactly one model per critical wound
    w = weapon(a="6", abil="torrent, devastating wounds", s=3, d="3")
    r = run(w, target(n=10, t=6, w=2, sv=2))   # S3 v T6 -> only 6s wound, all crits
    close(r["mean_killed"], 1.0)


def test_damage_does_not_spill():
    # D6+1 vs W2 models: each failed save kills exactly one model
    r = run(weapon(abil="torrent", s=12, ap=-3, d="D6+1"), target(n=20, t=5, w=2, sv=3))
    close(r["mean_killed"], 6 * 5 / 6 * 5 / 6)


def test_wounded_model_first():
    # D1 vs W2 models: damage goes to the wounded model first, so kills = floor(unsaved/2)
    r = simulate([weapon(a="4", abil="torrent", s=8, d="1")], target(n=10, t=4, w=2, sv=7), Situation(), trials=2000)
    # S8 v T4 = 2+ ; every wound unsaved (Sv7+, roll+0 never >= 7) -> 4 * 5/6 wounds; kills = floor(wounds/2)
    from math import comb
    p = 5 / 6
    exp = sum(comb(4, k) * p ** k * (1 - p) ** (4 - k) * (k // 2) for k in range(5))
    close(r["mean_killed"], exp, tol=0.05)


def test_fnp():
    r = run(weapon(abil="torrent", s=8, d="1"), target(sv=7, fnp=5))
    close(r["per_weapon"][0]["damage"], 6 * 5 / 6 * 4 / 6)


def test_blast_rapid_fire_melta():
    t20 = target(n=20)
    close(run(weapon(a="D6+3", abil="blast"), t20)["per_weapon"][0]["attacks"], 6.5 + 4)
    close(run(weapon(a="2", abil="rapid fire 1"), t20, half_range=True)["per_weapon"][0]["attacks"], 3)
    close(run(weapon(a="2", abil="rapid fire 1"), t20)["per_weapon"][0]["attacks"], 2)
    # melta 2 at half range: D6+2 vs one big model with lots of wounds
    big = Target("tank", [ModelGroup("tank", 1, 4, 100, 7, None, None, False)], {"vehicle"})
    close(run(weapon(a="1", abil="torrent, melta 2", s=9, d="D6"), big, half_range=True)["per_weapon"][0]["damage"],
          5 / 6 * 5.5)


def test_indirect():
    # indirect, not stationary: only unmodified 6 hits; target gets cover
    close(run(weapon(skill=3, abil="indirect fire"), target(), indirect=True)["per_weapon"][0]["hits"], 1.0)
    # stationary: 1-3 fail, and BS3+ worsened to 4+ by cover -> 4,5,6 hit
    close(run(weapon(skill=3, abil="indirect fire"), target(), indirect=True, stationary=True)["per_weapon"][0]["hits"], 3.0)


# ---------------------------------------------------------------- database-backed


def test_load_target_intercessors():
    t = load_target("Intercessor Squad", models=5)
    assert t.models == 5
    assert t.toughness == 5
    assert all(g.wounds == 2 and g.save == 3 for g in t.groups)
    assert "infantry" in t.keywords


def test_attached_unit_uses_bodyguard_toughness():
    t = load_target("Intercessor Squad", models=5, leader="Captain", faction="Space Marines")
    assert t.models == 6
    assert t.toughness == 5
    assert t.groups[-1].is_character


def test_leman_russ_default_loadout():
    t = load_target("Intercessor Squad", models=5)
    name, n, ws, notes = select_weapons("Leman Russ Battle Tank", None, None, Situation(), None, t)
    assert sorted(w.name for w in ws) == ["Lascannon", "Leman Russ battle cannon"]


def test_leman_russ_vs_intercessors():
    # Hand calculation: battle cannon 7.5 attacks * 7/12 * 5/6 * 1/2 = 1.82 ; lascannon 7/12 * 5/6 * 5/6 = 0.405
    t = load_target("Intercessor Squad", models=5)
    _, _, ws, _ = select_weapons("Leman Russ Battle Tank", None, None, Situation(), None, t)
    ws.sort(key=lambda w: w.name != "Leman Russ battle cannon")
    r = simulate(ws, t, Situation(reroll_hits="ones"), trials=N)
    close(r["per_weapon"][0]["kills"], 7.5 * 7 / 12 * 5 / 6 * 1 / 2, tol=0.04)
    close(r["mean_killed"], 1.823 + 0.405, tol=0.05)  # slightly lower in reality: capped at 5 models


def test_report_runs():
    text = attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5, reroll_hits="ones")
    assert "RESULT" in text and "Armoured Spearhead" in text


def test_profile_choice_and_squad_weapons():
    t = load_target("Termagants", models=10)
    name, n, ws, notes = select_weapons("Intercessor Squad", None, 10, Situation(), None, t)
    assert n == 10
    rifle = [w for w in ws if w.name.startswith("Bolt Rifle")]
    assert rifle and rifle[0].count == 10
    assert not any(w.name == "Bolt Pistol" for w in ws)  # 24.07
    # Against 1-wound Termagants, 2-shot Saturation beats 1-shot D2 Focused Fire (damage 2 is wasted)
    assert rifle[0].name == "Bolt Rifle - Saturation"


def test_distance_sets_half_range_per_weapon():
    # 10" away: within half range of a 24" rapid-fire gun -> 1 extra attack each
    r = simulate([weapon(a="2", abil="rapid fire 1", rng=24)], target(), Situation(distance=10), trials=2000)
    close(r["per_weapon"][0]["attacks"], 3)
    r = simulate([weapon(a="2", abil="rapid fire 1", rng=18)], target(), Situation(distance=10), trials=2000)
    close(r["per_weapon"][0]["attacks"], 2)


def test_out_of_range_weapons_dropped():
    t = load_target("Intercessor Squad", models=5)
    _, _, ws, notes = select_weapons("Leman Russ Battle Tank", None, None, Situation(distance=40), ["lascannon", "heavy bolter"], t)
    assert [w.name for w in ws] == ["Lascannon"] and any("Out of range" in n for n in notes)


def test_attack_and_strength_modifiers():
    # +3 A, and +2 S turning S4 v T5 (5+) into S6 v T5 (3+)
    r = run(weapon(a="3", abil="torrent", s=4), target(t=5), attacks_mod=3, strength_mod=2)
    close(r["per_weapon"][0]["attacks"], 6)
    close(r["per_weapon"][0]["wounds"], 6 * 4 / 6)


def test_devastating_wounds_take_damage_modifiers():
    # S3 v T6 wounds only on a 6, and every wound roll of 6 is critical: 6 torrent attacks -> 1 devastating wound.
    # Its mortal wounds equal D, so -1 Damage applies (never below 1), as does +1 Damage.
    def mortal(d, damage_mod):
        w = weapon(a="6", abil="torrent, devastating wounds", s=3, d=d)
        return run(w, target(n=10, t=6, w=3, sv=2), damage_mod=damage_mod)["per_weapon"][0]["mortal"]
    close(mortal("2", -1), 1)
    close(mortal("1", -1), 1)
    close(mortal("2", 1), 3)


def test_negative_attacks_modifier_stops_at_zero_per_model():
    # A3 -4 is 0 per model, not -1 taken off another weapon's attacks
    r = simulate([weapon(a="3", count=2), weapon(a="6")], target(n=100), Situation(attacks_mod=-4), trials=200)
    assert r["per_weapon"][0]["attacks"] == 0 and r["per_weapon"][1]["attacks"] == 2


def test_granted_weapon_abilities():
    # [IGNORES COVER] given by an ability cancels cover; [ANTI-INFANTRY 2+] makes every wound roll of 2+ critical
    plain, cover = run(weapon(), target()), run(weapon(), target(), cover=True, granted=("ignores cover",))
    close(cover["per_weapon"][0]["hits"], plain["per_weapon"][0]["hits"])
    r = run(weapon(abil="torrent", s=1), target(t=10), granted=("anti-infantry 2+",))
    close(r["per_weapon"][0]["crit_wounds"], 6 * 5 / 6)
    # a weapon that already has the ability doesn't get it twice
    from wh40k.combat import with_granted
    w = with_granted(weapon(abil="ignores cover"), Situation(granted=("ignores cover", "lance")))
    assert [a.name for a in w.abilities] == ["ignores cover", "lance"]


def test_wounds_lost_distribution_and_percentiles():
    from wh40k.combat import percentile
    r = run(weapon(a="D6"), target(n=10, w=2))
    dist = r["wounds_lost_dist"]
    close(sum(dist.values()), 1)
    close(sum(k * v for k, v in dist.items()), r["mean_wounds_lost"])
    assert percentile({0: 0.25, 1: 0.25, 2: 0.5}, 0.5) == 1 and percentile({0: 0.25, 1: 0.25, 2: 0.5}, 0.9) == 2


def test_each_model_fights_with_one_melee_weapon():
    t = load_target("Intercessor Squad", models=5)
    fight = Situation(phase="fight")
    _, _, ws, notes = select_weapons("Autarch Skyrunner", None, None, fight, None, t)
    assert [(w.name, w.count) for w in ws] == [("Laser lance", 1)] and any("one melee weapon" in n for n in notes)
    _, _, ws, _ = select_weapons("Corsair Voidreavers", None, 10, fight, None, t)
    assert [(w.name, w.count) for w in ws] == [("Power sword", 10)]


def test_pistols_fired_by_models_without_another_gun():
    t = load_target("Intercessor Squad", models=5)
    _, _, ws, _ = select_weapons("Cadian Shock Troops", None, 10, Situation(), None, t)
    assert sorted((w.name, w.count) for w in ws) == [("Lasgun", 9), ("Laspistol", 1)]


def test_extra_invuln_or_fnp_only_when_better():
    assert [g.invuln for g in load_target("Custodian Guard", models=4, invuln=5).groups] == [4]
    assert [g.invuln for g in load_target("Custodian Guard", models=4, invuln=3).groups] == [3]
    assert [g.fnp for g in load_target("Intercessor Squad", models=5, fnp=6).groups] == [6, 6]


def _breakdown(weapon, target, **situation):
    from wh40k.combat import breakdown
    sit = Situation(**situation)
    res = simulate([weapon], target, sit)
    return breakdown([weapon], [sit], target, res, []), res["per_weapon"][0]


def _gun(abilities="", **changes):
    values = dict(name="Gun", kind="Ranged", range_in=24, attacks=Dice.parse("4"), skill=4, strength=5, ap=-1,
                  damage=Dice.parse("1"), abilities=parse_abilities(abilities), count=2) | changes
    return Weapon(**values)


def _squad(count=20, **changes):
    values = dict(name="Trooper", count=count, toughness=5, wounds=10, save=3, invuln=None, fnp=None,
                  is_character=False) | changes
    return Target("Squad", [ModelGroup(**values)], {"infantry"})


def test_breakdown_rolls_match_the_simulation():
    """Recompute the averages from the rolls the breakdown prints: the words must agree with the numbers."""
    import re
    cases = [(_gun(), _squad(), {}), (_gun(), _squad(), {"cover": True}),
             (_gun("ignores cover"), _squad(), {"cover": True}),
             (_gun("twin-linked"), _squad(toughness=9), {}), (_gun("heavy"), _squad(), {"stationary": True}),
             (_gun(), _squad(), {"reroll_hits": "ones"}), (_gun(), _squad(), {"reroll_hits": "failed", "hit_mod": -1}),
             (_gun(ap=-3), _squad(invuln=4), {}), (_gun(), _squad(invuln=5), {"cover": True, "ap_mod": -1}),
             (_gun("anti-infantry 4+"), _squad(toughness=12), {}), (_gun("torrent", skill=None), _squad(), {}),
             (_gun(), _squad(), {"indirect": True}), (_gun(ap=-6), _squad(), {}),
             (_gun(), _squad(), {"strength_mod": 1, "wound_mod": 1, "save_mod": 1})]

    def chance(text, verb):
        need = re.search(rf"{verb} on (\d)\+", text)
        p = (7 - int(need[1])) / 6
        return p + (1 - p) * p if "failures" in text else p + p / 6 if "re-rolling 1s" in text else p
    for gun, squad, situation in cases:
        text, got = _breakdown(gun, squad, **situation)
        hit, wound, save = re.search(r"Rolls: (.+)\.$", text, re.M)[1].split("; ")
        hits = got["attacks"] * (1 if "automatically" in hit else chance(hit, "hits"))
        wounds = hits * chance(wound, "wounds")
        unsaved = wounds * (1 if "no save" in save else 1 - chance(save, "saves"))
        for printed, simulated in ((hits, got["hits"]), (wounds, got["wounds"]), (unsaved, got["unsaved"])):
            assert abs(printed - simulated) < 0.06, (text, printed, simulated)


def test_breakdown_explains_weapon_abilities():
    assert "made 1 worse by cover" in _breakdown(_gun(), _squad(), cover=True)[0]
    assert "cover has no effect" in _breakdown(_gun("ignores cover"), _squad(), cover=True)[0]
    rapid = _gun("rapid fire 2, sustained hits 1")
    assert "[RAPID FIRE 2] adds 2 attacks for each weapon at half range" in _breakdown(rapid, _squad(), half_range=True)[0]
    far = _breakdown(rapid, _squad())[0]
    assert "adds nothing: not within half range" in far and "each hit roll of 6 scores 1 extra" in far
    assert "[BLAST] adds 4 attacks for each weapon (20 models" in _breakdown(_gun("blast"), _squad())[0]
    assert "[BLAST] adds nothing" in _breakdown(_gun("blast"), _squad(4))[0]
    lone = _breakdown(_gun(), _squad(1))[0]
    assert "of its 10 wounds on average" in lone and "Chance of destroying it" in lone


def test_wrong_faction_guess_still_finds_unit():
    t = load_target("Intercessor Squad", models=5)
    name, *_ = select_weapons("Leman Russ Battle Tank", "Space Marines", None, Situation(), None, t)
    assert name == "Leman Russ Battle Tank"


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
