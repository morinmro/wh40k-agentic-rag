"""Checks detachment lookups (regression for "the tool can't answer detachment questions", 2026-11-16).

Run:  python tests/test_detachments.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k import stats  # noqa: E402


def test_get_detachment_full_rules():
    t = stats.get_detachment("Gladius Task Force")
    assert t.startswith("DETACHMENT: Gladius Task Force (faction: Space Marines)")
    assert "Codex Discipline" in t and "additional time" in t
    for name, cost in [("Adept of the Codex", 20), ("Artificer Armour", 15), ("Laurels of Triumph", 20),
                       ("Standard of the Emperor Ascendant", 25)]:
        assert f"{name} ({cost} pts)" in t, name
    assert "STRATAGEMS (6)" in t
    for s in ("A WORTHY DEATH", "ADAPTIVE STRATEGY", "ARMOUR OF CONTEMPT", "MIGHT OF ANGELS", "RESPONSIVE TACTICS",
              "STORM OF DEVASTATION"):
        assert s in t, s


def test_fuzzy_names_and_wrong_faction():
    assert stats.get_detachment("gladius").startswith("DETACHMENT: Gladius Task Force")
    assert stats.get_detachment("Gladius Task Force detachment").startswith("DETACHMENT: Gladius Task Force")
    # a wrong faction guess must not hide the detachment
    assert stats.get_detachment("Gladius Task Force", "Orks").startswith("DETACHMENT: Gladius Task Force")
    assert stats.get_detachment("Totally Made Up Detachment XYZ").startswith("No detachment matching")


def test_same_name_in_two_factions_is_flagged():
    t = stats.get_detachment("Infestation Swarm")
    assert "other close matches" in t and ("Tyranids" in t and "Genestealer Cults" in t)
    assert "faction: Tyranids" in stats.get_detachment("Infestation Swarm", "Tyranids")


def test_detachment_without_rule_says_so():
    assert "(no detachment rule in the data for this detachment)" in stats.get_detachment("Black Spear Task Force")


def test_list_detachments():
    t = stats.list_detachments("Space Marines")
    assert "Gladius Task Force" in t and "Ironstorm Spearhead" in t
    assert "Boarding Actions" in t                       # other game types listed separately
    assert stats.list_detachments("Not A Faction").startswith("Unknown faction")


def test_output_fits_agent_limit():
    from wh40k.agent import MAX_TOOL_CHARS
    longest = max(len(stats.get_detachment(d["name"], stats._factions()[d["faction_id"]]))
                  for d in stats._detachment_index())
    assert longest <= MAX_TOOL_CHARS


def test_search_tools_fall_back_to_detachment_names():
    # These used to answer "not found", which made the model give up
    assert stats.search_abilities("Gladius Task Force").startswith("DETACHMENT: Gladius Task Force")
    s = stats.search_stratagems("Gladius Task Force stratagems")
    assert "ARMOUR OF CONTEMPT" in s or "STORM OF DEVASTATION" in s
    # normal searches unchanged
    assert stats.search_abilities("Codex Discipline").startswith("DETACHMENT RULE: Codex Discipline")


def test_combined_arms_reported_case():
    # Reported 2026-11-16 ("cannot find a detachment called Combined Arms") - came from an app still running old code
    t = stats.get_detachment("Combined Arms")
    assert t.startswith("DETACHMENT: Combined Arms (faction: Astra Militarum)") and "Born Soldiers" in t
    assert stats.detachments_mentioned("Describe the Combined Arms detachment.") == \
        [("Combined Arms", ["Astra Militarum"])]
    assert stats.search_abilities("Combined Arms").startswith("DETACHMENT: Combined Arms")


def test_detachments_mentioned():
    assert stats.detachments_mentioned("What does the Gladius Task Force detachment do?") == \
        [("Gladius Task Force", ["Space Marines"])]
    assert stats.detachments_mentioned("How many CP do I gain each turn?") == []


def test_sql_filter_ignores_words_inside_strings():
    assert "Only a single" not in stats.run_sql("SELECT name FROM detachments WHERE name LIKE '%detach%'")
    assert "Only a single" not in stats.run_sql("SELECT name FROM factions WHERE name = 'Create'")
    for bad in ("DELETE FROM datasheets", "SELECT 1; DROP TABLE datasheets", "SELECT * FROM x WHERE 1=1; DETACH x",
                "ATTACH DATABASE 'x.db' AS y"):
        assert stats.run_sql(bad) == "Only a single read-only SELECT statement is allowed.", bad


def test_agent_tool():
    from wh40k.agent import TOOLS, get_detachment
    assert "get_detachment" in TOOLS
    assert get_detachment("Gladius Task Force").startswith("DETACHMENT:")
    assert get_detachment(faction="Orks").startswith("DETACHMENTS for Orks")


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
