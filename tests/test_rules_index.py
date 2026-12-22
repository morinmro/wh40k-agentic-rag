"""Checks the rules index structure, the glossary of defined terms, and wargear labelling.

Run:  python tests/test_rules_index.py      (needs `python build.py` to have been run)
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k import rules, stats  # noqa: E402
from wh40k.config import RULES_CHUNKS  # noqa: E402

CHUNKS = json.loads(RULES_CHUNKS.read_text(encoding="utf-8"))


def titled(title):
    return [c for c in CHUNKS if c["title"].lower().replace("‑", "-") == title.lower()]


def test_support_pages_are_their_own_sections():
    # These used to be swallowed by "24.38 [Twin-linked]"
    for title in ("Starting Strength And Half-strength", "Revived", "Destroyed", "Mixed Keywords In Units", "Faqs"):
        assert titled(title), title
    ss = titled("Starting Strength And Half-strength")[0]["text"]
    assert "attached unit" in ss.lower()
    twin = [c for c in CHUNKS if c["section"] == "24.38"]
    assert len(twin) == 1 and len(twin[0]["text"]) < 400 and "starting strength" not in twin[0]["text"].lower()


def test_no_control_characters():
    assert not [c["title"] for c in CHUNKS if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", c["text"])]


def test_all_numbered_sections_still_present():
    assert len({c["section"] for c in CHUNKS if c["section"]}) >= 155
    for s in ("05.02", "06.02", "08.02", "19.02", "24.38"):
        assert any(c["section"] == s for c in CHUNKS), s


def test_retrieval_finds_definitions():
    top = [c["title"] for c in rules.search_rules("below starting strength", 3)]
    assert "Starting Strength And Half‑strength" in top or "Starting Strength And Half-strength" in top, top
    top = [c["title"] for c in rules.search_rules("models returned to a unit after being destroyed", 3)]
    assert "Revived" in top, top


# Invented ability text (not from a datasheet) using the terms the glossary must recognise
FIELD_SURGEON = ("In your Command phase, if this unit is below its Starting Strength, return one destroyed "
                 "model to it.")


def test_glossary_attaches_definitions_once():
    seen = set()
    d = rules.definitions_for(FIELD_SURGEON, seen)
    assert "attached unit" in d.lower()                                       # Starting Strength definition
    assert "beyond its starting strength" in d.lower()                        # Revived
    assert rules.definitions_for(FIELD_SURGEON, seen) == ""                  # not repeated
    assert rules.definitions_for("What is the range of a lasgun?") == ""


def test_glossary_attached_units():
    d = rules.definitions_for("A Captain is leading a unit of Intercessors (an attached unit).")
    assert "19.01" in d and "19.02" in d


def test_rules_of_the_weapon_asked_about():
    asked = lambda q, unit="Leman Russ Battle Tank": stats.asked_weapon_abilities(q, unit, None)  # noqa: E731
    assert asked("What is the profile of the Leman Russ battle cannon?") == ["blast"]
    assert asked("How good are plasma cannons?") == ["blast", "hazardous"]
    assert asked("What does the heavy bolter do?") == ["sustained hits"]
    assert asked("What are the Toughness and Save of a Leman Russ Battle Tank?") == []
    assert asked("anything", "No Such Unit At All") == []
    seen = set()
    text = rules.weapon_ability_rules(["blast", "sustained hits", "anti-infantry", "no such ability"], seen)
    assert seen == {"24.05", "24.36", "24.03"} and "24.05" in text
    assert "every five models" in text and "Example" not in text and "12 models" not in text
    assert rules.weapon_ability_rules(["blast"], seen) == ""        # once per question


def test_wargear_marked_optional_or_default():
    krieg = stats.unit_datasheet("Death Korps of Krieg", "Astra Militarum")
    assert "[Wargear – OPTIONAL, only if the unit takes it] Death Korps Medi-pack" in krieg
    cmd = stats.unit_datasheet("Krieg Command Squad", "Astra Militarum")
    assert "[Wargear – in default loadout] Master Vox" in cmd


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
