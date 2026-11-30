"""Text of the invented demo rulebook and rules update (rendered to PDF by make_demo.py).

Everything here was written for this project. The mechanics follow the same dice conventions the attack
calculator implements (hit roll, wound roll by Strength vs Toughness, save, damage), so the assistant's
answers and the calculator agree, but the wording, unit names and examples are original. Section numbers
follow the numbering scheme the retriever and glossary understand; chapters a small demo does not need are
simply left out.
"""

# (chapter title, [(section number, heading, body)]). Body lines starting with "- " are bullet points.
CORE_RULES = [
    ("CORE CONCEPTS", [
        ("01.01", "UNITS AND MODELS",
         "Every army is made of units, and every unit is made of one or more models. A unit's datasheet lists "
         "its models' characteristics, weapons, abilities and keywords. Keywords are written in capitals, "
         "e.g. INFANTRY or VEHICLE, and other rules refer to them."),
        ("01.02", "MEASURING DISTANCES",
         "Distances are measured in inches between the closest points of the two models' bases. A unit is "
         "within a distance of something if any of its models is."),
        ("01.03", "DICE",
         "Rules use six-sided dice (D6). D3 means roll a D6 and halve the result, rounding up. A characteristic "
         "such as D6+2 is rolled each time it is used. An unmodified roll is the number shown on the dice before "
         "any modifiers are applied."),
        ("01.04", "RE-ROLLS",
         "A rule that lets you re-roll a dice roll lets you roll it again and use the new result. A dice roll "
         "can never be re-rolled more than once, and re-rolls happen before modifiers are applied."),
        ("01.05", "MODIFIERS",
         "Modifiers add to or subtract from a roll or characteristic. Apply every modifier that applies; an "
         "unmodified 1 or 6 keeps its special meaning whatever the modifiers are."),
        ("01.06", "LEADERSHIP TESTS",
         "To take a Leadership test, roll 2D6. If the total is equal to or greater than the unit's Leadership "
         "(Ld) characteristic, the test is passed."),
        ("01.07", "BATTLE-SHOCK",
         "In the Command phase, each of your units that is below its Half-strength must take a Battle-shock "
         "test, which is a Leadership test. If it fails, the unit is Battle-shocked until your next Command "
         "phase:\n"
         "- its Objective Control (OC) characteristic is 0;\n"
         "- you cannot target it with Stratagems;\n"
         "- if it Falls Back, roll one D6 for each of its models: on a 1 that model is destroyed."),
    ]),
    ("MAKING ATTACKS", [
        ("05.01", "HIT ROLLS",
         "For each attack, roll one D6. An unmodified 1 always fails and an unmodified 6 always succeeds and is "
         "a Critical Hit. Otherwise the attack hits if the result is equal to or greater than the weapon's "
         "Ballistic Skill (BS, ranged weapons) or Weapon Skill (WS, melee weapons)."),
        ("05.02", "WOUND ROLLS",
         "For each attack that hit, roll one D6 and compare the attack's Strength (S) with the target's "
         "Toughness (T). An unmodified 1 always fails and an unmodified 6 always succeeds and is a Critical "
         "Wound. The roll needed is:\n"
         "- S is twice T or more: 2+\n"
         "- S is greater than T: 3+\n"
         "- S is equal to T: 4+\n"
         "- S is less than T: 5+\n"
         "- S is half T or less: 6+"),
        ("05.03", "SAVE ROLLS",
         "The defending player allocates each wounding attack to a model in the target unit. If a model in the "
         "unit has already lost wounds, the attack must be allocated to it. The defender then rolls one D6, "
         "modified by the attack's Armour Penetration (AP). If the result is equal to or greater than the "
         "model's Save (Sv), the attack is stopped. A model with an invulnerable save can use it instead; AP "
         "never modifies an invulnerable save. An unmodified 1 always fails."),
        ("05.04", "INFLICT DAMAGE",
         "Each unsaved attack inflicts damage equal to the weapon's Damage (D) characteristic on the model it "
         "was allocated to. A model whose wounds are reduced to 0 is destroyed. Damage left over from a single "
         "attack after the model is destroyed is lost; it does not carry over to another model."),
    ]),
    ("DAMAGE", [
        ("06.01", "VISIBILITY",
         "A model can see a target if a straight line can be drawn from it to any part of a target model "
         "without passing through a solid obstacle. A unit is visible if at least one of its models is."),
        ("06.02", "MORTAL WOUNDS",
         "Each mortal wound inflicts 1 damage. No save of any kind can be taken against a mortal wound. "
         "Mortal wounds are allocated one at a time, and unlike normal damage, any damage left over after a "
         "model is destroyed carries over to the next model in the unit."),
        ("06.03", "HAZARD ROLLS",
         "When a rule tells you to make a Hazard roll for a model, roll one D6: on a 1 the model's unit suffers "
         "3 mortal wounds (or 1 mortal wound if it is a single INFANTRY model)."),
    ]),
    ("COMMAND PHASE", [
        ("08.01", "START OF COMMAND PHASE",
         "Some abilities are used at the start of the Command phase. Resolve them before gaining Command "
         "Points."),
        ("08.02", "COMMAND POINTS",
         "At the start of each Command phase, both players gain 1 Command Point (CP). Command Points are spent "
         "to use Stratagems. A player cannot gain more than 1 additional CP per battle round from other rules."),
        ("08.03", "BATTLE-SHOCK STEP",
         "The player whose turn it is takes a Battle-shock test (01.07) for each of their units that is below "
         "its Half-strength."),
    ]),
    ("MOVEMENT PHASE", [
        ("09.01", "NORMAL MOVE",
         "A unit that is not engaged can make a Normal move of up to its Move (M) characteristic in inches. It "
         "cannot be moved within Engagement Range of enemy models."),
        ("09.02", "ADVANCE",
         "Instead of a Normal move, a unit can Advance: roll one D6 and add the result to its Move "
         "characteristic for this move. A unit that Advanced cannot shoot with weapons that do not have the "
         "[ASSAULT] ability, and cannot declare a charge this turn."),
        ("09.03", "FALL BACK",
         "An engaged unit can Fall Back up to its Move characteristic, ending outside Engagement Range of all "
         "enemy units. A unit that Fell Back cannot shoot or declare a charge in the same turn."),
        ("09.04", "REMAIN STATIONARY",
         "A unit that does not move in its Movement phase has Remained Stationary. Some weapon abilities, "
         "such as [HEAVY], reward this."),
        ("09.05", "ENGAGEMENT RANGE",
         "A model is within Engagement Range of an enemy model if it is within 1\" horizontally and 5\" "
         "vertically of it. Units within Engagement Range of each other are engaged."),
        ("09.06", "UNIT COHERENCY",
         "Each model in a unit must end any move within 2\" horizontally of at least one other model of its "
         "unit (two other models if the unit has seven or more models)."),
    ]),
    ("SHOOTING PHASE", [
        ("10.01", "SELECTING TARGETS",
         "When a unit shoots, select targets for its ranged weapons. Each target must be visible to the firing "
         "model and within the weapon's range. An engaged unit cannot shoot, except with [PISTOL] weapons."),
        ("10.02", "SHOOTING SEQUENCE",
         "Resolve each weapon's attacks using the attack sequence: hit roll (05.01), wound roll (05.02), save "
         "roll (05.03) and inflict damage (05.04)."),
    ]),
    ("CHARGE PHASE", [
        ("11.01", "DECLARING A CHARGE",
         "A unit that is not engaged and did not Advance or Fall Back this turn can declare a charge against "
         "one or more enemy units within 12\"."),
        ("11.02", "CHARGE ROLL",
         "Roll 2D6: this is the maximum distance each model can move. The charge succeeds if the unit can end "
         "its move within Engagement Range of every unit it declared a charge against."),
        ("11.03", "CHARGE BONUS",
         "A unit that made a successful charge move this turn has the Fights First ability until the end of "
         "the turn."),
    ]),
    ("FIGHT PHASE", [
        ("12.01", "FIGHT ORDER",
         "Units with Fights First fight before all other units. Then players alternate selecting eligible "
         "units to fight, starting with the player whose turn it is not."),
        ("12.02", "PILE IN AND CONSOLIDATE",
         "Before fighting, each model can move up to 3\" closer to the nearest enemy model. After fighting, "
         "each model can move up to 3\" again, towards the nearest enemy model or objective marker."),
    ]),
    ("TERRAIN", [
        ("13.01", "TERRAIN FEATURES",
         "Ruins, woods and barricades are terrain features. Models can move over terrain up to 2\" tall "
         "freely; taller terrain must be climbed, counting the vertical distance."),
        ("13.08", "BENEFIT OF COVER",
         "Each time a ranged attack targets a unit that is wholly within or behind a terrain feature, that "
         "unit has the Benefit of Cover: worsen the Ballistic Skill of that attack by 1. Cover does not "
         "change the target's save."),
    ]),
    ("OBJECTIVES", [
        ("14.01", "OBJECTIVE MARKERS",
         "A model is within range of an objective marker if it is within 3\" horizontally of it."),
        ("14.02", "OBJECTIVE CONTROL",
         "At the end of each phase, add up the Objective Control (OC) characteristics of each player's models "
         "within range of an objective marker. The player with the higher total controls it. Battle-shocked "
         "units count as OC 0."),
    ]),
    ("STRATAGEMS", [
        ("15.01", "USING STRATAGEMS",
         "To use a Stratagem, spend its CP cost when its WHEN condition is met. Each Stratagem can be used only "
         "once per phase."),
        ("15.02", "COMMAND RE-ROLL",
         "1CP, any phase: after you make a hit roll, wound roll, damage roll, save roll, charge roll or "
         "Battle-shock test for a unit, re-roll it."),
        ("15.03", "SMOKE SCREEN",
         "1CP, your opponent's Shooting phase: when a SMOKE unit is selected as a target, it gains the Benefit "
         "of Cover and the Stealth ability until the end of the phase."),
    ]),
    ("ATTACHED UNITS", [
        ("19.01", "FORMING ATTACHED UNITS",
         "Before the battle, each CHARACTER with the Leader ability can be attached to one unit its datasheet "
         "lists. The Leader and that Bodyguard unit form one Attached unit for all rules purposes, and its "
         "Starting Strength includes every model in it."),
        ("19.02", "ATTACKING ATTACHED UNITS",
         "Attacks against an Attached unit use the Toughness of the Bodyguard models. Attacks cannot be "
         "allocated to a CHARACTER model while any Bodyguard models remain, unless the attack has "
         "[PRECISION]. Once only CHARACTER models remain, use their Toughness."),
    ]),
    ("ABILITIES", [
        ("24.04", "[ASSAULT]",
         "Weapons with [ASSAULT] can be fired even if the bearer's unit Advanced this turn."),
        ("24.05", "[BLAST]",
         "Add 1 to the Attacks characteristic of a [BLAST] weapon for every five models in the target unit "
         "(rounding down). [BLAST] weapons cannot target a unit that is engaged with friendly units."),
        ("24.08", "DEADLY DEMISE",
         "Deadly Demise X: when this model is destroyed, roll one D6. On a 6, each unit within 6\" suffers X "
         "mortal wounds."),
        ("24.09", "DEEP STRIKE",
         "Units with Deep Strike can be set up in reserves. They arrive at the end of any of your Movement "
         "phases after the first, anywhere more than 9\" horizontally from all enemy models."),
        ("24.10", "[DEVASTATING WOUNDS]",
         "A Critical Wound scored with a [DEVASTATING WOUNDS] weapon inflicts mortal wounds equal to the "
         "weapon's Damage instead of normal damage, and no save is taken. These mortal wounds can only "
         "destroy one model per Critical Wound; any excess is lost."),
        ("24.12", "FEEL NO PAIN",
         "Feel No Pain X+: each time a model with this ability would lose a wound, roll one D6. If the result "
         "is X or more, that wound is not lost. This applies to mortal wounds too."),
        ("24.15", "[HAZARDOUS]",
         "After a unit shoots or fights with a [HAZARDOUS] weapon, make one Hazard roll (06.03) for each "
         "model that used one."),
        ("24.16", "[HEAVY]",
         "Add 1 to the hit roll of attacks made with a [HEAVY] weapon if the bearer's unit Remained "
         "Stationary this turn."),
        ("24.18", "[IGNORES COVER]",
         "The target of an attack made with an [IGNORES COVER] weapon cannot have the Benefit of Cover "
         "against it."),
        ("24.22", "LEADER",
         "A CHARACTER with the Leader ability can be attached to a Bodyguard unit before the battle, forming "
         "an Attached unit (19.01). Its datasheet lists the units it can lead."),
        ("24.23", "[LETHAL HITS]",
         "A Critical Hit scored with a [LETHAL HITS] weapon automatically wounds the target; no wound roll is "
         "made."),
        ("24.25", "[MELTA X]",
         "When a [MELTA X] weapon targets a unit within half its range, add X to the attack's Damage."),
        ("24.27", "[PISTOL]",
         "A unit can shoot with its [PISTOL] weapons even while it is engaged, but only at units it is "
         "engaged with. A model that fires a [PISTOL] cannot fire its other ranged weapons in that phase."),
        ("24.30", "[RAPID FIRE X]",
         "When a [RAPID FIRE X] weapon targets a unit within half its range, add X to its Attacks."),
        ("24.36", "[SUSTAINED HITS X]",
         "Each Critical Hit scored with a [SUSTAINED HITS X] weapon scores X additional hits."),
        ("24.37", "[TORRENT]",
         "Attacks made with a [TORRENT] weapon hit automatically; no hit roll is made."),
        ("24.38", "[TWIN-LINKED]",
         "You can re-roll the wound roll of attacks made with a [TWIN-LINKED] weapon."),
    ]),
]

# Unnumbered definitions printed after the last numbered section (boxed entries, like a glossary).
GLOSSARY = [
    ("STARTING STRENGTH AND HALF-STRENGTH",
     "A unit's Starting Strength is the number of models in it when it is added to the battlefield, counting "
     "every model of an Attached unit. A unit is below its Starting Strength as soon as it has lost any "
     "models, and below its Half-strength when it has fewer than half of its Starting Strength left (for a "
     "single model: fewer than half of its starting wounds)."),
    ("DESTROYED",
     "A model is destroyed when its wounds are reduced to 0. Destroyed models are removed from the "
     "battlefield."),
    ("REVIVED",
     "A rule can return a destroyed model to its unit. The returned model is set up in coherency with "
     "full wounds, cannot take the unit above its Starting Strength, and counts as a new model for any "
     "rule that tracks destroyed models."),
]

# The rules update: (heading, body). It overrides the core rules where they conflict.
RULES_UPDATES = [
    ("ABOUT THIS UPDATE",
     "This document changes the demo core rules. Where the two disagree, this document takes precedence."),
    ("STRATAGEMS THAT CAN BE USED MORE THAN ONCE PER PHASE",
     "A Stratagem can be used a second time in the same phase only if a rule names that Stratagem and "
     "explicitly says so. Paying a reduced CP cost does not by itself allow a second use."),
    ("STRATAGEMS THAT PREVENT UNITS FROM BEING TARGETED",
     "Any Stratagem that stops a unit being targeted by ranged attacks unless the attacker is within 12\" "
     "now uses 18\" instead."),
    ("BENEFIT OF COVER AGAINST TORRENT WEAPONS",
     "The Benefit of Cover (13.08) does not apply against attacks made with [TORRENT] weapons."),
]
