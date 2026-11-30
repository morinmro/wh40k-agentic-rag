"""Gradio GUI: Chat + Attack Calculator, with a switchable "knowledge terminal" / plain look.

Run with `python app.py` (opens http://127.0.0.1:7860 in your browser; local only)."""
from __future__ import annotations

import queue
import threading

import gradio as gr

from ..agent import Assistant
from ..config import CHAT_MODEL, DEMO
from . import logic as L
from . import theme
from .strings import MODES, PLAIN, TERMINAL, t

EXAMPLES = [
    "A Leman Russ Battle Tank fires on a 5-man squad of Intercessors. What happens?",
    "A Warboss charges into 5 Intercessors and fights. What happens?",
    "Can I use the same stratagem twice in the same phase?",
    "What does the [DEVASTATING WOUNDS] ability do?",
    "Which units can lead a Death Korps of Krieg unit?",
]
DEMO_EXAMPLES = [
    "A Bastion Tank fires on 10 Swarmlings. What happens?",
    "20 Swarmlings charge a 10-model Warden Line Squad and fight. How many Wardens die?",
    "Can I use the same stratagem twice in the same phase?",
    "What does the [DEVASTATING WOUNDS] ability do?",
    "Which units can lead a Warden Line Squad?",
]

# (component, {attribute: strings-key}) - everything re-labelled when the display mode changes
_LABELS: list[tuple[gr.components.Component, dict[str, str]]] = []


def _reg(component, **attrs):
    _LABELS.append((component, attrs))
    return component


def _relabel(mode: str) -> list:
    return [gr.update(**{attr: t(mode, key) for attr, key in attrs.items()}) for _, attrs in _LABELS]


DEMO_BANNER = ('<p class="wh-demo"><b>Demo data:</b> the units, rules and detachments here are invented '
               '(demo/make_demo.py), not real game content.</p>')


def _header_html(mode: str, info: dict) -> str:
    boot = L.boot_html(mode, info) if mode == TERMINAL else ""
    cursor = ' class="wh-cursor"' if mode == TERMINAL else ""
    return (f'<div class="wh-header"><h1>{t(mode, "title")}</h1>'
            f'<p{cursor}>{t(mode, "subtitle")}</p>{boot}{DEMO_BANNER if DEMO else ""}</div>')


# ------------------------------------------------------------------ chat

def _chat_respond(message: str, history: list, careful: bool, mode: str, model: str | None,
                  bot: Assistant | None):
    """Generator: runs the agent in a thread and streams progress steps and the answer into the chat."""
    message = (message or "").strip()
    if not message:
        yield gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), bot
        return
    bot = bot or Assistant()
    bot.think = bool(careful)
    if model:
        bot.model = model          # switching model mid-conversation keeps the conversation
    history = list(history or []) + [{"role": "user", "content": message}]
    events: queue.Queue = queue.Queue()

    def work():
        try:
            events.put(("done", bot.ask(message, events.put)))
        except Exception as e:  # shown in the chat rather than crashing the page
            events.put(("error", f"{type(e).__name__}: {e}"))

    threading.Thread(target=work, daemon=True).start()
    steps: list[dict] = []
    draft = ""

    def view(extra=None):
        msgs = history + steps
        if extra is not None:
            msgs = msgs + [extra]
        return msgs

    def close_steps():
        for s in steps:
            s["metadata"]["status"] = "done"

    waiting = {"role": "assistant", "content": f"_{t(mode, 'waiting')}_"}
    yield view(waiting), "", gr.skip(), gr.skip(), gr.skip(), gr.skip(), bot
    while True:
        item = events.get()
        if isinstance(item, tuple):
            kind, payload = item
            close_steps()
            if kind == "error":
                final = {"role": "assistant", "content": t(mode, "error_answer", error=payload)}
                yield view(final), "", gr.skip(), gr.skip(), gr.skip(), gr.skip(), bot
                return
            answer = L.format_answer(payload)
            calc = bot.calc_analyses[-1] if bot.calc_analyses else None
            info = L.status(bot.model)
            yield (view({"role": "assistant", "content": answer}), "",
                   L.summary_markdown(mode, calc) if calc else f"_{t(mode, 'calc_panel_none')}_",
                   gr.update(value=L.distribution_frame(calc) if calc else L.distribution_frame({}),
                             visible=bool(calc)),     # no y_lim: see _calculate
                   L.sources_markdown(mode, payload),
                   L.status_markdown(mode, info), bot)
            return
        e = item
        if e.kind == "tool_call":
            close_steps()
            steps.append({"role": "assistant", "content": "",
                          "metadata": {"title": L.step_for_event(mode, e.name, e.text), "status": "pending"}})
        elif e.kind == "tool_result" and steps:
            preview = e.text if len(e.text) < 1500 else e.text[:1500] + "\n…"
            steps[-1]["content"] = f"```text\n{preview}\n```"
            steps[-1]["metadata"]["status"] = "done"
        elif e.kind == "thinking" and e.text.strip():
            steps.append({"role": "assistant", "content": e.text.strip()[:3000],
                          "metadata": {"title": t(mode, "thinking"), "status": "done"}})
        elif e.kind == "answer_delta":
            draft = e.text
        elif e.kind == "draft_clear":
            draft = ""
        else:
            continue
        current = {"role": "assistant", "content": draft} if draft else waiting
        yield view(current), "", gr.skip(), gr.skip(), gr.skip(), gr.skip(), bot


def _new_chat(mode: str):
    return [], None, f"_{t(mode, 'calc_panel_none')}_", gr.update(visible=False), f"_{t(mode, 'sources_none')}_"


# ------------------------------------------------------------------ calculator

def _faction_choices(mode: str) -> list[str]:
    from .. import stats
    return [t(mode, "all_factions")] + stats.faction_names()


# Model-count fields deliberately have no hard minimum/maximum: Gradio rejects out-of-range input before our code
# runs (an empty field counts as 0). _clamp() snaps the value to a legal unit size when the field is left (and
# run_calculation checks again); the legal sizes are shown as info text.
def _weapon_table(s: dict):
    return gr.update(value=s["rows"] or None)


def _attacker_changed(unit_value, phase, mode, leader=None, models=None):
    """New attacker: model count, weapon table, leader list (leader / models kept when given and valid, as on a
    swap), leader weapons and wargear options."""
    s = L.unit_setup(unit_value, phase, models)
    none = t(mode, "no_leader")
    lead = leader if leader in s["leaders"] else none
    ls = L.leader_setup(unit_value, lead, phase)
    return (gr.update(value=s["models"], info=L.size_info(s)),
            _weapon_table(s),
            gr.update(choices=[none] + s["leaders"], value=lead),
            gr.update(value=ls["rows"] or None, visible=bool(ls["rows"])),
            L.wargear_markdown(s["wargear"]) if unit_value else "")


def _leader_changed(unit_value, leader, phase):
    s = L.leader_setup(unit_value, leader, phase)
    return gr.update(value=s["rows"] or None, visible=bool(s["rows"]))


def _attacker_resized(unit_value, phase, models):
    s = L.unit_setup(unit_value, phase, models)
    return _weapon_table(s)


def _target_changed(unit_value, mode, leader=None, models=None):
    s = L.unit_setup(unit_value, "Shooting", models)
    none = t(mode, "no_leader")
    return (gr.update(value=s["models"], info=L.size_info(s)),
            gr.update(choices=[none] + s["leaders"], value=leader if leader in s["leaders"] else none))


def _clamp(unit_value, models):
    """When a 'Models in unit' field is left: snap to the nearest legal size and say so under the field."""
    c = L.clamp_models(unit_value, models)
    if not unit_value:
        return gr.skip()
    s = L.unit_setup(unit_value, "Shooting", c["value"])
    info = L.size_info(s)
    if c["changed"]:
        return gr.update(value=c["value"], info=f"⚠ {c['note']}")
    return gr.update(info=info)


def _loadout_check(unit_value, phase, models, table, leader, leader_table, mode):
    """Live wargear-limit warnings under the weapon tables (warnings only, nothing is capped)."""
    warn = L.loadout_warnings(unit_value, phase, models, table)
    if leader and leader != t(mode, "no_leader") and unit_value:
        from .. import stats
        _, fac = stats.split_unit_value(unit_value)
        warn += [f"{leader}: {w}" for w in L.loadout_warnings(f"{leader}||{fac or ''}", phase, None, leader_table)]
    return gr.update(value=L.warnings_list_markdown(warn), visible=bool(warn))


def _faction_changed(faction, unit_value, mode):
    """Filter the unit list; keep the chosen unit if it's in the new list. Returns (unit update, unit changed)."""
    choices = L.unit_choices(faction, t(mode, "all_factions"))
    keep = unit_value if unit_value in {v for _, v in choices} else None
    return gr.update(choices=choices, value=keep), keep != unit_value


def _att_faction(faction, unit_value, phase, mode):
    unit, changed = _faction_changed(faction, unit_value, mode)
    rest = _attacker_changed(None, phase, mode) if changed else tuple(gr.skip() for _ in range(5))
    return (unit, *rest)


def _tgt_faction(faction, unit_value, mode):
    unit, changed = _faction_changed(faction, unit_value, mode)
    rest = _target_changed(None, mode) if changed else (gr.skip(), gr.skip())
    return (unit, *rest)


def _swap(a_fac, a_unit, a_models, a_leader, t_fac, t_unit, t_models, t_leader, phase, mode):
    """Swap attacker and target: unit, faction filter, model count and attached leader change sides. Weapons and
    leader weapons reset to the new attacker's defaults; ability toggles from the last result are cleared."""
    all_label = t(mode, "all_factions")
    att = _attacker_changed(t_unit, phase, mode, leader=t_leader, models=t_models)
    tgt = _target_changed(a_unit, mode, leader=a_leader, models=a_models)
    return (gr.update(value=t_fac), gr.update(choices=L.unit_choices(t_fac, all_label), value=t_unit), *att,
            gr.update(value=a_fac), gr.update(choices=L.unit_choices(a_fac, all_label), value=a_unit), *tgt,
            gr.update(choices=[], value=[], visible=False), gr.update(choices=[], value=[], visible=False),
            gr.update(visible=False))


def _calculate(mode, *form, keep_abilities=False):
    *fields, use_sel, ignore_sel, att_leader, lead_ws = form
    a = L.run_calculation(*fields, use_abilities=use_sel if keep_abilities else None,
                          ignore_abilities=ignore_sel if keep_abilities else None,
                          attacker_leader=None if att_leader == t(mode, "no_leader") else att_leader,
                          leader_weapons=lead_ws)
    unknown, applied, _ = L.ability_choices(a)
    if keep_abilities:   # keep the user's ticks and the options they came from
        unknown = list(dict.fromkeys((use_sel or []) + unknown))
        applied = list(dict.fromkeys(applied + (ignore_sel or [])))
    else:
        use_sel, ignore_sel = [], []
    ok = a.get("ok")
    return (L.summary_markdown(mode, a),
            # Never send y_lim with new data: Gradio 6.32's BarPlot then keeps drawing the OLD bars (reproduced in a
            # minimal app). Bar charts start their y-axis at 0 by default anyway.
            gr.update(value=L.distribution_frame(a), visible=bool(ok)),
            gr.update(value=L.per_weapon_frame(a), visible=bool(ok)),
            L.abilities_markdown(mode, a) if ok else "",
            gr.update(choices=unknown, value=[u for u in (use_sel or []) if u in unknown], visible=bool(unknown)),
            gr.update(choices=applied, value=[i for i in (ignore_sel or []) if i in applied], visible=bool(applied)),
            gr.update(visible=bool(ok and (unknown or applied))),
            a.get("report", "") if ok else "")


# ------------------------------------------------------------------ layout

def build() -> gr.Blocks:
    _LABELS.clear()
    mode0 = TERMINAL
    with gr.Blocks(title="WH40K Agentic RAG Rules Assistant", fill_width=True) as demo:
        bot_state = gr.State(None)
        with gr.Row(equal_height=False):
            with gr.Column(scale=5):
                header = gr.HTML(_header_html(mode0, {"online": True}))
            with gr.Column(scale=2, min_width=240):
                mode = gr.Radio(MODES, value=mode0, label=t(mode0, "mode_label"), elem_classes=["wh-mode"])
                status_md = gr.Markdown("", elem_classes=["wh-status"])
        warnings_md = gr.Markdown("", elem_classes=["wh-warning"], visible=False)

        with gr.Tabs():
            # ---------------------------------------------------------- chat tab
            with gr.Tab(t(mode0, "tab_chat")) as chat_tab:
                _reg(chat_tab, label="tab_chat")
                with gr.Row(equal_height=False):
                    with gr.Column(scale=3):
                        # no floating label: it overlapped the first message
                        chatbot = gr.Chatbot(show_label=False, height=560, elem_classes=["wh-chat", "wh-frame"],
                                             buttons=["copy"])
                        with gr.Row():
                            # lines=1 so Enter sends (in a multi-line box Enter only adds a new line)
                            ask_box = _reg(gr.Textbox(placeholder=t(mode0, "ask_placeholder"), show_label=False,
                                                      scale=6, lines=1, max_lines=6, autofocus=True),
                                           placeholder="ask_placeholder")
                            ask_btn = _reg(gr.Button(t(mode0, "ask_button"), variant="primary", scale=1),
                                           value="ask_button")
                        with gr.Row():
                            careful = _reg(gr.Checkbox(False, label=t(mode0, "careful"), info=t(mode0, "careful_info"),
                                                       scale=2), label="careful", info="careful_info")
                            model_dd = _reg(gr.Dropdown([CHAT_MODEL], value=CHAT_MODEL, label=t(mode0, "model_label"),
                                                        info=t(mode0, "model_info"), scale=2, min_width=200),
                                            label="model_label", info="model_info")
                        new_btn = _reg(gr.Button(t(mode0, "new_chat"), variant="secondary", size="sm"),
                                       value="new_chat")
                        gr.Examples(DEMO_EXAMPLES if DEMO else EXAMPLES, inputs=[ask_box], label="Examples")
                    with gr.Column(scale=2):
                        calc_title = _reg(gr.Markdown(f"#### {t(mode0, 'calc_panel_title')}",
                                                      elem_classes=["wh-panel-title"]), value="calc_panel_title")
                        chat_calc_md = gr.Markdown(f"_{t(mode0, 'calc_panel_none')}_",
                                                   elem_classes=["wh-calc-summary", "wh-frame"])
                        chat_calc_plot = gr.BarPlot(x="Models destroyed", y="Chance (%)", height=220, sort=L.CASUALTY_ORDER,
                                                    visible=False, show_label=False)
                        src_title = _reg(gr.Markdown(f"#### {t(mode0, 'sources_title')}",
                                                     elem_classes=["wh-panel-title"]), value="sources_title")
                        sources_md = gr.Markdown(f"_{t(mode0, 'sources_none')}_", elem_classes=["wh-frame"])

            # ---------------------------------------------------------- calculator tab
            with gr.Tab(t(mode0, "tab_calc")) as calc_tab:
                _reg(calc_tab, label="tab_calc")
                with gr.Row(equal_height=True):
                    intro = _reg(gr.Markdown(t(mode0, "calc_intro")), value="calc_intro")
                    swap_btn = _reg(gr.Button(t(mode0, "swap"), variant="secondary", size="sm", scale=0,
                                              min_width=220), value="swap")
                with gr.Row(equal_height=False):
                    with gr.Column(elem_classes=["wh-frame"]):
                        att_title = _reg(gr.Markdown(f"#### {t(mode0, 'attacker')}", elem_classes=["wh-panel-title"]),
                                         value="attacker")
                        att_fac = _reg(gr.Dropdown(_faction_choices(mode0), value=t(mode0, "all_factions"),
                                                   label=t(mode0, "faction_filter")), label="faction_filter")
                        att_unit = _reg(gr.Dropdown(L.unit_choices(None, t(mode0, "all_factions")), value=None,
                                                    label=t(mode0, "unit"), filterable=True), label="unit")
                        att_models = _reg(gr.Number(None, label=t(mode0, "models"), precision=0), label="models")
                        att_leader = _reg(gr.Dropdown([t(mode0, "no_leader")], value=t(mode0, "no_leader"),
                                                      label=t(mode0, "leader")), label="leader")
                        phase = _reg(gr.Radio(["Shooting", "Fight"], value="Shooting", label=t(mode0, "phase")),
                                     label="phase")
                        # Editable counts (free-form, not capped by wargear rules); weapon + default columns read-only
                        weapons = _reg(gr.Dataframe(headers=L.WEAPON_HEADERS, datatype=["number", "str", "number"],
                                                    static_columns=[1, 2], interactive=True, value=None,
                                                    label=t(mode0, "weapons"), show_row_numbers=False,
                                                    column_widths=["18%", "57%", "25%"]),
                                       label="weapons")
                        lead_weapons = _reg(gr.Dataframe(headers=L.WEAPON_HEADERS,
                                                         datatype=["number", "str", "number"],
                                                         static_columns=[1, 2], interactive=True, value=None,
                                                         label=t(mode0, "leader_weapons"), show_row_numbers=False,
                                                         column_widths=["18%", "57%", "25%"], visible=False),
                                            label="leader_weapons")
                        loadout_md = gr.Markdown("", elem_classes=["wh-warning"], visible=False)
                        with gr.Accordion(t(mode0, "wargear_title"), open=False) as wargear_acc:
                            _reg(wargear_acc, label="wargear_title")
                            wargear_md = gr.Markdown("")
                        extra = gr.State("")      # former free-text weapons box; the count table replaces it
                    with gr.Column(elem_classes=["wh-frame"]):
                        tgt_title = _reg(gr.Markdown(f"#### {t(mode0, 'target')}", elem_classes=["wh-panel-title"]),
                                         value="target")
                        tgt_fac = _reg(gr.Dropdown(_faction_choices(mode0), value=t(mode0, "all_factions"),
                                                   label=t(mode0, "faction_filter")), label="faction_filter")
                        tgt_unit = _reg(gr.Dropdown(L.unit_choices(None, t(mode0, "all_factions")), value=None,
                                                    label=t(mode0, "unit"), filterable=True), label="unit")
                        tgt_models = _reg(gr.Number(None, label=t(mode0, "models"), precision=0), label="models")
                        leader = _reg(gr.Dropdown([t(mode0, "no_leader")], value=t(mode0, "no_leader"),
                                                  label=t(mode0, "leader")), label="leader")
                        sit_title = _reg(gr.Markdown(f"#### {t(mode0, 'situation')}", elem_classes=["wh-panel-title"]),
                                         value="situation")
                        with gr.Row():
                            charged = _reg(gr.Checkbox(label=t(mode0, "charged")), label="charged")
                            stationary = _reg(gr.Checkbox(label=t(mode0, "stationary")), label="stationary")
                            cover = _reg(gr.Checkbox(label=t(mode0, "cover")), label="cover")
                        with gr.Row():
                            objective = _reg(gr.Checkbox(label=t(mode0, "objective")), label="objective")
                            indirect = _reg(gr.Checkbox(label=t(mode0, "indirect")), label="indirect")
                            distance = _reg(gr.Number(None, label=t(mode0, "distance"), precision=0,
                                                      info="leave empty or 0 if not known"), label="distance")
                with gr.Accordion(t(mode0, "advanced"), open=False) as adv:
                    _reg(adv, label="advanced")
                    with gr.Row():
                        hit_mod = gr.Number(0, label="Hit roll modifier", precision=0)
                        wound_mod = gr.Number(0, label="Wound roll modifier", precision=0)
                        save_mod = gr.Number(0, label="Target save modifier", precision=0)
                        ap_mod = gr.Number(0, label="AP change (-1 = improve by 1)", precision=0)
                    with gr.Row():
                        damage_mod = gr.Number(0, label="Damage change", precision=0)
                        attacks_mod = gr.Number(0, label="Attacks change (per weapon)", precision=0)
                        strength_mod = gr.Number(0, label="Strength change", precision=0)
                        target_fnp = gr.Number(None, label="Target Feel No Pain (e.g. 5)", precision=0)
                    with gr.Row():
                        reroll_hits = gr.Dropdown(["none", "ones", "failed"], value="none", label="Re-roll hits")
                        reroll_wounds = gr.Dropdown(["none", "ones", "failed"], value="none", label="Re-roll wounds")
                        crit_on = gr.Dropdown([6, 5, 4], value=6, label="Critical hits on")
                calc_btn = _reg(gr.Button(t(mode0, "calculate"), variant="primary"), value="calculate")

                with gr.Row(equal_height=False):
                    with gr.Column(scale=3):
                        res_md = gr.Markdown("", elem_classes=["wh-calc-summary", "wh-frame"])
                        res_plot = _reg(gr.BarPlot(x="Models destroyed", y="Chance (%)", height=260, visible=False,
                                                   sort=L.CASUALTY_ORDER,
                                                   label=t(mode0, "dist_title")), label="dist_title")
                        res_table = _reg(gr.Dataframe(visible=False, label=t(mode0, "per_weapon_title"),
                                                      interactive=False), label="per_weapon_title")
                    with gr.Column(scale=2):
                        abil_md = gr.Markdown("", elem_classes=["wh-frame"])
                        use_abil = _reg(gr.CheckboxGroup([], label=t(mode0, "abilities_use"), visible=False),
                                        label="abilities_use")
                        ignore_abil = _reg(gr.CheckboxGroup([], label=t(mode0, "abilities_ignore"), visible=False),
                                           label="abilities_ignore")
                        recalc_btn = _reg(gr.Button(t(mode0, "recalculate"), visible=False), value="recalculate")
                with gr.Accordion(t(mode0, "full_report"), open=False) as rep_acc:
                    _reg(rep_acc, label="full_report")
                    report = gr.Code(language=None, label=None, interactive=False)

        # ---------------------------------------------------------- events: page + mode
        def on_mode(m, model):
            m = m if m in MODES else TERMINAL
            info = L.status(model or CHAT_MODEL)
            warn = L.warnings_markdown(m, info)
            return [m, _header_html(m, info), L.status_markdown(m, info),
                    gr.update(value=warn, visible=bool(warn))] + _relabel(m)

        def on_load(m, model):
            models = L.chat_models(CHAT_MODEL)
            chosen = model if model in models else models[0]
            # _relabel also returns an update for the model dropdown's label; add the choices to that one
            out = on_mode(m, chosen)
            idx = 4 + [c for c, _ in _LABELS].index(model_dd)
            out[idx] = gr.update(choices=models, value=chosen,
                                 label=t(out[0], "model_label"), info=t(out[0], "model_info"))
            return out

        def on_model(m, model):
            return L.status_markdown(m if m in MODES else TERMINAL, L.status(model or CHAT_MODEL))

        label_targets = [c for c, _ in _LABELS]
        demo.load(on_load, inputs=[mode, model_dd], outputs=[mode, header, status_md, warnings_md] + label_targets,
                  js=theme.SAVED_MODE_JS)
        mode.change(on_mode, inputs=[mode, model_dd], outputs=[mode, header, status_md, warnings_md] + label_targets,
                    js=theme.MODE_JS)
        model_dd.change(on_model, [mode, model_dd], [status_md])

        # ---------------------------------------------------------- events: chat
        chat_outputs = [chatbot, ask_box, chat_calc_md, chat_calc_plot, sources_md, status_md, bot_state]
        chat_inputs = [ask_box, chatbot, careful, mode, model_dd, bot_state]
        ask_btn.click(_chat_respond, chat_inputs, chat_outputs, concurrency_limit=1)
        ask_box.submit(_chat_respond, chat_inputs, chat_outputs, concurrency_limit=1)
        new_btn.click(_new_chat, [mode], [chatbot, bot_state, chat_calc_md, chat_calc_plot, sources_md])

        # ---------------------------------------------------------- events: calculator
        # Factions and units react to the user's own changes (.input) so the swap button can set both sides at
        # once without these handlers resetting what it set. Model counts / leaders still use .change, so any
        # update (typed, swapped or snapped) refreshes the weapon tables.
        att_side = [att_models, weapons, att_leader, lead_weapons, wargear_md]
        att_fac.input(_att_faction, [att_fac, att_unit, phase, mode], [att_unit] + att_side)
        tgt_fac.input(_tgt_faction, [tgt_fac, tgt_unit, mode], [tgt_unit, tgt_models, leader])
        att_unit.input(lambda u, p, m: _attacker_changed(u, p, m), [att_unit, phase, mode], att_side)
        att_leader.change(_leader_changed, [att_unit, att_leader, phase], [lead_weapons])
        phase.change(_attacker_resized, [att_unit, phase, att_models], [weapons])
        phase.change(_leader_changed, [att_unit, att_leader, phase], [lead_weapons])
        att_models.change(_attacker_resized, [att_unit, phase, att_models], [weapons])
        tgt_unit.input(lambda u, m: _target_changed(u, m), [tgt_unit, mode], [tgt_models, leader])
        for unit_dd, models_nb in ((att_unit, att_models), (tgt_unit, tgt_models)):
            models_nb.blur(_clamp, [unit_dd, models_nb], [models_nb])
            models_nb.submit(_clamp, [unit_dd, models_nb], [models_nb])
        check_inputs = [att_unit, phase, att_models, weapons, att_leader, lead_weapons, mode]
        for comp in (weapons, lead_weapons):
            comp.change(_loadout_check, check_inputs, [loadout_md])
        swap_btn.click(_swap, [att_fac, att_unit, att_models, att_leader, tgt_fac, tgt_unit, tgt_models, leader,
                               phase, mode],
                       [att_fac, att_unit] + att_side + [tgt_fac, tgt_unit, tgt_models, leader,
                                                         use_abil, ignore_abil, recalc_btn])

        form = [att_unit, att_models, weapons, extra, tgt_unit, tgt_models, leader, phase,
                charged, stationary, cover, objective, indirect, distance,
                hit_mod, wound_mod, save_mod, ap_mod, damage_mod, attacks_mod, strength_mod,
                reroll_hits, reroll_wounds, crit_on, target_fnp, use_abil, ignore_abil, att_leader, lead_weapons]
        calc_outputs = [res_md, res_plot, res_table, abil_md, use_abil, ignore_abil, recalc_btn, report]
        calc_btn.click(lambda m, *f: _calculate(m, *f), [mode] + form, calc_outputs)
        recalc_btn.click(lambda m, *f: _calculate(m, *f, keep_abilities=True), [mode] + form, calc_outputs)
    return demo


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="WH40K rules assistant GUI (local only).")
    p.add_argument("--port", type=int, default=7860)
    p.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    p.add_argument("--demo", action="store_true", help="use the invented demo dataset (build it first)")
    a = p.parse_args(argv)
    demo = build()
    demo.queue(default_concurrency_limit=2)
    demo.launch(server_name="127.0.0.1", server_port=a.port, inbrowser=not a.no_browser, share=False,
                theme=theme.THEME, css=theme.css(), head=theme.HEAD, js=theme.LOAD_JS)


if __name__ == "__main__":
    main()
