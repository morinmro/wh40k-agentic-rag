"""Measure the rules retriever on its own, without the chat model: does the section that answers a question
come back in the top k?

    python bench/retrieval.py                 # all three search modes, k=5
    python bench/retrieval.py --k 3 -v        # also list each query's misses
    python bench/retrieval.py --demo          # the invented demo rulebook (demo/retrieval.yaml)

Each case in the YAML file is a question plus the rules sections that answer it, given as section numbers
("05.02") or, for unnumbered entries, exact titles ("Revived"). Metrics, averaged over cases:
  hit@1     the top result is one of the expected sections
  recall@k  share of a case's expected sections found in the top k
  MRR       1 / rank of the first expected section (0 if none in the top k)
Only the embedding model is needed (Ollama running), not the chat model.
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))


def _norm(s: str) -> str:
    return s.lower().replace("’", "'").replace("‑", "-").strip()


def matches(chunk: dict, ref: str) -> bool:
    return chunk["section"] == ref if ref[:2].isdigit() else _norm(chunk["title"]) == _norm(ref)


def score_case(results: list[dict], expected: list[str]) -> dict:
    """hit@1, recall and reciprocal rank for one query's ranked results."""
    found = [ref for ref in expected if any(matches(c, ref) for c in results)]
    rank = next((i for i, c in enumerate(results, 1) if any(matches(c, ref) for ref in expected)), None)
    return {"hit1": bool(results) and any(matches(results[0], ref) for ref in expected),
            "recall": len(found) / len(expected), "rr": 1 / rank if rank else 0.0,
            "missed": [ref for ref in expected if ref not in found]}


def load(path: Path) -> list[dict]:
    import yaml
    cases = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    for c in cases:
        if not c.get("sections"):
            raise ValueError(f"{c.get('id')}: no sections")
    return cases


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--demo", action="store_true", help="use the demo data and demo/retrieval.yaml")
    p.add_argument("--questions", help="question file (default bench/retrieval.yaml, or demo/retrieval.yaml)")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--modes", default="hybrid,dense,keyword", help="search modes to compare")
    p.add_argument("-v", "--verbose", action="store_true", help="list the expected sections each mode missed")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from wh40k import rules     # after argument parsing: --demo switches the data folder in wh40k.config

    path = Path(a.questions) if a.questions else (ROOT / "demo" / "retrieval.yaml" if a.demo else HERE / "retrieval.yaml")
    cases = load(path)
    modes = [m.strip() for m in a.modes.split(",")]
    print(f"{len(cases)} queries from {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}, k={a.k}\n")
    print(f"{'mode':8s} {'hit@1':>6s} {f'recall@{a.k}':>9s} {'MRR':>6s}")
    misses = {}
    for mode in modes:
        scored = []
        for c in cases:
            s = score_case(rules.search_rules(c["question"], k=a.k, mode=mode), [str(r) for r in c["sections"]])
            scored.append(s)
            if s["missed"]:
                misses.setdefault(mode, []).append((c["id"], s["missed"]))
        print(f"{mode:8s} {statistics.mean(s['hit1'] for s in scored):>6.0%} "
              f"{statistics.mean(s['recall'] for s in scored):>9.0%} {statistics.mean(s['rr'] for s in scored):>6.2f}")
    if a.verbose:
        for mode, rows in misses.items():
            print(f"\n{mode} missed:")
            for cid, refs in rows:
                print(f"  {cid:28s} {', '.join(refs)}")


if __name__ == "__main__":
    main()
