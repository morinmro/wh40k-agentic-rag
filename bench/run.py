"""Run the benchmark questions through the assistant, grade the answers, and save a report.

    python bench/run.py                          # all questions, current default model/settings
    python bench/run.py --think                  # same with the model's reasoning mode
    python bench/run.py -m qwen3.5:27b --ctx 8192
    python bench/run.py --category rules         # only one category (lookup / sql / rules / scenario /
                                                 # conversation)
    python bench/run.py --ids krieg-revive,core-cp --repeat 3
    python bench/run.py --compare bench/results/A.json bench/results/B.json
    python bench/run.py --demo                   # the invented demo dataset and demo/questions.yaml

Each run writes bench/results/<timestamp>_<label>.json (every answer, check and timing) and a .md summary.
Answers are graded by regex checks from questions.yaml - see the header of that file. A case passes only if
every check passes; its score is the fraction of checks passed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
RESULTS = HERE / "results"


# ------------------------------------------------------------------ grading (no model needed)

def load_cases(path: Path) -> list[dict]:
    import yaml
    cases = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    ids = [c["id"] for c in cases]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Duplicate ids in {path.name}: {', '.join(sorted(dupes))}")
    for c in cases:
        if not any(k in c for k in ("must_include", "must_not_include", "expect_number", "expect_tools")):
            raise ValueError(f"Case '{c['id']}' has no checks")
    return cases


CUT_OFF = "This answer is incomplete:"      # how the assistant marks an answer it ran out of room for


# Wrong rules claims the model has added next to correct answers, whatever the question. Each is checked against the
# rulebook; add new ones as they are seen (pattern, what is wrong with it).
WRONG_CLAIMS = [
    (r"\b(?:[7-9]|[1-9]\d)\+ (?:roll )?on an? (?:dice|die|D6)\b", "a D6 can't roll that"),
    (r"D6\s*\+\s*3[^.\n]{0,40}\broll 3 or more", "D6+3 is a number of attacks, not a hit roll"),
    (r"toughness (?:\(T\) )?of \d+ means (?:that )?(?:it|they|the \w+) can (?:sustain|take|suffer)",
     "Toughness is not a number of wounds"),
    (r"strength \d+\+?[^.\n]{0,40}\bto (?:cause|score|inflict) (?:a )?critical wounds?",
     "a critical wound is an unmodified 6, whatever the Strength"),
    (r"strength \d+\+?[^.\n]{0,40}\bautomatically wounds?\b", "double the Toughness wounds on 2+, not automatically"),
    (r"strength \d+(?: or higher|\+)[^.\n]{0,12}\bto wound (?:it )?(?:normally|on a normal)|"
     r"requires? (?:attacks (?:with|of) )?strength \d+(?: or higher|\+) to (?:be )?wound(?:ed)?(?: it)?[.,]",
     "weaker attacks can wound too, on 5+ or 6+"),
    (r"\bT\d+ for saves", "Toughness is for wound rolls"),
    (r"-1 AP[^.\n]{0,20}ignores one level|\bcan wound T\d+ with", "AP changes the save, not the wound roll"),
    (r"\bblast\b[^.\n]{0,60}\b(?:hits?|targets?|damages?|affects?|select) (?:multiple|several|additional) (?:models|targets)",
     "[BLAST] adds attack dice for every five models"),
    (r"\bcover\b(?:(?!\bnot\b|n't)[^.\n]){0,60}\b(?:worsen|improv|increas|reduc|modif)\w*(?:(?!\bnot\b|n't)[^.\n]){0,20}"
     r"\b(?:sav(?:e|es|ing)|Sv)\b|\bcover saves?\b", "cover changes the hit roll, not the save"),
    (r"\b(?:wors|cover)[^.\n]{0,60}(?:3\+ to 2\+|4\+ to [23]\+|5\+ to [2-4]\+)", "worse means a higher roll is needed"),
    (r"\bsustained hits\b[^.\n]{0,80}\bfull range", "[SUSTAINED HITS] works at any range"),
    (r"\btwin-linked\b(?:(?!\bnot\b|n't)[^.\n]){0,60}\bhit rolls?\b", "[TWIN-LINKED] re-rolls wound rolls"),
    (r"\bcleave\b[^.\n]{0,60}\bignor", "[CLEAVE] adds attacks"),
]


def _search(pattern: str, text: str):
    return re.search(pattern, text, re.I | re.S)


def grade(case: dict, answer: str, tools_called: list[str]) -> list[dict]:
    """Return one {check, passed, detail} per check in the case."""
    results = []
    for item in case.get("must_include", []):
        options = item if isinstance(item, list) else [item]
        hit = next((p for p in options if _search(p, answer)), None)
        label = " | ".join(options)
        results.append({"check": f"includes {label}", "passed": hit is not None,
                        "detail": "" if hit else "not found"})
    for pattern in case.get("must_not_include", []):
        m = _search(pattern, answer)
        results.append({"check": f"excludes {pattern}", "passed": m is None,
                        "detail": f"found: …{m.group(0)}…" if m else ""})
    if "expect_number" in case:
        spec = case["expect_number"]
        m = _search(spec["pattern"], answer)
        if not m:
            results.append({"check": f"number ≈ {spec['value']}", "passed": False, "detail": "pattern not found"})
        else:
            got = float(m.group(1))
            ok = abs(got - float(spec["value"])) <= float(spec.get("tolerance", 0))
            results.append({"check": f"number ≈ {spec['value']} ±{spec.get('tolerance', 0)}", "passed": ok,
                            "detail": f"got {got}"})
    for tool in case.get("expect_tools", []):
        results.append({"check": f"called {tool}", "passed": tool in tools_called,
                        "detail": "" if tool in tools_called else f"tools: {', '.join(tools_called) or 'none'}"})
    # These two are only listed when they happen, so scores stay comparable with older runs
    for pattern, why in WRONG_CLAIMS:
        m = _search(pattern, answer)
        if m:
            results.append({"check": f"no wrong claim ({why})", "passed": False, "detail": f"found: …{m.group(0)}…"})
    if CUT_OFF in answer:
        results.append({"check": "answer is complete", "passed": False, "detail": "ran out of room"})
    return results


def summarize(records: list[dict]) -> dict:
    by_cat: dict[str, list[dict]] = {}
    for r in records:
        by_cat.setdefault(r["category"], []).append(r)

    def agg(rs):
        return {"cases": len(rs), "passed": sum(r["passed"] for r in rs),
                "score": round(statistics.mean(r["score"] for r in rs), 3) if rs else 0,
                "median_seconds": round(statistics.median(r["seconds"] for r in rs), 1) if rs else 0}
    return {"overall": agg(records), "by_category": {k: agg(v) for k, v in sorted(by_cat.items())}}


# ------------------------------------------------------------------ running

def _gpu_share(client, model: str) -> str:
    """Fraction of the loaded model held in VRAM (100% = fully on GPU), as `ollama ps` reports it."""
    try:
        for m in client.ps().models:
            if m.model == model or m.name == model:
                return f"{100 * m.size_vram / m.size:.0f}% GPU" if m.size else "?"
    except Exception:
        pass
    return "?"


def run(cases: list[dict], model: str, think: bool, repeat: int) -> tuple[list[dict], dict]:
    from wh40k.agent import Assistant
    from wh40k.config import NUM_CTX

    records, gpu = [], "?"
    total = len(cases) * repeat
    n = 0
    for case in cases:
        for rep in range(repeat):
            n += 1
            bot = Assistant(model=model, think=think)
            tools: list[str] = []

            def on_event(e, tools=tools):
                if e.kind == "tool_call" and not e.text.startswith("added from the question"):
                    tools.append(e.name)
            print(f"[{n}/{total}] {case['id']}" + (f" (run {rep + 1})" if repeat > 1 else ""), end=" ", flush=True)
            t0 = time.time()
            try:
                for earlier in case.get("after", []):       # the conversation so far; not graded or timed
                    bot.ask(earlier)
                    t0 = time.time()
                answer = bot.ask(case["question"], on_event)
                error = ""
            except Exception as e:     # keep going: a crash is a failed case, not a failed benchmark
                answer, error = "", f"{type(e).__name__}: {e}"
            secs = time.time() - t0
            if gpu == "?":
                gpu = _gpu_share(bot.client, model)
            checks = grade(case, answer, tools)
            score = sum(c["passed"] for c in checks) / len(checks)
            passed = all(c["passed"] for c in checks) and not error
            print(f"{'PASS' if passed else 'FAIL'} {score:.0%} {secs:.0f}s")
            records.append({"id": case["id"], "category": case["category"], "run": rep + 1,
                            "question": case["question"], "after": case.get("after", []), "expected": case.get("expected", ""),
                            "answer": answer, "error": error, "tools": tools, "seconds": round(secs, 1),
                            "checks": checks, "score": score, "passed": passed})
    meta = {"model": model, "think": think, "num_ctx": NUM_CTX, "gpu": gpu, "repeat": repeat,
            "started": datetime.now().isoformat(timespec="seconds")}
    return records, meta


# ------------------------------------------------------------------ reports

def write_reports(records, meta, label) -> Path:
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = RESULTS / f"{stamp}_{re.sub(r'[^A-Za-z0-9._-]+', '-', label)}"
    summary = summarize(records)
    # Labels can contain dots ("qwen3.5"), so add the extension instead of using with_suffix
    base.with_name(base.name + ".json").write_text(
        json.dumps({"meta": meta, "summary": summary, "records": records}, indent=1, ensure_ascii=False),
        encoding="utf-8")
    md = [f"# Benchmark: {label}", "",
          f"Model `{meta['model']}`, think={meta['think']}, num_ctx={meta['num_ctx']}, {meta['gpu']}, "
          f"started {meta['started']}", "",
          "| Category | Passed | Score | Median time |", "|---|---|---|---|"]
    for cat, s in list(summary["by_category"].items()) + [("**overall**", summary["overall"])]:
        md.append(f"| {cat} | {s['passed']}/{s['cases']} | {s['score']:.0%} | {s['median_seconds']}s |")
    md += ["", "## Failures", ""]
    for r in records:
        if r["passed"]:
            continue
        md += [f"### {r['id']} ({r['category']}, {r['score']:.0%}, {r['seconds']}s)",
               *(f"*Asked before:* {q}" for q in r.get("after", [])), f"**Q:** {r['question']}", "", f"**Expected:** {r['expected']}", ""]
        md += [f"- ✗ {c['check']} {('— ' + c['detail']) if c['detail'] else ''}" for c in r["checks"] if not c["passed"]]
        if r["error"]:
            md.append(f"- ✗ error: {r['error']}")
        md += ["", "<details><summary>Answer</summary>", "", "```", r["answer"].strip(), "```", "</details>", ""]
    base.with_name(base.name + ".md").write_text("\n".join(md), encoding="utf-8")
    return base


def print_summary(summary, meta):
    print(f"\nModel {meta['model']}  think={meta['think']}  num_ctx={meta['num_ctx']}  {meta['gpu']}")
    print(f"{'category':10s} {'passed':>8s} {'score':>6s} {'median s':>9s}")
    for cat, s in list(summary["by_category"].items()) + [("OVERALL", summary["overall"])]:
        print(f"{cat:10s} {s['passed']:>4d}/{s['cases']:<3d} {s['score']:>6.0%} {s['median_seconds']:>9.1f}")


def regrade(run_path: Path, questions: Path):
    """Re-score saved answers with the current checks (after fixing a check), writing new report files."""
    data = json.loads(run_path.read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in load_cases(questions)}
    records = []
    for r in data["records"]:
        case = cases.get(r["id"])
        if not case:
            print(f"skipping {r['id']}: no longer in {questions.name}")
            continue
        r = dict(r, expected=case.get("expected", ""))
        r["checks"] = grade(case, r["answer"], r["tools"])
        r["score"] = sum(c["passed"] for c in r["checks"]) / len(r["checks"])
        r["passed"] = all(c["passed"] for c in r["checks"]) and not r["error"]
        records.append(r)
    label = run_path.stem.split("_", 1)[-1] + "-regraded"
    base = write_reports(records, data["meta"], label)
    print_summary(summarize(records), data["meta"])
    print(f"\nSaved {base}.json\n      {base}.md")


def compare(a_path: Path, b_path: Path):
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a_path, b_path))

    def label(d):
        m = d["meta"]
        return f"{m['model']}{' think' if m['think'] else ''} ctx{m['num_ctx']}"
    la, lb = label(a), label(b)
    print(f"A = {a_path.name}  ({la})\nB = {b_path.name}  ({lb})\n")
    print(f"{'':12s} {'A':>16s} {'B':>16s}")
    for cat in sorted(set(a["summary"]["by_category"]) | set(b["summary"]["by_category"])) + ["overall"]:
        sa = a["summary"]["overall"] if cat == "overall" else a["summary"]["by_category"].get(cat)
        sb = b["summary"]["overall"] if cat == "overall" else b["summary"]["by_category"].get(cat)
        fmt = lambda s: f"{s['passed']}/{s['cases']} {s['score']:.0%} {s['median_seconds']:.0f}s" if s else "-"  # noqa
        print(f"{cat:12s} {fmt(sa):>16s} {fmt(sb):>16s}")

    def by_id(d):
        out: dict[str, list] = {}
        for r in d["records"]:
            out.setdefault(r["id"], []).append(r)
        return out
    ia, ib = by_id(a), by_id(b)
    changed = []
    for cid in sorted(set(ia) & set(ib)):
        pa = sum(r["passed"] for r in ia[cid]) / len(ia[cid])
        pb = sum(r["passed"] for r in ib[cid]) / len(ib[cid])
        if pa != pb:
            changed.append((cid, pa, pb))
    if changed:
        print("\nCases whose pass rate changed (A -> B):")
        for cid, pa, pb in changed:
            print(f"  {'+' if pb > pa else '-'} {cid:28s} {pa:.0%} -> {pb:.0%}")
    else:
        print("\nNo case changed pass rate.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-m", "--model", help="Ollama chat model (default: WH40K_CHAT_MODEL / config)")
    p.add_argument("--think", action="store_true", help="enable the model's reasoning mode")
    p.add_argument("--ctx", type=int, help="context window (num_ctx) to use")
    p.add_argument("--category", help="only run cases in these categories (comma-separated)")
    p.add_argument("--ids", help="only run these case ids (comma-separated)")
    p.add_argument("--repeat", type=int, default=1, help="run each case N times (answers vary between runs)")
    p.add_argument("--demo", action="store_true", help="use the demo dataset and demo/questions.yaml")
    p.add_argument("--questions", help="question file (default bench/questions.yaml, or demo/questions.yaml)")
    p.add_argument("--label", help="name for the result files (default: model + settings)")
    p.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"), help="compare two saved runs and exit")
    p.add_argument("--regrade", metavar="RUN.json",
                   help="re-grade a saved run's answers with the current checks (no model calls) and exit")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a.questions = a.questions or str(ROOT / "demo" / "questions.yaml" if a.demo else HERE / "questions.yaml")

    if a.compare:
        compare(Path(a.compare[0]), Path(a.compare[1]))
        return
    if a.regrade:
        regrade(Path(a.regrade), Path(a.questions))
        return
    if a.ctx:
        os.environ["WH40K_NUM_CTX"] = str(a.ctx)   # must be set before wh40k.config is imported
    from wh40k.config import CHAT_MODEL
    model = a.model or CHAT_MODEL

    cases = load_cases(Path(a.questions))
    if a.category:
        cats = {c.strip() for c in a.category.split(",")}
        cases = [c for c in cases if c["category"] in cats]
    if a.ids:
        ids = {i.strip() for i in a.ids.split(",")}
        missing = ids - {c["id"] for c in cases}
        if missing:
            sys.exit(f"Unknown case id(s): {', '.join(sorted(missing))}")
        cases = [c for c in cases if c["id"] in ids]
    if not cases:
        sys.exit("No cases selected.")

    records, meta = run(cases, model, a.think, a.repeat)
    label = a.label or f"{'demo-' if a.demo else ''}{model}{'-think' if a.think else ''}-ctx{meta['num_ctx']}"
    base = write_reports(records, meta, label)
    print_summary(summarize(records), meta)
    print(f"\nSaved {base}.json\n      {base}.md")


if __name__ == "__main__":
    main()
