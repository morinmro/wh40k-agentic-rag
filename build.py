"""Build everything the assistant needs: the SQLite stats DB and the embedded rules index.

    python build.py            # both
    python build.py --db       # only the stats database
    python build.py --rules    # only the rules index (needs Ollama running)
"""
import argparse

from wh40k import build_db, build_rules

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", action="store_true", help="build only the stats database")
    p.add_argument("--rules", action="store_true", help="build only the rules index")
    a = p.parse_args()
    both = not (a.db or a.rules)
    if a.db or both:
        print("Building stats database...")
        build_db.build()
    if a.rules or both:
        print("Building rules index...")
        build_rules.build()
