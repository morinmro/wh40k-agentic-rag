"""The full data pipeline on the invented demo dataset: generate it, build the database, split the demo rulebook
PDF, look units up and run the attack calculator. Needs no real data and no Ollama (embeddings are not built).

Run:  python -m pytest tests/test_demo.py
Each check runs in a subprocess with WH40K_DEMO=1, because wh40k.config picks its data folder at import time.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "demo"))
sys.path.insert(0, str(ROOT / "bench"))

_built = False


def demo_python(code: str) -> str:
    """Run `code` with the demo data (building it once) and return its stdout."""
    global _built
    env = dict(os.environ, WH40K_DEMO="1", PYTHONIOENCODING="utf-8")
    if not _built:
        subprocess.run([sys.executable, "build.py", "--demo", "--db"], cwd=ROOT, env=env, check=True,
                       capture_output=True)
        _built = True
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=env, capture_output=True,
                         text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_datasheet_lookup():
    text = demo_python("""
        from wh40k import stats
        print(stats.unit_datasheet("warden line squad"))
    """)
    assert "UNIT: Warden Line Squad  (faction: Iron Wardens" in text
    assert "20 models: 125 pts" in text
    assert "CAN BE LED BY: Warden Captain" in text
    assert "SOURCE:" not in text        # the demo has no source links
    # BS/WS written as on a datasheet ("4+"), like Sv and Ld - a bare "4" gets copied into answers
    assert "Pulse carbine | 24 | 1 | 4+ |" in text


def test_dice_values_explained():
    """Seen in the benchmark: "D6+3 (roll 3d6 and add 3)"."""
    note = json.loads(demo_python("""
        import json
        from wh40k import stats
        print(json.dumps([stats._dice_note(["D6+3", "1", "D6", "D6+3", None, "-", "2D6", "2D3+1"]),
                          stats._dice_note(["1", "D3"]),
                          stats.unit_datasheet("Bastion Tank"), stats.unit_datasheet("Warden Line Squad")]))
    """))
    assert note[0] == ("D6+3 = roll one D6, then add 3 to the result (4 to 9, average 6.5); "
                       "2D6 = roll two D6 and add them together (2 to 12, average 7); "
                       "2D3+1 = roll two D3 and add them together, then add 1 to the result (3 to 7, average 5)")
    assert note[1] == ""
    assert "DICE VALUES: D6+3 = roll one D6, then add 3 to the result (4 to 9, average 6.5)" in note[2]
    assert "DICE VALUES" not in note[3]


def test_unit_sizes_and_detachment():
    out = json.loads(demo_python("""
        import json
        from wh40k import combat, stats
        print(json.dumps({"line": combat.unit_sizes("900000001"), "stalkers": combat.unit_sizes("900000013"),
                          "det": stats.get_detachment("Devouring Tide")}))
    """))
    assert out["line"] == [[10, 10], [20, 20]] and out["stalkers"] == [[3, 6]]
    for name in ("Endless Hunger", "FRENZIED ASSAULT", "BURROW", "RAVENOUS CHARGE", "Adaptive Carapace"):
        assert name.lower() in out["det"].lower(), name


def test_rulebook_pdf_splits_into_sections():
    chunks = json.loads(demo_python("""
        import json
        from wh40k import build_rules
        from wh40k.config import RULE_SOURCES
        out = []
        for source, path, layout in RULE_SOURCES:
            out += build_rules.extract_core(source, path, supplements={}) if layout == "numbered" \\
                else build_rules.extract_updates(source, path)
        print(json.dumps(out))
    """))
    from rulebook import CORE_RULES, GLOSSARY, RULES_UPDATES
    expected = [n for _, sections in CORE_RULES for n, *_ in sections]
    assert [c["section"] for c in chunks if c["section"]] == expected
    titles = {c["title"].lower() for c in chunks}
    for heading, _ in GLOSSARY + RULES_UPDATES:
        assert heading.lower() in titles, heading
    wound = next(c for c in chunks if c["section"] == "05.02")
    assert wound["title"] == "Wound Rolls" and wound["chapter"] == "MAKING ATTACKS" and "twice T or more: 2+" in wound["text"]


def test_calculator_matches_hand_maths():
    # 9 carbines at half range = 18 shots, plus the Sergeant's pistol (his only gun, 24.07) = 19 shots;
    # 4+ to hit, S3 v T3 4+ to wound, 6+ save: 19 * 1/2 * 1/2 * 5/6 = 3.96
    report = demo_python("""
        from wh40k import combat
        print(combat.attack_report("Warden Line Squad", "Swarmling Brood", attacker_models=10, target_models=20,
                                   distance=10, trials=20000))
    """)
    line = next(ln for ln in report.splitlines() if ln.startswith("RESULT"))
    avg = float(line.split("on average ")[1].split(" of")[0])
    assert abs(avg - 19 * 5 / 24) < 0.1, line


def test_leader_ability_applies_to_attached_unit():
    report = demo_python("""
        from wh40k import combat
        print(combat.attack_report("Rending Stalkers", "Warden Line Squad", attacker_models=6, target_models=10,
                                   phase="fight", target_leader="Warden Captain", trials=2000))
    """)
    assert "11 models" in report and "Unyielding: Feel No Pain 6+" in report


def test_demo_question_files_are_valid():
    from retrieval import load
    from run import load_cases
    assert len(load_cases(ROOT / "demo" / "questions.yaml")) >= 10
    assert len(load(ROOT / "demo" / "retrieval.yaml")) >= 20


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
