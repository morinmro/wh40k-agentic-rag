# Roadmap

## GUI

Framework: **Gradio**, running locally (`python app.py`, opens in the browser). The UI stays a thin layer over the
existing `wh40k` package; the back end returns structured results (numbers, rows, lists) and the existing text output
is built from them, so the chat, tests and benchmark keep working.

### Decisions so far
- **Platform:** this PC only for now, so the app binds to localhost (127.0.0.1) with no network exposure. Use flexible
  rows/columns (no fixed widths) so a phone/tablet version later is a matter of network access and layout tweaks,
  not a rebuild.
- **First version scope:** Chat + Attack Calculator.
- **Look:** Adeptus Mechanicus "knowledge terminal" theme from version 1, **switchable** to a plain mode (flavour
  wording and effects off, standard readable styling).

### Version 1 - Chat + Attack Calculator (built 2026-11-15)

Status: done and checked in the browser (both tabs, both display modes, mode remembered across reloads).
Known limitations / ideas noticed while testing:
- Progress steps already in the conversation keep the wording of the mode they were created in.
- The model's own prose can still misquote calculator numbers (seen: "76 wounds" for 7.6); the exact
  figures are always shown underneath the answer and in the right-hand panel.
- The unit dropdowns list all ~1,500 datasheets until a faction filter is chosen; typing filters them.
- Plain mode follows the operating system's light/dark setting.

### Version 1.1 (2026-11-16)
- **Fixed:** the "Probability of casualties" bar graph kept the previous result's bars. Cause: sending a y-axis limit
  together with new data makes Gradio 6.32's BarPlot ignore the new data (reproduced in a minimal app). The chart now
  only receives data; bar charts start at 0 anyway. A regression test guards against re-adding the axis limit.
- **Added:** attached leader for the attacker (calculator, GUI and chat tool). Unit-wide / "while leading" abilities
  apply to every model; "this model's attacks" abilities only to the model that has them (19.04).
- **Added:** chat model picker (installed Ollama models with tool support).
- **Added:** weapon-count table in the Ballistic Calculus tab (free counts, wargear options shown for reference).

### Version 1.2 (2026-11-16)
- **Added:** model counts snap to the nearest legal unit size (e.g. Krieg: 10 or 20) when the field is left, with a
  note; checked again on Calculate. Clamped in code; the number field has no min/max (Gradio 6 rejects an empty
  field otherwise).
- **Added:** swap attacker and target button.
- **Added:** count table for the attached leader's weapons.
- **Added:** wargear-limit warnings for the weapon counts (per-weapon limits, shared "one of the following" limits,
  "same weapon at most once/twice" footnotes, and replaced weapons not reduced). Warnings only.
- **Fixed:** casualty chart x-axis sorted as text (0, 1, 10, 11, ..., 2) on targets of 10+ models.

### Version 1.2.1 (2026-11-16)
- **Changed:** "Models in unit" no longer snaps to a full-strength size, which ruled out units that had taken
  casualties. Full strength is now a hard upper limit and any count from 1 up to it is allowed (e.g. 15 left of a
  20-model unit). Weapon defaults are worked out for the actual count; wargear limits use the smallest size the
  unit could have started at.

The original version 1 plan, for reference:
- **Chat tab**
  - Question box, conversation history, "New conversation", "Careful mode (slower)" toggle (= `--think`)
  - Live progress steps as tools run (collapsible), streamed final answer
  - Calculator results shown as a card with a kill-probability bar chart
  - Clickable citations (e.g. "Core Rules 06.02") opening the rule text in a side panel
- **Attack Calculator tab** (no LLM, about 1 second)
  - Searchable attacker/target dropdowns with faction filters and model counts
  - Weapons pre-filled from the attacker's datasheet (default loadout pre-ticked)
  - Situation: charged, stationary, cover, objective, distance slider; advanced section for modifiers/stratagems
  - Ability toggles: applied / not applied / doesn't apply shown as checkboxes (maps to `use_abilities` /
    `ignore_abilities`)
  - Results: average, kill-distribution chart, per-weapon table, chance to wipe the unit
- **Also:** status bar (Ollama reachable, model, % on GPU), startup checks with clear messages if Ollama isn't
  running or the data hasn't been built.
- **Theme (switchable: Terminal / Plain):** all styling in theme objects + CSS files; our own class names on key
  elements (`answer-card`, `progress-step`, `calc-result`, ...); all user-facing wording in one strings table with a
  terminal and a plain variant.
  - Terminal: dark background, green/amber phosphor monospace text (e.g. VT323 / Share Tech Mono), soft glow, subtle
    scanlines, data-slate frames, progress steps as litanies ("Consulting the datavaults..."), `++ motto ++` headers,
    optional boot sequence and typewriter reveal.
  - Plain: same layout, plain wording, effects off.
  - Rules for both: answers, numbers and citations stay high-contrast and plainly worded; original/homage styling only
    - no Games Workshop logos or artwork.

### Later versions
- **Datasheet browser** (no LLM): search a unit and see a clean card - stats, weapons, abilities with the
  optional-wargear labels, keywords, points, can lead / led by.
- **Rules browser** (no LLM): search rules sections by keyword or number, read the full text, including the
  definitions/FAQ pages.
- **"This answer is wrong" button:** saves question, answer and a note to a file, ready to turn into a benchmark case
  in `bench/questions.yaml`.
- **Phone/tablet access** over home Wi-Fi: local network only (never the internet), possibly a simple password,
  layout checked on small screens.

### Potential defects to review
- _None open._ (The bar-graph refresh defect reported 2026-11-15 was fixed in version 1.1.)
- Fixed 2026-11-16 (1.2): the casualty chart sorted its x-axis as text (0, 1, 10, 11, ..., 2) once a target could
  lose 10 or more models. Present since version 1, not a regression: the labels are text, and the chart orders
  text alphabetically. Both charts now get a fixed numeric category order when they're created. Nothing is added
  to the data updates, so the y_lim refresh problem can't come back. A regression test guards it.
- Fixed 2026-11-16: the assistant couldn't answer detachment questions. The data was in SQLite, but the search
  tools matched rule names, not detachment names, and the model gave up instead of using SQL. Added
  `get_detachment`, detachment-name detection and search fallbacks. Also fixed the SQL safety filter, which
  blocked the word "detach" inside quoted text. The model can still embellish details when retelling a detachment
  (seen: wrong ability effect), the same paraphrasing weakness as with calculator numbers.

### Future enhancements
- ~~Choose the chat model in the GUI~~ - done in 1.1.
- ~~Ballistic Calculus - multiple instances of a weapon~~ - done in 1.1 (weapon-count table).
- ~~Ballistic Calculus - attached leader for the attacker~~ - done in 1.1.
- ~~Ballistic Calculus - check weapon counts against wargear limits~~ - done 2026-11-16 (version 1.2): warnings
  only, never caps.
- ~~Ballistic Calculus - cap "Models in unit" to the datasheet's limits~~ - done 2026-11-16 (1.2).
- ~~Ballistic Calculus - swap attacker and target button~~ - done 2026-11-16 (1.2).
- ~~Leader weapon counts~~ - done 2026-11-16 (1.2).
- ~~Units below starting strength in the GUI~~ - done 2026-11-16 (1.2.1): full strength is now an upper limit
  only, instead of snapping to a legal size.

### Deliberately left out (for now)
- Running the benchmark from the GUI (the command line suits it better).
- User accounts.
- A packaged `.exe` (fiddly with Python + data + Ollama; a desktop shortcut gets most of the benefit).
