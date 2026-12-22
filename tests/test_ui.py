"""Checks the GUI's logic layer (no browser, no language model needed).

Run:  python tests/test_ui.py
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k import combat  # noqa: E402
from wh40k.ui import logic as L  # noqa: E402
from wh40k.ui.strings import MODES, PLAIN, STRINGS, TERMINAL, step_title, t  # noqa: E402

LR = "Leman Russ Battle Tank||Astra Militarum"
INTERCESSORS = "Intercessor Squad||Space Marines"


def calc(**kw):
    args = dict(attacker_value=LR, attacker_models=1, weapons=["1x Lascannon", "1x Leman Russ battle cannon"],
                extra_weapons="", target_value=INTERCESSORS, target_models=5, leader=None, phase="Shooting",
                charged=False, stationary=False, cover=False, objective=False, indirect=False, distance=None,
                hit_mod=0, wound_mod=0, save_mod=0, ap_mod=0, damage_mod=0, attacks_mod=0, strength_mod=0,
                reroll_hits="none", reroll_wounds="none", crit_on=6, target_fnp=None)
    args.update(kw)
    return L.run_calculation(**args)


# ---------------------------------------------------------------- strings / theme

def test_every_string_has_both_voices():
    for key, entry in STRINGS.items():
        assert entry.get(PLAIN), key
        assert entry.get(TERMINAL), key
    assert MODES == [TERMINAL, PLAIN]


def test_format_placeholders_work_in_both_modes():
    for mode in MODES:
        assert "qwen" in t(mode, "model_missing", model="qwen3.5:9b")
        assert "x.db" in t(mode, "data_missing", what="x.db")
        assert step_title(mode, "get_unit_datasheet", "Warboss").endswith("Warboss")
        assert step_title(mode, "some_new_tool")             # unknown tools still get a title


def test_no_games_workshop_assets_referenced():
    css = (Path(__file__).resolve().parent.parent / "wh40k" / "ui" / "terminal.css").read_text(encoding="utf-8")
    assert "url(" not in css.replace("url()", "")            # no external images; styling is CSS only


# ---------------------------------------------------------------- calculator form

def test_structured_result_matches_text_report():
    a = calc()
    assert a["ok"]
    assert abs(a["mean_killed"] - 2.20) < 0.06
    assert f"on average {a['mean_killed']:.2f} of 5" in a["report"]
    assert abs(sum(a["killed_dist"].values()) - 1) < 1e-6
    assert [w["weapon"] for w in a["per_weapon"]] == ["Lascannon", "Leman Russ battle cannon"]


def test_ability_toggles_round_trip():
    a = calc()
    unknown, applied, _ = L.ability_choices(a)
    assert "Armoured Spearhead" in applied and "Armoured Spearhead" in unknown
    forced = calc(use_abilities=["Armoured Spearhead"])
    assert forced["mean_killed"] > a["mean_killed"] + 0.3
    ignored = calc(ignore_abilities=["Armoured Spearhead"])
    assert abs(ignored["mean_killed"] - 1.90) < 0.08


def test_extra_weapons_and_errors():
    a = calc(weapons=[], extra_weapons="1 lascannon")
    assert a["ok"] and [w["name"] for w in a["weapons"]] == ["Lascannon"]
    assert not calc(weapons=[], extra_weapons="")["ok"]
    assert calc(target_value=None)["error"] == "pick_units"
    assert "wh-warning" in L.summary_markdown(PLAIN, calc(target_value=None))


def test_unit_setup_defaults():
    s = L.unit_setup("Boyz||Orks", "Shooting", 20)
    assert (s["min"], s["max"], s["models"]) == (10, 20, 20)
    assert "18x Shoota" in s["selected"] and not any("Slugga" in x for x in s["selected"])   # 24.07
    assert any("Slugga" in x for x in s["choices"])
    s = L.unit_setup("Death Korps Of Krieg||Astra Militarum", "Shooting", 20)
    assert (s["min"], s["max"]) == (10, 20) and "18x Lasgun" in s["selected"]
    s = L.unit_setup("Intercessor Squad||Space Marines", "Fight", 5)
    assert s["selected"] == ["5x Knives and Fists"]
    assert "Captain" in s["leaders"]
    assert L.unit_setup(None, "Shooting")["choices"] == []


def test_unit_options_composition_with_or_rows():
    o = combat.unit_options("Death Korps of Krieg", "Astra Militarum")
    assert (o["min_models"], o["max_models"]) == (10, 20)


def test_abilities_markdown_headings_separated():
    md = L.abilities_markdown(PLAIN, calc())
    assert "\n\n**Not applied" in md          # heading separated from the previous list


def test_chart_updates_never_send_axis_limits():
    # Regression (2026-11-16): sending y_lim together with new data made Gradio's BarPlot keep the old bars.
    import inspect
    from wh40k.ui import app
    src = inspect.getsource(app)
    assert "y_lim=" not in src.replace("Never send y_lim", "")


def test_chart_x_axis_in_numeric_order():
    # Regression (2026-11-16): text labels were sorted alphabetically (0, 1, 10, 11, ..., 2) on 20-model targets.
    from wh40k.ui import app
    demo = app.build()
    plots = [b for b in demo.blocks.values() if type(b).__name__ == "BarPlot"]
    assert len(plots) == 2 and all(p.sort == L.CASUALTY_ORDER for p in plots)
    labels = list(L.distribution_frame(calc(target_value="Cadian Shock Troops||Astra Militarum",
                                            target_models=20))["Models destroyed"])
    assert all(l in L.CASUALTY_ORDER for l in labels)
    assert sorted(labels, key=L.CASUALTY_ORDER.index) == [str(i) for i in range(len(labels))]


def test_chart_frame_changes_with_attacker():
    # The data behind the chart must differ for the reported repro (Cadian Shock Troops vs Chimera)
    a = calc(attacker_value="Cadian Shock Troops||Astra Militarum", attacker_models=10, weapons=["9x Lasgun"],
             target_value="Swooping Hawks||Aeldari")
    b = calc(attacker_value="Chimera||Astra Militarum", attacker_models=1,
             weapons=["1x Heavy bolter", "1x Lasgun array", "1x Multi-laser"], target_value="Swooping Hawks||Aeldari")
    fa, fb = L.distribution_frame(a), L.distribution_frame(b)
    assert list(fa["Chance (%)"]) != list(fb["Chance (%)"])


def test_weapon_count_table():
    import pandas as pd
    s = L.unit_setup("Cadian Shock Troops||Astra Militarum", "Shooting", 20)
    rows = {r[1]: r for r in s["rows"]}
    assert rows["Lasgun"][0] == rows["Lasgun"][2] > 0              # default loadout fires
    assert rows["Meltagun"][0] == 0 and rows["Plasma gun"][0] == 0  # optional weapons start at 0
    assert s["wargear"] and any("meltagun" in w.lower() for w in s["wargear"])
    # The user's case: a 20-model squad firing two meltaguns and two plasma guns
    table = pd.DataFrame([[16, "Lasgun", 18], [2, "Meltagun", 0], [2, "Plasma gun", 0], [0, "Laspistol", 2]],
                         columns=L.WEAPON_HEADERS)
    assert L.weapons_from_table(table) == ["16 Lasgun", "2 Meltagun", "2 Plasma gun"]
    a = calc(attacker_value="Cadian Shock Troops||Astra Militarum", attacker_models=20, weapons=table)
    fired = {w["name"].split(" - ")[0].split(" – ")[0]: w["count"] for w in a["weapons"]}
    assert fired.get("Meltagun") == 2 and fired.get("Lasgun") == 16
    assert any(n.startswith("Plasma gun") and c == 2 for n, c in fired.items())
    # bad / empty cells are ignored, list-of-strings input still works
    assert L.weapons_from_table([[None, "Lasgun", 9], ["x", "Meltagun", 0]]) == []
    assert L.weapons_from_table(["1x Lascannon"]) == ["1x Lascannon"]


def test_attacker_leader_from_form():
    s = L.leader_setup("Boyz||Orks", "Warboss", "Fight")
    assert s["selected"] == ["1x Kustom Choppa"]
    assert L.leader_setup("Boyz||Orks", "None", "Fight")["choices"] == []
    a = calc(attacker_value="Boyz||Orks", attacker_models=10, weapons=["9x Choppa", "1x Kustom Choppa"],
             target_value=INTERCESSORS, target_models=10, phase="Fight", charged=True,
             attacker_leader="Warboss", leader_weapons=["1x Kustom Choppa"])
    assert a["ok"] and a["attacker_leader"] == "Warboss"
    assert "led by **Warboss**" in L.summary_markdown(PLAIN, a)
    # leader weapons alone are enough to calculate
    b = calc(attacker_value="Boyz||Orks", weapons=[], target_value=INTERCESSORS, phase="Fight",
             attacker_leader="Warboss", leader_weapons=["1x Kustom Choppa"])
    assert b["ok"] and [w["name"] for w in b["weapons"]] == ["Kustom Choppa [Warboss]"]


def test_agent_tool_accepts_attacker_leader():
    from wh40k.agent import calculate_attack
    rep = calculate_attack("Boyz", "Intercessor Squad", phase="fight", charged=True, attacker_models=10,
                           target_models=10, attacker_leader="Warboss")
    assert "led by Warboss" in rep


def test_unit_sizes_and_clamping():
    # Krieg is "1 Watchmaster and 9 Troopers OR 2 and 18": 10 or 20 only, not 15
    krieg = combat._datasheet("Death Korps of Krieg", "Astra Militarum")["id"]
    assert combat.unit_sizes(krieg) == [(10, 10), (20, 20)]
    assert combat.sizes_text(combat.unit_sizes(krieg)) == "10 or 20 models"
    # Only full strength is a hard limit: fewer models are casualties (requested 2026-11-16, replaced snapping)
    assert [combat.capped_size([(10, 10), (20, 20)], n) for n in (-2, 3, 15, 20, 30)] == [1, 3, 15, 20, 20]
    assert [combat.starting_size([(10, 10), (20, 20)], n) for n in (3, 10, 15, 20)] == [10, 10, 20, 20]
    assert combat.starting_size([(5, 10)], 7) == 7 and combat.starting_size([(5, 10)], 3) == 5
    c = L.clamp_models("Cadian Shock Troops||Astra Militarum", 30)
    assert c["changed"] and c["value"] == 20 and "more than Cadian Shock Troops can have (20" in c["note"]
    for n in (4, 15, 20):                                    # casualties: any count up to full strength
        assert not L.clamp_models("Cadian Shock Troops||Astra Militarum", n)["changed"]
    assert L.clamp_models("Intercessor Squad||Space Marines", None) == {"value": None, "changed": False, "note": None}
    assert L.unit_setup("Cadian Shock Troops||Astra Militarum", "Shooting", 30)["models"] == 20
    s = L.unit_setup("Death Korps Of Krieg||Astra Militarum", "Shooting", 15)
    assert s["models"] == 15 and "Full strength: 10 or 20 models" in L.size_info(s)
    # the calculation checks again and says so; under-strength targets are used as given
    a = calc(attacker_models=1, target_models=12)
    assert a["ok"] and a["target_models"] == 10 and any("12 is more than" in n for n in a["size_notes"])
    assert "12 is more than" in L.summary_markdown(PLAIN, a)
    b = calc(attacker_models=1, target_models=3)
    assert b["ok"] and b["target_models"] == 3 and b["size_notes"] == []


def test_loadout_warnings():
    cadian = "Cadian Shock Troops||Astra Militarum"

    def warn(rows, models=20, unit=cadian, phase="Shooting"):
        return L.loadout_warnings(unit, phase, models, [[c, w, 0] for c, w in rows])

    # legal: 20 models, 4 special weapons (no more than 2 of a kind), lasguns reduced to match
    assert warn([(14, "Lasgun"), (2, "Meltagun"), (2, "Plasma gun"), (2, "Laspistol")]) == []
    # lasguns not reduced for the swapped-in weapons
    assert any("Lasgun: 16 fired plus 4" in w for w in warn([(16, "Lasgun"), (2, "Meltagun"), (2, "Plasma gun")]))
    # 10 models: one special weapon per type, two in total
    w = warn([(7, "Lasgun"), (2, "Meltagun"), (1, "Plasma gun")], models=10)
    assert any(x.startswith("Meltagun: 2 fired") for x in w)
    assert warn([(1, "Lascannon")]) == []                     # not a weapon of this unit: not checked
    # under strength: 15 left of a 20-model squad may still have 4 special weapons (limits from the starting size)
    assert warn([(10, "Lasgun"), (2, "Meltagun"), (2, "Plasma gun")], models=15) == []
    w = warn([(10, "Lasgun"), (3, "Meltagun")], models=15)
    assert any("Meltagun: 3 fired" in x and "started with 20 models" in x for x in w)
    lr = "Leman Russ Battle Tank||Astra Militarum"
    assert warn([(1, "Lascannon"), (1, "Leman Russ battle cannon"), (2, "Heavy bolter")], 1, lr) == []
    assert any("at most 3." in x for x in warn([(1, "Lascannon"), (4, "Heavy bolter")], 1, lr))
    # warnings are shown with the result but never change it
    table = [[14, "Lasgun", 18], [3, "Meltagun", 0]]
    a = calc(attacker_value=cadian, attacker_models=20, weapons=table)
    assert a["ok"] and a["loadout_warnings"] and any(w["count"] == 3 for w in a["weapons"])
    assert "Loadout check" in L.summary_markdown(PLAIN, a)
    assert calc()["loadout_warnings"] == []                      # plain spec lists aren't checked


def test_leader_weapon_count_table():
    s = L.leader_setup("Boyz||Orks", "Warboss", "Fight")
    assert ["1x Kustom Choppa"] == s["selected"] and any(r[1] == "Kustom Choppa" and r[0] == 1 for r in s["rows"])
    table = [[r[0] * 2 if r[1] == "Kustom Choppa" else r[0], r[1], r[2]] for r in s["rows"]]
    a = calc(attacker_value="Boyz||Orks", attacker_models=10, weapons=[], target_value=INTERCESSORS, phase="Fight",
             attacker_leader="Warboss", leader_weapons=table)
    assert a["ok"] and [(w["name"], w["count"]) for w in a["weapons"]] == [("Kustom Choppa [Warboss]", 2)]


def test_swap_attacker_and_target():
    from wh40k.ui import app
    out = app._swap("Astra Militarum", LR, 1, "None", "Orks", "Boyz||Orks", 20, "Warboss", "Shooting", PLAIN)
    (a_fac, a_unit, a_models, weapons, a_lead, lead_ws, wargear,
     t_fac, t_unit, t_models, t_lead, use_ab, ign_ab, recalc) = out
    assert a_fac["value"] == "Orks" and a_unit["value"] == "Boyz||Orks" and a_models["value"] == 20
    assert a_lead["value"] == "Warboss" and lead_ws["visible"]
    assert any(r[1] == "Shoota" and r[0] == 18 for r in weapons["value"])       # new attacker's default loadout
    assert t_fac["value"] == "Astra Militarum" and t_unit["value"] == LR and t_models["value"] == 1
    assert t_lead["value"] == "None"
    assert use_ab["visible"] is False and recalc["visible"] is False


def test_frames():
    a = calc()
    d = L.distribution_frame(a)
    assert list(d.columns) == ["Models destroyed", "Chance (%)"] and len(d) == 6
    assert abs(d["Chance (%)"].sum() - 100) < 0.5
    assert len(L.per_weapon_frame(a)) == 2
    assert L.distribution_frame({"ok": False}).empty


# ---------------------------------------------------------------- chat helpers

def test_step_titles_from_events():
    assert L.step_for_event(PLAIN, "get_unit_datasheet", "unit_name='Warboss', faction='Orks'") == \
        "Looking up datasheet: Warboss"
    assert "Warboss → Intercessor Squad" in L.step_for_event(
        TERMINAL, "calculate_attack", "attacker='Warboss', target='Intercessor Squad', phase='fight'")
    assert "charged=True" in L.step_for_event(PLAIN, "calculate_attack", "added from the question: charged=True")
    # the model may send faction first: the label must still name the detachment (seen 2026-11-16)
    assert L.step_for_event(PLAIN, "get_detachment", "faction='Astra Militarum', name='Combined Arms'") == \
        "Looking up detachment: Combined Arms"
    assert L.step_for_event(PLAIN, "get_detachment", "faction='Orks'") == "Looking up detachment: Orks"


def test_format_answer_puts_calculator_lines_in_code_block():
    ans = "About 2.2 die.\n\n---\nCalculator output (exact figures):\nRESULT: on average 2.20 of 5 models destroyed"
    out = L.format_answer(ans)
    assert "```text\nRESULT: on average 2.20 of 5" in out and out.startswith("About 2.2 die.")
    assert L.format_answer("plain answer") == "plain answer"


def test_sources_ignore_calculator_numbers():
    ans = ("Mortal wounds are allocated per Core Rules 06.02.\n\n---\nCalculator output (exact figures):\n"
           "RESULT: on average 11.08 of 20 models destroyed")
    md = L.sources_markdown(PLAIN, ans)
    assert "06.02" in md and "11.08" not in md
    ans = "See Core Rules 06.02.\n\n**Breakdown (written by the calculator)**\n- destroys **13.08 models**"
    assert "13.08" not in L.sources_markdown(PLAIN, ans)
    assert "No rules sections" in L.sources_markdown(PLAIN, "No citations here.")


def test_status_never_raises():
    info = L.status("definitely-not-a-model:0b")
    assert set(info) >= {"online", "model_present", "gpu", "missing_data"}
    assert info["model_present"] is False
    md = L.warnings_markdown(PLAIN, info)
    assert ("isn't installed" in md) or ("isn't reachable" in md)


def test_chat_models_only_tool_capable():
    models = L.chat_models("qwen3.5:9b")
    assert models and models[0] == "qwen3.5:9b" or not L.status()["online"]
    assert not any("embed" in m for m in models)          # embedding-only models excluded
    assert L.chat_models("not-installed:1b")[-1] != "" # never empty


def test_mode_js_returns_one_value_per_input():
    from wh40k.ui import theme
    assert "return [mode, model]" in theme.MODE_JS
    assert theme.SAVED_MODE_JS.startswith("(mode, model) =>")


def test_app_builds():
    from wh40k.ui.app import build
    demo = build()
    assert demo is not None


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
