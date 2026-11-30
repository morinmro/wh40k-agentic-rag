"""Print the columns and first rows of each datasheet CSV (run from the project root).

    python scripts/inspect_stats.py
"""
from pathlib import Path
import pandas as pd

for f in sorted(Path("data/raw/stats").glob("*.csv")):
    # The datasheet exports use "|" as the delimiter; for a hand-made CSV, change sep to ","
    df = pd.read_csv(f, sep="|", index_col=False, encoding="utf-8-sig")
    print(f"\n=== {f.name}: {len(df)} rows ===")
    print(list(df.columns))
    print(df.head(3).to_string())