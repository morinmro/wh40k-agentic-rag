# WH40K Agentic RAG Rules Assistant

An agentic RAG system for Warhammer 40,000 (11th edition) rules questions: a local LLM in a tool-calling loop
that retrieves from a rulebook (hybrid search over section-level chunks) and a SQL database of unit data, and hands
combat maths to a deterministic dice simulator. Ask in plain English; answers cite the exact rule sections used,
and everything runs locally on a 9B model.

> **Unofficial fan project.** This tool is not affiliated with, endorsed by or sponsored by Games Workshop.
> Warhammer, Warhammer 40,000, 40K and the names of factions, units and rules are trademarks of Games Workshop
> Limited. **No rules text or datasheet content is included in this repository.** You supply your own copies of
> the rules and unit data (see [Setup](#setup)), and they stay on your computer. To try it without them, use the
> invented [demo dataset](#try-it-with-the-demo-data); the screenshots below use it.

![A rules question answered with citations to the sections it used](docs/img/chat-rules.png)

## Highlights

- **Retrieval over structure, not fixed-size chunks.** The rulebook PDF is split into its numbered sections by
  reading the heading fonts, so every chunk is a whole rule that can be cited as "(Core Rules 05.02)". Search is
  hybrid: embeddings (`nomic-embed-text`) plus keyword and title overlap, explicit section references and a
  preference for the rules update over the base rules.
- **Agentic, not single-shot.** The model works in a tool-calling loop over two sources: the rules index and a
  SQLite database of datasheets, with lookups for units, detachments, stratagems, abilities and read-only SQL.
  Rules definitions of tricky terms ("below Starting Strength", "attached unit") are attached automatically.
- **Arithmetic is never left to the LLM.** Combat questions go to a Monte-Carlo dice engine that applies the
  attack sequence, weapon abilities and the units' own abilities, which an interpreter reads from the datasheet
  text. Its exact figures are appended to the answer word for word.
- **Measured.** An end-to-end benchmark grades answers with regex checks written from the source material, and a
  separate retrieval benchmark scores the retriever alone (hit@1, recall@5, MRR) with an ablation of its
  parts. [Results below](#results).
- **Runs anywhere you have Ollama.** Gradio GUI with chat and a standalone attack calculator, a CLI, and a
  self-contained demo dataset so the whole pipeline can be built and tested without the real data.

```mermaid
flowchart LR
    PDF["Rules PDFs"] -->|"font-aware section splitter"| IDX[("Rules index<br>section chunks + embeddings")]
    CSV["Datasheet CSVs"] -->|"build_db"| DB[("SQLite<br>units, weapons, abilities, points")]
    Q["Question"] --> PRE["Pre-fetch: hybrid search,<br>term definitions, unit names"]
    PRE --> LLM["qwen3.5:9b on Ollama<br>tool-calling loop"]
    LLM -->|"search_rules, get_rule_section"| IDX
    LLM -->|"get_unit_datasheet, get_detachment,<br>search_stratagems, query_database"| DB
    LLM -->|"calculate_attack"| CALC["Dice engine + ability interpreter"]
    CALC --> DB
    LLM --> ANS["Answer with citations<br>+ exact calculator figures"]
```

## Results

Model `qwen3.5:9b`, 16k context, on a consumer GPU (88% of the model in VRAM), real rulebook and datasheets.

**End-to-end answers** (`bench/run.py`, 29 questions; a question passes only if every check passes):

| Category | What it tests | Passed | Check score | Median time |
|---|---|---|---|---|
| lookup | stats, points, profiles, leaders, detachments | 9/9 | 100% | 34 s |
| rules | core rules, rules updates, multi-step rules reasoning | 10/10 | 100% | 26 s |
| scenario | "X shoots/fights Y" through the attack calculator | 5/5 | 100% | 59 s |
| sql | free-form database question | 1/1 | 100% | 27 s |
| conversation | follow-ups and long chats: "that unit", "what if they were in cover?" | 4/4 | 100% | 40 s |
| **overall** | | **29/29** | 100% | 36 s |

A perfect run is partly luck: `krieg-revive` passed this time, but only in 4 of 22 recorded runs, so 28/29 is the more
typical result. Its failures are a **reasoning** limit, not a retrieval one. The tool results contain every fact
needed: the attached unit's Starting Strength, the optional medi-pack, and the upgrade for two of them. But the answer
needs four inferences chained into a conditional answer, which the 9B model rarely completes.

Problems found by reading the answers and tool calls, not just the scores, and how they were fixed:

| Seen | Cause | Fix |
|---|---|---|
| A rules question about one critical wound was answered with unrelated casualty figures | The attack-scenario check took it for a whole attack to simulate | Questions that state a dice result are excluded |
| "D6+3 (roll 3D6 and add 3)" | The model misreads dice notation | Datasheets spell out their dice values with range and average |
| In long chats, answers stopped mid-sentence | Every earlier lookup stayed in the context window until it was full | Earlier lookups are dropped, room is kept for the answer, and a cut-off answer is retried |
| Correct stats followed by invented rules ("Toughness 6 means it can sustain 6 wounds") | Every answer was told to end with an explanation | Questions that only ask for values get only the values; a weapon asked about comes with its ability rules |
| A points cost given from memory, and wrong | Told to be brief, the model skipped the lookup | An answer without a lookup is refused |
| "3x Heavy Bolters" was calculated with one heavy bolter | The model dropped the number when calling the calculator | Weapon numbers are read from the question in code and override the model's |
| Correct attack results explained wrongly ("cover worsens the save", wounds given as kills) | The model had to interpret a table of averages | The calculator writes the result and the breakdown itself; the model passes them on |

These show a pattern: with a model this size, putting the right fact or a short reminder next to the data works
better than another instruction in the system prompt. Adding general instructions there appeared to make an unrelated
rules question worse, so they were taken out again.

**Retrieval only** (`bench/retrieval.py`, 35 player-style questions, each labelled with the sections that answer
it):

| Search | hit@1 | recall@5 | MRR |
|---|---|---|---|
| hybrid (used by the assistant) | 74% | 89% | 0.82 |
| embeddings only | 77% | 91% | 0.84 |
| keywords only | 51% | 64% | 0.57 |

**Demo dataset** (invented rulebook and units, reproducible by anyone): end to end 15/16 (lookup 6/6, rules 5/6,
attack scenarios 3/3, SQL 1/1; median 13 s per answer). Retrieval on its 64-chunk rulebook: hybrid hit@1 88%,
recall@5 100%, MRR 0.94 (embeddings only 92% / 100% / 0.96, keywords only 68% / 82% / 0.77). The demo is small
and was written alongside its questions, so treat it as a working example rather than a measure of quality.

The miss, `devastating-one-model`, is a known **model limitation**, left as it is. It passes about half the time. Rule
24.10 ("one model per Critical Wound; any excess is lost") is the top search result, yet the model sometimes applies
the general mortal-wounds rule (06.02, damage carries over) instead. Telling the specific rule from the general one is
where the 9B model is weakest. The rulebook states no "specific beats general" principle for the prompt to cite, so
the case isn't prompted around.

What the numbers say, and what they don't:
- The question sets are small (29 end-to-end, 35 retrieval), so a single case moves a score by 3-4 points.
  Answers also vary between runs; `--repeat` measures that.
- A pass means the required facts are there and no known wrong claim is. It doesn't vouch for every sentence: the
  explanations the model writes itself, mainly in rules answers and "why" questions, can still contain a wrong detail the checks
  don't know about.
- The hybrid keyword boosts were tuned while building the assistant, against end-to-end failures. On the
  separate retrieval set they don't beat plain embeddings: they fix some questions and push others out of the
  top 5 (e.g. a one-sentence section loses to a longer one whose title shares the question's words). Tuning
  the weights on a held-out split is the obvious next step.
- A retrieval miss doesn't have to mean a wrong answer: the agent can search again with other words or fetch a
  section by number. The end-to-end benchmark is what measures the combined effect.

## Try it with the demo data

The demo is a short invented rulebook and eight invented units in two factions (`demo/make_demo.py`,
`demo/rulebook.py`), written for this project in the same formats as the real data. The real build pipeline
runs on it unchanged.

```
ollama pull qwen3.5:9b
ollama pull nomic-embed-text
pip install -r requirements.txt
python build.py --demo                       # generate the demo PDFs and CSVs, build DB + rules index
python app.py --demo                         # GUI at http://127.0.0.1:7860
python ask.py --demo "Can my unit shoot after it advanced?"
python bench/retrieval.py --demo             # retrieval benchmark (embeddings only, no chat model)
python bench/run.py --demo                   # end-to-end benchmark, demo/questions.yaml
python -m pytest tests                       # without real data, only the tests that need it are skipped
```

| Chat with an attack calculation | Attack calculator (plain display mode) |
|---|---|
| ![Chat answer backed by the attack calculator](docs/img/chat-calculator.png) | ![Attack calculator with probability chart](docs/img/calculator.png) |

## Using it with the real data

```
python app.py                      # GUI in your browser: chat + attack calculator
python ask.py "Can a unit shoot after it advanced?"
python ask.py                      # command-line chat with follow-ups
```

## GUI

`python app.py` opens **http://127.0.0.1:7860** in your browser. It's local only and isn't reachable from other
devices. Use `--port` or `--no-browser` if needed.

- **Chat tab**: ask questions in plain English. Each lookup appears live as a collapsible step, and the answer
  streams in. The right-hand panel shows:
  - the attack calculation behind the answer, with a chart of the chance of destroying N models
  - the rules sections the answer cites, which you can expand to read the actual rule text and check it.

  "Careful mode" turns on the model's reasoning (slower, often more accurate). The **model picker** lists every
  installed Ollama model that supports tool calling; embedding-only models are left out.
- **Attack calculator tab**: no language model, results in about a second.
  - Pick attacker and target (searchable, with faction filters) and model counts. **Model counts** can be
    anything from 1 up to the unit's full strength, so units that have taken casualties work (e.g. 15 left of 20
    Cadian Shock Troops). A count above full strength is lowered to it when you leave the field, with a note
    under the field, and is checked again when you press Calculate. The help text shows the full-strength sizes.
  - **Swap button** (⇄) exchanges attacker and target: unit, faction filter, model count and attached leader.
    Weapons reset to the new attacker's default loadout and the ability ticks are cleared.
  - **Weapons** are a table of count, weapon and default loadout. Counts are pre-filled from the default loadout
    and can be edited freely, e.g. 2 meltaguns in a 20-model squad; 0 means don't fire. A loadout that looks
    outside the datasheet's wargear options gets a **warning** under the table and in the result, for example
    too many of one special weapon, or lasguns not reduced for the weapons that replace them. For a unit below
    full strength, limits like "for every 10 models" use the smallest size it could have started at (15 Krieg ->
    a 20-model unit). These are warnings
    only: the calculation always uses your counts, so a misread datasheet never blocks a legal loadout.
  - **Attached leader** works for the attacker as well as the target. The leader's weapons get their own count
    table and fire too. Its "while leading a unit" abilities apply to the whole unit, and "this model's attacks"
    abilities apply only to the leader (rule 19.04).
  - Set the situation (charged, stationary, cover, objective, indirect fire, distance) and any advanced
    modifiers (stratagems, auras).
  - Results show the average, the chance to wipe the unit, a probability chart and a per-weapon table.
  - Datasheet abilities appear as applied / not applied / doesn't apply. Tick "Also apply" or "Leave out" and press
    Recalculate.
- **Display mode**: an Adeptus Mechanicus style *knowledge terminal* look (phosphor text, scanlines,
  in-universe wording) or *Plain*. The choice is remembered in your browser. Answers, numbers and citations stay
  plainly readable in both. The styling is original homage, with no Games Workshop artwork or logos.

Code: `wh40k/ui/`. `app.py` is the layout, `logic.py` the testable logic, `strings.py` every piece of wording in
both voices, and `theme.py` plus `terminal.css` the look.

## How it works

```
question ──► prefetch top rules passages (hybrid search)
         └─► qwen3.5:9b (Ollama) ──tool calls──► search_rules / get_rule_section   ─► rules_chunks.json + embeddings
                                              ├► get_unit_datasheet               ─┐
                                              ├► get_detachment                    │
                                              ├► search_stratagems / abilities     ├► data/processed/wh40k.db (SQLite)
                                              ├► calculate_attack (dice engine)    │
                                              └► query_database (read-only SQL)   ─┘
         ◄── answer with citations, e.g. (Core Rules 06.02 Mortal Wounds), (Datasheet: Hive Tyrant)
```

- **Rules index** (`wh40k/build_rules.py`): the Core Rules PDF is split on its numbered sections
  (`06.02 Mortal Wounds`, `21.02 Surge Move`, …) using the PDF's heading fonts. That gives about 150 sections
  that can be cited by number. The boxed definitions and FAQs on the "Continued in the app" pages (Starting
  Strength and Half-strength, Destroyed, Revived, Mixed Keywords, FAQs…) have no numbers, so they become their own
  sections, cited by page. The Rules Updates PDF is split on its bold headings.
- **Glossary of defined terms** (`GLOSSARY` in `wh40k/rules.py`): when a question or a looked-up datasheet,
  ability or stratagem uses a precisely defined term ("below its Starting Strength", "return destroyed models",
  "attached unit", "mortal wounds", "benefit of cover"…), the rule that defines it is attached automatically, once
  per question. This stops the model paraphrasing such terms wrongly. Chunks are embedded with
  `nomic-embed-text`. Search combines embedding similarity with keyword and title matches, and pulls in a section
  directly when its number appears in the query.
- **Stats DB** (`wh40k/build_db.py`): the datasheet CSV export is loaded into SQLite with the HTML stripped.
  It adds convenience views (`unit_stats`, `unit_weapons`, `unit_abilities`, `unit_keywords`, `unit_costs`).
- **Attack calculator** (`wh40k/combat.py`): resolves "X shoots/fights Y" scenarios in code instead of in the
  LLM. It loads both datasheets, picks the default loadout (or the weapons you name), and runs the Core Rules
  attack sequence 10,000 times with a fixed seed:
  - hit, wound, save and damage, including critical hits and wounds and invulnerable saves
  - allocation (wounded models first, characters last), with excess damage lost and Feel No Pain
  - weapon abilities: Blast, Rapid Fire, Melta, Heavy, Torrent, Sustained Hits, Lethal Hits, Devastating
    Wounds, Anti-X, Twin-linked, Lance, Ignores Cover, Indirect Fire, and keyword-conditional versions
  - cover (worsens BS by 1, 13.08) and attached-unit Toughness (19.02)
  - the default loadout per model type: a model fires its pistol only if it has no other gun (24.07), and fights
    with one melee weapon (its best against the target) plus any Extra Attacks weapons

  It reports averages per weapon, the chance of destroying N models, and the median and spread of wounds lost.
  Its tests are in
  `tests/test_combat.py`, which checks results against hand-calculated probabilities.
- **Ability interpreter** (`wh40k/abilities.py`): reads the attacker's and target's datasheet abilities and turns
  recognised effects into modifiers: re-rolls, ±1 to hit or wound, +A/S/D/AP, damage reduction, critical hits on 5+,
  weapon abilities given to the unit's attacks (Lethal Hits, Ignores Cover, Anti-X, Lance and so on), Feel No Pain,
  invulnerable saves (including a Leader's, and its better value for some units), and Stealth. It's deliberately
  cautious:
  - An effect is **applied** only when every condition can be checked from the scenario: charged, stationary,
    phase, or target keywords such as "targets a MONSTER/VEHICLE unit", "(excluding …)" or "a unit that can FLY".
  - Anything else is **reported but not applied**: objectives, auras, optional or once-per-battle abilities,
    choose-one options, wargear, "its prey", distances and so on. You can force one on with
    `use_abilities=["Name"]` or switch one off with `ignore_abilities`.
  - Stratagems, detachment rules and abilities of *other* units are never applied automatically; pass them as
    modifiers.
  Tests: `tests/test_abilities.py`. Several cases are false positives found by auditing random database samples.
- **Detachments** (`get_detachment` in `wh40k/stats.py`): find a detachment by name (fuzzy; a wrong faction guess
  falls back to all factions) and return its rule, enhancements with points, and stratagems in one result, or list
  a faction's detachments. Detachment names in a question are detected and pointed out to the model, and the
  ability and stratagem searches also match detachment names. Detachment rules come from the datasheet data, not
  the rulebook PDFs.
- **Datasheet output** marks each wargear ability as *in default loadout* or *OPTIONAL*, so answers about medi-packs,
  vox-casters and similar gear can be given conditionally. Dice values are spelled out ("D6+3 = roll one D6, then add 3
  to the result (4 to 9, average 6.5)"), and when the question names a weapon, the rules of that weapon's abilities are
  attached from the rules index.
- **Agent** (`wh40k/agent.py`): a tool-calling loop on the local model. The model can make up to 6 rounds of
  tool calls. Raw SQL is limited to single `SELECT`s on a read-only connection.
- **Conversation memory** (`Assistant` in `wh40k/agent.py`): earlier questions and answers are kept, but not the lookup
  results behind them, which would fill the context window within a few questions. Follow-ups are told which units and
  which calculation came before. Token use is tracked, and lookups stop while there is still room to answer.

## Setup

1. Install [Ollama](https://ollama.com), start it (`ollama serve`) and pull the models:
   ```
   ollama pull qwen3.5:9b
   ollama pull nomic-embed-text
   ```
2. Install the Python dependencies:
   ```
   uv pip install -r requirements.txt      # or: pip install -r requirements.txt
   ```
   Then check Ollama and the models with `python scripts/check_ollama.py`.
3. Put the source data in place. **It is not in this repository:** the rules PDFs are Games Workshop copyright,
   and the unit data is a third-party CSV export, so you need your own copies:
   - `data/raw/rules/warhammer40k_11th_core_rules.pdf`, `warhammer40k_11th_core_rules_updates.pdf`
   - `data/raw/stats/*.csv` (datasheet CSV export, `|`-delimited)
4. Build the database and the rules index (about a minute):
   ```
   python build.py
   ```
   Rerun this after updating the CSVs (`--db`) or the PDFs (`--rules`).
5. Run the tests: `python -m pytest tests` (the rules-index and scenario tests need Ollama running).

## Usage

```
python ask.py "How many CP do I gain each Command phase?"
python ask.py -v "What does a Hive Tyrant need to wound Intercessors in melee?"   # show tool calls/results
python ask.py --think "..."         # let the model reason before answering (slower, better on multi-step rules)
python ask.py -m qwen3.5:27b "..."  # use a different Ollama model
python ask.py "A Leman Russ Battle Tank fires on 5 Intercessors in cover. What happens?"
```

The calculator can also be used directly from Python:

```python
from wh40k.combat import attack_report
print(attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5, cover=True))
# target on an objective the tank's army doesn't control -> Armoured Spearhead's full re-roll applies:
print(attack_report("Leman Russ Battle Tank", "Intercessor Squad", target_models=5,
                    use_abilities=["Armoured Spearhead"]))
```

Safeguards in code against common small-model mistakes:
- **Unit names in the question** are detected and listed for the model, with a pointer to `get_unit_datasheet`.
  Without this, it sometimes searched for "Death Korps of Krieg" as a faction and then invented answers.
- **Attack scenarios must use the calculator**: if the model answers one without calling `calculate_attack`, it's
  sent back to call it, so it never estimates outcomes itself.
- **"What if…?" after a calculation** ("What if they were in cover?") counts as an attack scenario too, so the
  calculator runs again instead of the old result being repeated.
- **Values must be looked up**: if a question asks for a stat, points cost or profile and the model answers without a
  lookup, it's sent back to do one.
- **Cut-off answers**: if the context window fills up mid-answer, the answer is retried once with more room. If that
  fails too, it's marked as incomplete.
- **Unfinished answers**: if the model ends with an announcement like "Let me search for…:" instead of a tool call,
  it's told to continue. When it runs out of lookups, it's told to answer with what it has.

For scenario questions, three things don't depend on the language model:
- **Scenario hints**: plain-English facts in your question ("charges", "10 inches away", "in cover",
  "remained stationary", "on an objective", "half distance") and weapon numbers ("3x heavy bolters") are read in code
  and passed to the calculator, even if the model forgets them.
- **The explanation**: the calculator writes the one-sentence result and a breakdown per weapon: what it needed to roll
  and why, what its abilities did, and the spread of results. The words come from the same tables the simulation uses,
  and a test recomputes the averages from the printed rolls. The model only passes the result on and answers anything
  else in the question.
- **Exact figures**: the calculator's key lines (weapons, situation, average result, probabilities, and which
  abilities were and weren't applied) are appended to every scenario answer word for word, under
  "Calculator output (exact figures)".

Scenario answers are only as good as the stated situation. Mention range (half range for Rapid Fire and Melta),
whether the attacker moved (Heavy), cover, charges, attached leaders and the weapons fired. Anything you leave
out uses the default: not in half range, moved, no cover, default loadout.

In interactive mode, follow-up questions keep the conversation ("What is that unit's Toughness?"). `/reset` clears it and `/quit` exits.

Environment overrides: `WH40K_CHAT_MODEL`, `WH40K_EMBED_MODEL`, `WH40K_NUM_CTX` (default 16384), `OLLAMA_HOST`.

## Benchmark

`bench/questions.yaml` holds questions with checked correct answers: lookups, SQL, core rules, attack
scenarios and conversations (`after:` lists the questions asked first in the same chat). Each question has regex checks such as "must mention 26 and D3+1" or "must NOT say 0 models are
revived", or a calculator number with a tolerance. Wrong rules claims seen in earlier answers (`WRONG_CLAIMS` in
`bench/run.py`) and cut-off answers fail any question. `bench/run.py` runs them through the assistant and grades them:

```
python bench/run.py                                  # everything, current settings
python bench/run.py --think --label think            # compare reasoning mode
python bench/run.py --ctx 8192 --label ctx8k         # smaller context (fits the GPU better)
python bench/run.py -m <other model> --category rules
python bench/run.py --ids krieg-revive --repeat 3    # answers vary between runs: repeat to see how often
python bench/run.py --compare bench/results/A.json bench/results/B.json
```

Each run saves `bench/results/<time>_<label>.json` (every answer and check) and a `.md` report with the failures
and full answers. It also records how much of the model was on the GPU. Add `--demo` to run
`demo/questions.yaml` against the demo dataset instead.

**Current standing**: see [Results](#results). Results vary between runs, so use `--repeat` before trusting a
single pass or fail. The weakest case is `krieg-revive`, a multi-step rules question that passed 4 of 22
recorded runs, and 1 of 3 with `--think`.

**Retrieval benchmark.** `bench/retrieval.py` scores the rules search on its own, with no chat model involved.
`bench/retrieval.yaml` (or `demo/retrieval.yaml` with `--demo`) lists questions worded the way players ask them,
each with the sections that answer it, chosen from the rulebook rather than from the retriever's output. The
script reports hit@1, recall@k and MRR for the hybrid search the assistant uses and for its embedding-only and
keyword-only parts:

```
python bench/retrieval.py            # k=5, all three modes
python bench/retrieval.py --k 3 -v   # also list what each mode missed
```

**Adding your own questions:** copy a case in `questions.yaml`, then write the expected answer and checks from the
datasheet or rulebook, not from what the tool said. Good checks name the specific number or term that a correct
answer must contain, and the specific wrong answer you have seen it give.

## Layout

| Path | Purpose |
|---|---|
| `app.py`, `wh40k/ui/` | GUI (Gradio): layout, logic, wording, theme |
| `ask.py` | CLI entry point |
| `build.py` | Builds the SQLite DB and rules index (`--demo`: from the demo dataset) |
| `wh40k/config.py` | Paths and model settings |
| `wh40k/build_db.py`, `wh40k/stats.py` | Stats database build and lookups |
| `wh40k/build_rules.py`, `wh40k/rules.py` | Rules chunking/embedding and search |
| `wh40k/combat.py` | Attack calculator (dice engine) |
| `wh40k/abilities.py` | Turns datasheet ability text into calculator modifiers |
| `tests/test_combat.py`, `tests/test_abilities.py` | Calculator and ability-interpreter checks |
| `tests/test_scenario.py`, `tests/test_rules_index.py` | Scenario parsing, rules-index structure, glossary, wargear labels |
| `bench/questions.yaml`, `bench/run.py` | End-to-end benchmark questions and runner; results in `bench/results/` |
| `bench/retrieval.yaml`, `bench/retrieval.py` | Retrieval-only benchmark (hit@1, recall@k, MRR) |
| `demo/` | Invented demo dataset: generator, rulebook text, demo benchmark questions |
| `tests/test_bench.py` | Checks the grader against real right and wrong answers |
| `tests/test_conversation.py` | Long chats, cut-off answers, follow-ups and required lookups, with a stand-in for the model |
| `tests/test_ui.py` | GUI logic: form handling, results, wording in both modes, sources |
| `tests/test_detachments.py` | Detachment lookups, search fallbacks, SQL filter |
| `wh40k/agent.py` | System prompt, tools and the tool-calling loop |
| `tests/test_demo.py`, `tests/conftest.py` | Whole pipeline on the demo data; skips real-data tests when that data is absent |
| `scripts/check_ollama.py`, `scripts/inspect_stats.py` | Check the Ollama setup; print the CSV columns |
| `docs/img/` | README screenshots (taken with the demo data) |

## Known limitations

- Only the Core Rules and Universal Rules Updates are indexed. Faction Packs and Codex rules exist only as
  the ability, stratagem and detachment text in the datasheet data.
- The Rules Updates cite *assault disembark move (18.06)* and *shock disembark move (18.07)*, but the
  Core Rules PDF here stops at 18.05. Those moves are only described in the update itself.
- Diagram-only content (example images, flowcharts) is not captured.
- A 9B model can still misapply rules on long multi-step questions. Use `--think` or a larger model when accuracy matters.
- Attack calculator: modifier caps ("Modifying Dice Rolls") are only in the app, not the PDF, so modifiers are
  applied exactly as given. Damage reduction is assumed to have a minimum of 1, and also applies to the mortal
  wounds from Devastating Wounds (they equal the attack's Damage). The defender's allocation order
  puts the largest non-CHARACTER group first. [PRECISION], [HAZARDOUS] self-damage and stratagems are not
  simulated, and Lethal Hits always auto-wounds.

## License

The code in this repository is released under the [MIT License](LICENSE). The licence covers only this project's
own code and documentation. It grants no rights to Games Workshop's rules, datasheets, names or other intellectual
property, or to any third-party unit data, which you must obtain and use under its own terms. Dependencies keep
their own licences: notably PyMuPDF, used to read the PDFs, is AGPL-3.0 (or commercial), which matters if you
distribute or host a product built on this code.
