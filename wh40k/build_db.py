"""Load the datasheet CSV export into a local SQLite database (data/processed/wh40k.db).

Run:  python -m wh40k.build_db
"""
import sqlite3

import pandas as pd

from .config import DB_PATH, RAW_STATS
from .text import normalize_name, strip_html

# Columns that contain HTML and should be converted to plain text.
HTML_COLUMNS = {
    "legend", "description", "loadout", "transport", "leader_head", "leader_footer",
    "damaged_description", "inv_sv_descr", "base_size_descr", "button",
}

# Columns worth indexing for joins/lookups.
INDEX_COLUMNS = ["id", "datasheet_id", "faction_id", "ability_id", "stratagem_id",
                 "enhancement_id", "detachment_id", "detachment_ability_id",
                 "leader_id", "attached_id", "name_norm"]

def _int(expr: str) -> str:
    """SQL turning a stat like '12', '-1', '3+' or '6"' into an INTEGER, or NULL for '-', 'D6', 'Melee'..."""
    stripped = f"REPLACE(REPLACE({expr}, '+', ''), '\"', '')"
    return (f"CASE WHEN {stripped} GLOB '[0-9]*' AND {stripped} NOT GLOB '*[^0-9]*' THEN CAST({stripped} AS INTEGER) "
            f"WHEN {stripped} GLOB '-[0-9]*' AND {stripped} NOT GLOB '-*[^0-9]*' THEN CAST({stripped} AS INTEGER) "
            f"ELSE NULL END")


# Views expose numeric stats as INTEGER columns so the model can compare them directly (T >= 12),
# and keep the original text (e.g. Sv '3+', M '6"', A 'D6') alongside where the text matters.
VIEWS = {
    # One row per model profile with its unit's name and faction.
    "unit_stats": f"""
        SELECT d.id AS datasheet_id, d.name AS unit, f.name AS faction, d.role,
               m.name AS model, m.M, {_int('m.M')} AS M_inches, {_int('m.T')} AS T, m.Sv, {_int('m.Sv')} AS Sv_num,
               m.inv_sv, {_int('m.inv_sv')} AS inv_sv_num, {_int('m.W')} AS W, m.Ld, {_int('m.Ld')} AS Ld_num,
               {_int('m.OC')} AS OC, m.base_size, d.virtual, d.link
        FROM datasheets d
        JOIN datasheets_models m ON m.datasheet_id = d.id
        LEFT JOIN factions f ON f.id = d.faction_id
    """,
    # Weapon profiles with unit and faction names.
    "unit_weapons": f"""
        SELECT d.id AS datasheet_id, d.name AS unit, f.name AS faction,
               w.name AS weapon, w.type, w.range, {_int('w.range')} AS range_inches, w.A, {_int('w.A')} AS A_num,
               {_int('w.BS_WS')} AS BS_WS, {_int('w.S')} AS S, {_int('w.AP')} AS AP, w.D, {_int('w.D')} AS D_num,
               w.description AS weapon_abilities
        FROM datasheets d
        JOIN datasheets_wargear w ON w.datasheet_id = d.id
        LEFT JOIN factions f ON f.id = d.faction_id
    """,
    # Datasheet abilities, resolving shared Core/Faction abilities to their names and text.
    # abilities.id is NOT unique: the same id appears once per faction, so prefer the row
    # matching the datasheet's faction and fall back to any row.
    "unit_abilities": """
        SELECT x.datasheet_id, x.unit, x.line, x.type,
               COALESCE(NULLIF(x.own_name, ''), a.name) AS ability,
               COALESCE(NULLIF(x.own_description, ''), a.description) AS description,
               x.parameter
        FROM (
            SELECT d.id AS datasheet_id, d.name AS unit, da.line, da.type,
                   da.name AS own_name, da.description AS own_description, da.parameter,
                   COALESCE(
                       (SELECT MIN(a2.rowid) FROM abilities a2
                        WHERE a2.id = da.ability_id AND a2.faction_id = d.faction_id),
                       (SELECT MIN(a3.rowid) FROM abilities a3 WHERE a3.id = da.ability_id)
                   ) AS ability_rowid
            FROM datasheets d
            JOIN datasheets_abilities da ON da.datasheet_id = d.id
        ) x
        LEFT JOIN abilities a ON a.rowid = x.ability_rowid
    """,
    "unit_keywords": """
        SELECT d.id AS datasheet_id, d.name AS unit, k.keyword, k.model,
               k.is_faction_keyword
        FROM datasheets d JOIN datasheets_keywords k ON k.datasheet_id = d.id
    """,
    "unit_costs": """
        -- The export repeats cost lines, so de-duplicate.
        SELECT DISTINCT d.id AS datasheet_id, d.name AS unit, f.name AS faction,
               c.description AS models, CAST(c.cost AS INTEGER) AS points
        FROM datasheets d
        JOIN datasheets_models_cost c ON c.datasheet_id = d.id
        LEFT JOIN factions f ON f.id = d.faction_id
        WHERE c.cost <> ''
    """,
}


def _load_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, sep="|", index_col=False, encoding="utf-8-sig",
                     dtype=str, keep_default_na=False)
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
    for col in df.columns:
        if col in HTML_COLUMNS:
            df[col] = df[col].map(strip_html)
    return df


def build(db_path=DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    try:
        for csv in sorted(RAW_STATS.glob("*.csv")):
            table = csv.stem.lower()
            df = _load_csv(csv)
            if "name" in df.columns:
                df["name_norm"] = df["name"].map(normalize_name)
            df.to_sql(table, con, index=False)
            for col in INDEX_COLUMNS:
                if col in df.columns:
                    con.execute(f'CREATE INDEX "ix_{table}_{col}" ON "{table}" ("{col}")')
            print(f"  {table:36s} {len(df):6d} rows")
        for name, sql in VIEWS.items():
            con.execute(f"CREATE VIEW {name} AS {sql}")
        con.commit()
    finally:
        con.close()
    print(f"Wrote {db_path}")


if __name__ == "__main__":
    build()
