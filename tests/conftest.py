"""pytest setup: tests that read the real rules index or datasheet database are skipped when that data is
missing (it cannot be redistributed - see README "Setup"). tests/test_demo.py covers the same pipeline on the
invented demo dataset and needs no real data.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wh40k.config import DB_PATH, RULES_CHUNKS  # noqa: E402

HAVE_REAL_DATA = DB_PATH.exists() and RULES_CHUNKS.exists()

# Whole files that look up real units or rules (some at import time), and the data tests inside test_combat.py,
# whose other tests check the dice engine on hand-built units.
REAL_DATA_FILES = ["test_abilities.py", "test_detachments.py", "test_rules_index.py", "test_scenario.py",
                   "test_ui.py"]
REAL_DATA_TESTS = {"test_load_target_intercessors", "test_attached_unit_uses_bodyguard_toughness",
                   "test_leman_russ_default_loadout", "test_leman_russ_vs_intercessors", "test_report_runs",
                   "test_profile_choice_and_squad_weapons", "test_out_of_range_weapons_dropped",
                   "test_wrong_faction_guess_still_finds_unit", "test_each_model_fights_with_one_melee_weapon",
                   "test_pistols_fired_by_models_without_another_gun", "test_extra_invuln_or_fnp_only_when_better"}
SKIP_REASON = "needs the real data in data/processed (python build.py); see README Setup"

collect_ignore = [] if HAVE_REAL_DATA else REAL_DATA_FILES


def pytest_report_header(config):
    if not HAVE_REAL_DATA:
        return f"Real data not found: skipping {', '.join(REAL_DATA_FILES)} and {len(REAL_DATA_TESTS)} " \
               "calculator tests on real units. tests/test_demo.py still runs."


def pytest_collection_modifyitems(config, items):
    if HAVE_REAL_DATA:
        return
    skip = pytest.mark.skip(reason=SKIP_REASON)
    for item in items:
        if item.name in REAL_DATA_TESTS:
            item.add_marker(skip)
