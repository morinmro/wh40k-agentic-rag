"""Generate the invented demo dataset into demo/data/raw/ (rulebook PDFs + datasheet CSVs).

    python build.py --demo        # generates this data, then builds the demo database and rules index
    python demo/make_demo.py      # only (re)generate the raw files

The demo exists so the project can be built, run and benchmarked without the real rulebook or datasheet
export, which cannot be redistributed. All names, numbers and text are invented for this project. The CSVs use
the same columns and "|" delimiter as the real export, and the PDFs the same kind of layout (chapter pages,
headings followed by section numbers, a glossary after the numbered sections), so the real pipeline runs on
them unchanged.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rulebook import CORE_RULES, GLOSSARY, RULES_UPDATES  # noqa: E402

OUT = HERE / "data" / "raw"

# ------------------------------------------------------------------ units
# Each unit: datasheet fields plus models, weapons (name, abilities, range, A, BS/WS, S, AP, D), abilities,
# keywords, composition rows, costs, options and leaders. Weapon type is derived from range ("Melee" or inches).

IW, RS = "IW", "RS"
FACTIONS = [(IW, "Iron Wardens"), (RS, "Rust Swarm")]

UNITS = [
    dict(id="900000001", name="Warden Line Squad", faction=IW, role="Battleline",
         legend="Disciplined regulars who hold ground through drill and volume of fire.",
         loadout="Every Line Sergeant is equipped with: service pistol; combat blade.\n\n"
                 "Every Line Trooper is equipped with: pulse carbine; close combat weapon.",
         models=[("Warden Line Squad", '6"', "3", "5+", "-", "1", "7+", "2")],
         weapons=[("Pulse carbine", "rapid fire 1", "24", "1", "4", "3", "0", "1"),
                  ("Service pistol", "pistol", "12", "1", "4", "3", "0", "1"),
                  ("Fusion gun", "melta 2", "12", "1", "4", "9", "-4", "D6"),
                  ("Scatter launcher", "blast", "24", "D3", "4", "4", "0", "1"),
                  [("Plasma caster – standard", "rapid fire 1", "24", "1", "4", "7", "-2", "1"),
                   ("Plasma caster – overcharge", "hazardous, rapid fire 1", "24", "1", "4", "8", "-3", "2")],
                  ("Combat blade", "", "Melee", "3", "4", "3", "0", "1"),
                  ("Close combat weapon", "", "Melee", "1", "4", "3", "0", "1")],
         abilities=[("faction", "Steady Ranks"),
                    ("Hold the Line", "In your Shooting phase, if either of the following is true, this unit’s "
                     "ranged attacks have +1 to hit rolls:\n- The target of that attack is within range of an "
                     "objective marker.\n- This unit is within range of an objective marker.")],
         keywords=["Infantry", "Battleline", "Grenades", "Warden Line Squad"],
         composition=["1 Line Sergeant and 9 Line Troopers", "OR", "2 Line Sergeants and 18 Line Troopers"],
         costs=[("10 models", "65"), ("20 models", "125")],
         options=["For every 10 models in this unit, up to 2 Line Troopers can each have their pulse carbine "
                  "replaced with one of the following*:\n- 1 fusion gun\n- 1 scatter launcher\n- 1 plasma caster",
                  "Any number of Line Sergeants can each have their service pistol replaced with 1 plasma caster.",
                  "* You cannot select the same weapon more than once per unit unless it contains 20 models, in "
                  "which case you cannot select the same weapon more than twice per unit."]),
    dict(id="900000002", name="Warden Captain", faction=IW, role="Character",
         legend="A veteran officer who directs the fire of the squad around them.",
         loadout="This model is equipped with: master-crafted pistol; power sabre.",
         models=[("Warden Captain", '6"', "3", "4+", "5+", "4", "6+", "1")],
         weapons=[("Master-crafted pistol", "pistol", "12", "2", "3", "4", "-1", "2"),
                  ("Power sabre", "", "Melee", "4", "3", "4", "-2", "1")],
         abilities=[("core", "Leader"), ("faction", "Steady Ranks"),
                    ("Fire Discipline", "While this model is leading a unit, ranged weapons equipped by models in "
                     "that unit have the [SUSTAINED HITS 1] ability."),
                    ("Unyielding", "While this model is leading a unit, models in that unit have the Feel No Pain "
                     "6+ ability.")],
         keywords=["Infantry", "Character", "Officer", "Warden Captain"],
         composition=["1 Warden Captain"], costs=[("1 model", "55")],
         leads=["Warden Line Squad", "Warden Heavy Team"]),
    dict(id="900000003", name="Warden Heavy Team", faction=IW, role="Infantry",
         legend="Three-crew gun teams hauling anti-armour weapons into firing positions.",
         loadout="Every model is equipped with: lance cannon; close combat weapon.",
         models=[("Warden Heavy Team", '5"', "4", "5+", "-", "2", "7+", "1")],
         weapons=[("Lance cannon", "heavy", "48", "1", "4", "12", "-3", "D6+1"),
                  ("Heavy stubber", "rapid fire 3", "36", "3", "4", "4", "0", "1"),
                  ("Close combat weapon", "", "Melee", "1", "4", "3", "0", "1")],
         abilities=[("faction", "Steady Ranks"),
                    ("Tank Hunters", "In your Shooting phase, this unit’s ranged attacks that target a VEHICLE "
                     "unit have +1 to wound rolls.")],
         keywords=["Infantry", "Warden Heavy Team"],
         composition=["3 Heavy Gunners"], costs=[("3 models", "70")],
         options=["Any number of models can each have their lance cannon replaced with 1 heavy stubber."]),
    dict(id="900000004", name="Bastion Tank", faction=IW, role="Vehicle",
         legend="A slab-sided battle tank built to anchor a defensive line.",
         loadout="This model is equipped with: bastion cannon; lance cannon; armoured tracks.",
         damaged_w="1-5", damaged_description="While this model has 1-5 wounds remaining, each time this model "
                                              "makes an attack, subtract 1 from the Hit roll.",
         models=[("Bastion Tank", '10"', "11", "2+", "-", "13", "7+", "3")],
         weapons=[("Bastion cannon", "blast", "48", "D6+3", "4", "10", "-1", "3"),
                  ("Lance cannon", "", "48", "1", "4", "12", "-3", "D6+1"),
                  ("Armoured tracks", "", "Melee", "3", "4", "6", "0", "1")],
         abilities=[("core", "Deadly Demise", "D3"),
                    ("Siege Engine", "Each time this model makes an attack that targets an enemy unit, re-roll a "
                     "Hit roll of 1 and, if the target is within range of an objective marker you do not control, "
                     "you can re-roll the Hit roll instead.")],
         keywords=["Vehicle", "Smoke", "Bastion Tank"],
         composition=["1 Bastion Tank"], costs=[("1 model", "180")]),
    dict(id="900000011", name="Swarmling Brood", faction=RS, role="Battleline",
         legend="Skittering, rust-red creatures that overwhelm the enemy by sheer numbers.",
         loadout="Every model is equipped with: spine spitter; claws and teeth.",
         models=[("Swarmling Brood", '8"', "3", "6+", "-", "1", "8+", "2")],
         weapons=[("Spine spitter", "assault", "18", "1", "4", "3", "0", "1"),
                  ("Claws and teeth", "", "Melee", "2", "4", "3", "0", "1")],
         abilities=[("faction", "Hunger of the Swarm"),
                    ("Frenzied Mass", "If this unit made a charge move this turn, this unit’s melee attacks "
                     "have +1 to wound rolls.")],
         keywords=["Infantry", "Battleline", "Swarmling Brood"],
         composition=["10 Swarmlings", "OR", "20 Swarmlings"],
         costs=[("10 models", "60"), ("20 models", "115")]),
    dict(id="900000012", name="Brood Matriarch", faction=RS, role="Monster",
         legend="An armoured broodmother whose presence drives the swarm into a killing frenzy.",
         loadout="This model is equipped with: acid spray; bone lances.",
         models=[("Brood Matriarch", '8"', "9", "3+", "5+", "10", "7+", "3")],
         weapons=[("Acid spray", "ignores cover, torrent", "12", "D6", "-", "5", "-1", "1"),
                  ("Bone lances", "lethal hits", "Melee", "5", "3", "8", "-2", "3")],
         abilities=[("core", "Leader"), ("faction", "Hunger of the Swarm"),
                    ("Brood Frenzy", "While this model is leading a unit, melee weapons equipped by models in "
                     "that unit have the [LETHAL HITS] ability.")],
         keywords=["Monster", "Character", "Brood Matriarch"],
         composition=["1 Brood Matriarch"], costs=[("1 model", "150")],
         leads=["Swarmling Brood"]),
    dict(id="900000013", name="Rending Stalkers", faction=RS, role="Infantry",
         legend="Ambush hunters that burrow close before erupting among the enemy.",
         loadout="Every model is equipped with: rending talons.",
         models=[("Rending Stalkers", '8"', "5", "4+", "5+", "3", "8+", "1")],
         weapons=[("Rending talons", "devastating wounds, twin-linked", "Melee", "4", "3", "5", "-2", "2")],
         abilities=[("core", "Deep Strike"), ("faction", "Hunger of the Swarm"),
                    ("Hardened Carapace", "Models in this unit have the Feel No Pain 5+ ability.")],
         keywords=["Infantry", "Rending Stalkers"],
         composition=["3-6 Rending Stalkers"], costs=[("3 models", "80"), ("6 models", "160")]),
    dict(id="900000014", name="Spitter Beast", faction=RS, role="Monster",
         legend="A towering bio-artillery organism that lobs corrosive sacs over the battlefield.",
         loadout="This model is equipped with: bio-cannon; acid mortar; crushing limbs.",
         models=[("Spitter Beast", '7"', "10", "3+", "-", "12", "7+", "4")],
         weapons=[("Bio-cannon", "devastating wounds", "36", "2", "4", "12", "-3", "D6+2"),
                  ("Acid mortar", "blast, heavy", "48", "D6+1", "4", "8", "-2", "2"),
                  ("Crushing limbs", "", "Melee", "4", "4", "8", "-1", "2")],
         abilities=[("core", "Deadly Demise", "D3"), ("faction", "Hunger of the Swarm"),
                    ("Chitin Plates", "Each time an attack is allocated to this model, subtract 1 from the Damage "
                     "characteristic of that attack.")],
         keywords=["Monster", "Spitter Beast"],
         composition=["1 Spitter Beast"], costs=[("1 model", "140")]),
]

CORE_ABILITIES = {
    "Leader": ("900001001", "This model can be attached to one of the units listed on its datasheet before the "
                            "battle, forming an Attached unit (19.01)."),
    "Deep Strike": ("900001002", "This unit can be set up in reserves and arrive more than 9\" from all enemy "
                                 "models at the end of your Movement phase (24.09)."),
    "Deadly Demise": ("900001003", "When this model is destroyed, roll one D6: on a 6, each unit within 6\" "
                                   "suffers mortal wounds equal to this ability's value (24.08)."),
    "Feel No Pain": ("900001004", "Each time a model with this ability would lose a wound, roll one D6: if the "
                                  "result equals or beats the value shown, that wound is not lost (24.12)."),
}
FACTION_ABILITIES = {
    "Steady Ranks": ("900001011", IW, "If your Army Faction is IRON WARDENS, each time a unit with this ability "
                                      "takes a Battle-shock test, add 1 to the result."),
    "Hunger of the Swarm": ("900001012", RS, "If your Army Faction is RUST SWARM, each time a unit with this "
                                             "ability declares a charge, you can re-roll the Charge roll."),
}

DETACHMENTS = [
    dict(id="900002001", faction=IW, name="Bulwark Battlegroup",
         legend="A defensive formation that turns every position it takes into a fortress.",
         rule=("Entrenched Fire", "Each time a model from your army makes a ranged attack, if its unit Remained "
                                  "Stationary this turn, re-roll a Hit roll of 1."),
         enhancements=[("Veteran's Insight", "15", "WARDEN CAPTAIN model only. Once per phase, when the bearer's "
                        "unit is selected to shoot, you can re-roll one Hit roll for that unit."),
                       ("Ancestral Blade", "20", "WARDEN CAPTAIN model only. Add 1 to the Attacks and Damage "
                        "characteristics of the bearer's power sabre.")],
         stratagems=[("CONCENTRATED VOLLEY", "Battle Tactic", "Your turn", "Shooting phase",
                      "WHEN: Your Shooting phase, when an IRON WARDENS unit is selected to shoot.\n\nTARGET: That "
                      "unit.\n\nEFFECT: Until the end of the phase, ranged weapons equipped by models in your unit "
                      "have the [LETHAL HITS] ability."),
                     ("DIG IN", "Strategic Ploy", "Opponent’s turn", "Shooting phase",
                      "WHEN: Your opponent's Shooting phase, when an IRON WARDENS INFANTRY unit is selected as the "
                      "target of an attack.\n\nTARGET: That unit.\n\nEFFECT: Until the end of the phase, your unit "
                      "has the Benefit of Cover."),
                     ("HOLD FAST", "Epic Deed", "Either player’s turn", "Any phase",
                      "WHEN: Any phase, when an IRON WARDENS unit fails a Battle-shock test.\n\nTARGET: That unit."
                      "\n\nEFFECT: Your unit is not Battle-shocked.")]),
    dict(id="900002002", faction=RS, name="Devouring Tide",
         legend="Wave after wave of the swarm, each more ravenous than the last.",
         rule=("Endless Hunger", "Each time a RUST SWARM unit from your army makes a charge move, until the end of "
                                 "the turn, melee weapons equipped by models in that unit have the [SUSTAINED HITS "
                                 "1] ability."),
         enhancements=[("Adaptive Carapace", "20", "BROOD MATRIARCH model only. The bearer has the Feel No Pain "
                        "5+ ability."),
                       ("Hunter's Instinct", "15", "BROOD MATRIARCH model only. The bearer's unit can declare a "
                        "charge in a turn in which it Advanced.")],
         stratagems=[("FRENZIED ASSAULT", "Battle Tactic", "Either player’s turn", "Fight phase",
                      "WHEN: Fight phase, when a RUST SWARM unit is selected to fight.\n\nTARGET: That unit.\n\n"
                      "EFFECT: Until the end of the phase, add 1 to the Wound roll for melee attacks made by models "
                      "in your unit."),
                     ("BURROW", "Strategic Ploy", "Opponent’s turn", "End of turn",
                      "WHEN: End of your opponent's turn.\n\nTARGET: One RUST SWARM INFANTRY unit that is not "
                      "engaged.\n\nEFFECT: Remove your unit from the battlefield and place it into reserves; it can "
                      "arrive as if it had Deep Strike."),
                     ("RAVENOUS CHARGE", "Battle Tactic", "Your turn", "Charge phase",
                      "WHEN: Your Charge phase, when a RUST SWARM unit declares a charge.\n\nTARGET: That unit.\n\n"
                      "EFFECT: Add 2 to the Charge roll.")]),
]


# ------------------------------------------------------------------ CSV writing

COLUMNS = {
    "Factions": "id|name|link",
    "Source": "id|name|type|edition|version|errata_date|errata_link",
    "Last_update": "last_update",
    "Datasheets": "id|name|faction_id|source_id|legend|role|loadout|transport|virtual|is_support|leader_head|"
                  "leader_footer|damaged_w|damaged_description|link",
    "Datasheets_models": "datasheet_id|line|name|M|T|Sv|inv_sv|inv_sv_descr|W|Ld|OC|base_size|base_size_descr",
    "Datasheets_wargear": "datasheet_id|line|line_in_wargear|dice|name|description|range|type|A|BS_WS|S|AP|D",
    "Datasheets_abilities": "datasheet_id|line|ability_id|model|name|description|type|parameter",
    "Datasheets_keywords": "datasheet_id|keyword|model|is_faction_keyword",
    "Datasheets_leader": "leader_id|attached_id",
    "Datasheets_models_cost": "datasheet_id|line|description|cost",
    "Datasheets_options": "datasheet_id|line|button|description",
    "Datasheets_unit_composition": "datasheet_id|line|description",
    "Datasheets_detachment_abilities": "datasheet_id|detachment_ability_id",
    "Datasheets_enhancements": "datasheet_id|enhancement_id",
    "Datasheets_stratagems": "datasheet_id|stratagem_id",
    "Abilities": "id|name|legend|faction_id|description",
    "Detachments": "id|faction_id|name|legend|type|dp|force_disposition",
    "Detachment_abilities": "id|faction_id|name|legend|description|detachment|detachment_id",
    "Detachments_chapter_dp": "detachment_id|keyword|dp",
    "Enhancements": "faction_id|name|id|cost|detachment|detachment_id|upgrade|legend|description|support_leader",
    "Enhancements_wargear": "enhancement_id|line|line_in_wargear|dice|name|description|range|type|A|BS_WS|S|AP|D",
    "Stratagems": "faction_id|name|id|type|cp_cost|legend|turn|phase|detachment|detachment_id|description",
}


def tables() -> dict[str, list[dict]]:
    t: dict[str, list[dict]] = {name: [] for name in COLUMNS}
    fnames = dict(FACTIONS)
    t["Factions"] = [{"id": i, "name": n, "link": ""} for i, n in FACTIONS]
    t["Source"] = [{"id": "900009001", "name": "Demo dataset", "type": "Demo", "edition": "", "version": "1.0"}]
    t["Last_update"] = [{"last_update": "2026-01-01 00:00:00"}]
    for name, (aid, text) in CORE_ABILITIES.items():
        t["Abilities"].append({"id": aid, "name": name, "legend": "", "faction_id": "", "description": text})
    for name, (aid, fid, text) in FACTION_ABILITIES.items():
        t["Abilities"].append({"id": aid, "name": name, "legend": "", "faction_id": fid, "description": text})

    by_name = {u["name"]: u["id"] for u in UNITS}
    for u in UNITS:
        did = u["id"]
        t["Datasheets"].append({"id": did, "name": u["name"], "faction_id": u["faction"], "source_id": "900009001",
                                "legend": u["legend"], "role": u["role"], "loadout": u["loadout"],
                                "virtual": "false", "is_support": "false", "damaged_w": u.get("damaged_w", ""),
                                "damaged_description": u.get("damaged_description", "")})
        for line, (n, m, tough, sv, inv, w, ld, oc) in enumerate(u["models"], 1):
            t["Datasheets_models"].append({"datasheet_id": did, "line": line, "name": n, "M": m, "T": tough,
                                           "Sv": sv, "inv_sv": inv, "W": w, "Ld": ld, "OC": oc})
        for line, entry in enumerate(u["weapons"], 1):
            profiles = entry if isinstance(entry, list) else [entry]
            for sub, (n, abil, rng, a, skill, s, ap, d) in enumerate(profiles, 1):
                t["Datasheets_wargear"].append({
                    "datasheet_id": did, "line": line, "line_in_wargear": sub, "name": n, "description": abil,
                    "range": rng, "type": "Melee" if rng == "Melee" else "Ranged", "A": a, "BS_WS": skill,
                    "S": s, "AP": ap, "D": d})
        for line, ab in enumerate(u["abilities"], 1):
            row = {"datasheet_id": did, "line": line}
            if ab[0] == "core":
                row.update(ability_id=CORE_ABILITIES[ab[1]][0], type="Core", parameter=ab[2] if len(ab) > 2 else "")
            elif ab[0] == "faction":
                row.update(ability_id=FACTION_ABILITIES[ab[1]][0], type="Faction")
            else:
                row.update(name=ab[0], description=ab[1], type="Datasheet")
                if "Feel No Pain" in ab[1] and "leading" not in ab[1]:
                    # The ability grants FNP to the unit itself, so also list the core ability with its value.
                    t["Datasheets_abilities"].append({"datasheet_id": did, "line": 90 + line,
                                                      "ability_id": CORE_ABILITIES["Feel No Pain"][0],
                                                      "type": "Core", "parameter": ab[1].split("Feel No Pain ")[1][:2]})
            t["Datasheets_abilities"].append(row)
        t["Datasheets_keywords"].append({"datasheet_id": did, "keyword": fnames[u["faction"]],
                                         "is_faction_keyword": "true"})
        for kw in u["keywords"]:
            t["Datasheets_keywords"].append({"datasheet_id": did, "keyword": kw, "is_faction_keyword": "false"})
        for line, desc in enumerate(u["composition"], 1):
            t["Datasheets_unit_composition"].append({"datasheet_id": did, "line": line, "description": desc})
        t["Datasheets_models_cost"].append({"datasheet_id": did, "line": 1, "description": "YOUR UNIT COSTS"})
        for line, (desc, cost) in enumerate(u["costs"], 2):
            t["Datasheets_models_cost"].append({"datasheet_id": did, "line": line, "description": desc,
                                                "cost": cost})
        for line, desc in enumerate(u.get("options", []), 1):
            t["Datasheets_options"].append({"datasheet_id": did, "line": line,
                                            "button": "*" if desc.startswith("*") else "-", "description": desc})
        for led in u.get("leads", []):
            t["Datasheets_leader"].append({"leader_id": did, "attached_id": by_name[led]})

    for det in DETACHMENTS:
        common = {"faction_id": det["faction"], "detachment": det["name"], "detachment_id": det["id"]}
        t["Detachments"].append({"id": det["id"], "faction_id": det["faction"], "name": det["name"],
                                 "legend": det["legend"], "dp": "3"})
        rname, rtext = det["rule"]
        t["Detachment_abilities"].append({"id": det["id"] + "1", "name": rname, "legend": "", "description": rtext,
                                          **common})
        for i, (name, cost, text) in enumerate(det["enhancements"], 1):
            t["Enhancements"].append({"name": name, "id": f"{det['id']}{i:03d}", "cost": cost, "upgrade": "false",
                                      "legend": "", "description": text, **common})
        for i, (name, kind, turn, phase, text) in enumerate(det["stratagems"], 1):
            t["Stratagems"].append({"name": name, "id": f"{det['id']}{100 + i}", "type": f"{det['name']} – {kind} "
                                    "Stratagem", "cp_cost": "1", "legend": "", "turn": turn, "phase": phase,
                                    "description": text, **common})
    return t


def write_csvs(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in tables().items():
        cols = COLUMNS[name].split("|")
        with open(out / f"{name}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter="|", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
            w.writerow(cols + [""])            # the export ends every line with a delimiter
            for r in rows:
                w.writerow([str(r.get(c, "")) for c in cols] + [""])


# ------------------------------------------------------------------ PDF rendering

PAGE_W, PAGE_H, MARGIN = 595, 842, 56


class PdfWriter:
    """Minimal flowing-text layout with the standard PDF fonts (helv / hebo / tiro / cour)."""

    def __init__(self):
        self.doc = pymupdf.open()
        self.page = None
        self.y = 0.0
        self.fonts = {}

    def _font(self, name):
        if name not in self.fonts:
            self.fonts[name] = pymupdf.Font(name)
        return self.fonts[name]

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN
        self.page.insert_text((PAGE_W / 2 - 4, PAGE_H - 28), str(len(self.doc)), fontname="cour", fontsize=8)

    def line(self, text, font="tiro", size=10.0, indent=0.0, lead=1.35):
        if self.page is None or self.y + size * lead > PAGE_H - MARGIN:
            self.new_page()
        self.y += size * lead
        self.page.insert_text((MARGIN + indent, self.y), text, fontname=font, fontsize=size)

    def para(self, text, font="tiro", size=10.0, gap=6.0):
        width = PAGE_W - 2 * MARGIN
        f = self._font(font)
        for raw in text.split("\n"):
            bullet = raw.startswith("- ")
            indent, words, cur = 0.0, raw.split(" "), ""
            for word in words:
                trial = f"{cur} {word}" if cur else word
                if f.text_length(trial, fontsize=size) > width - indent and cur:
                    self.line(cur, font, size, indent)
                    cur, indent = word, (10.0 if bullet else 0.0)
                else:
                    cur = trial
            if cur:
                self.line(cur, font, size, indent)
        self.y += gap

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(path)


def write_core_rules(path: Path) -> None:
    pdf = PdfWriter()
    pdf.new_page()
    pdf.line("DEMO SKIRMISH RULES", "hebo", 28)
    pdf.para("An invented ruleset used to demonstrate the rules assistant. It is not the rules of any published "
             "game.", gap=10)
    for chapter, sections in CORE_RULES:
        pdf.new_page()
        pdf.line(chapter, "hebo", 48, lead=1.1)
        pdf.y += 10
        for number, heading, body in sections:
            if pdf.y > PAGE_H - MARGIN - 90:      # keep a heading with the start of its text
                pdf.new_page()
            pdf.line(heading, "hebo", 20, lead=1.2)
            pdf.line(number, "helv", 9)
            pdf.para(body)
    pdf.new_page()
    pdf.line("GLOSSARY", "hebo", 48, lead=1.1)
    pdf.y += 10
    for heading, body in GLOSSARY:
        pdf.line(heading, "hebo", 14, lead=1.4)
        pdf.para(body)
    pdf.save(path)


def write_rules_updates(path: Path) -> None:
    pdf = PdfWriter()
    pdf.new_page()
    pdf.line("DEMO RULES UPDATES V1.0", "hebo", 16)
    pdf.para("Changes to the demo skirmish rules.")
    for heading, body in RULES_UPDATES:
        pdf.y += 6
        pdf.line(heading, "hebo", 11)
        pdf.para(body)
    pdf.save(path)


def main(out: Path = OUT) -> None:
    write_csvs(out / "stats")
    write_core_rules(out / "rules" / "demo_core_rules.pdf")
    write_rules_updates(out / "rules" / "demo_rules_updates.pdf")
    print(f"Wrote demo data to {out}")


if __name__ == "__main__":
    main()
