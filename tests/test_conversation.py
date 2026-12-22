"""Checks that long conversations and big lookups don't cut answers off (no language model or game data needed).

A stand-in for Ollama counts tokens and enforces the context window the way the real one does: a reply that
doesn't fit ends mid-sentence with done_reason "length".

Run:  python -m pytest tests/test_conversation.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import ollama
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wh40k import agent  # noqa: E402

CHARS_PER_TOKEN = 3.0
SHEET = "Weapon | 48 | D6+3 | 4+ | 10 | -1 | 3\n" * 200      # longer than MAX_TOOL_CHARS, so it gets truncated


class FakeOllama:
    """Plays a script: each step is a list of tool calls to make, or the text to answer with."""

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def chat(self, messages, tools=None, think=False, options=None, stream=False, **_):
        size = sum(len(m["content"] or "") + (len(str(m["tool_calls"])) if m.get("tool_calls") else 0)
                   for m in messages)
        prompt = int(size / CHARS_PER_TOKEN) + (1800 if tools else 0)
        room = options["num_ctx"] - prompt
        assert room > 0, "the prompt alone overflows the context window"
        self.calls.append(SimpleNamespace(prompt=prompt, tools=bool(tools), think=think,
                                          messages=[(m["role"], m["content"]) for m in messages]))
        step = self.script.pop(0)
        if isinstance(step, list) and not tools:
            step = "Answer from what was gathered."      # no tools offered: the model has to answer
        if isinstance(step, list):
            calls = [ollama.Message.ToolCall(function=ollama.Message.ToolCall.Function(
                name="lookup", arguments={"name": n})) for n in step]
            text, reason = "", "stop"
        else:
            calls, text, reason = None, step, "stop"
            if len(step) / CHARS_PER_TOKEN > room:
                text, reason = step[:int(room * CHARS_PER_TOKEN)], "length"
        message = ollama.Message(role="assistant", content=text, tool_calls=calls)
        response = SimpleNamespace(message=message, done_reason=reason, prompt_eval_count=prompt)
        return iter([response]) if stream else response


@pytest.fixture
def make_bot(monkeypatch):
    monkeypatch.setattr(agent.stats, "units_mentioned", lambda q: [])
    monkeypatch.setattr(agent.stats, "detachments_mentioned", lambda q: [])
    monkeypatch.setattr(agent.rules, "definitions_for", lambda *a: "")
    monkeypatch.setattr(agent, "NUM_CTX", 16384)
    monkeypatch.setitem(agent.TOOLS, "lookup", lambda name: f"SHEET {name}\n{SHEET}")

    def make(script, **kwargs):
        bot = agent.Assistant(prefetch=0, **kwargs)
        bot.client = FakeOllama(script)
        return bot
    return make


def test_many_questions_in_one_conversation(make_bot):
    """The reported bug: every answer after the first few was cut off, because old lookups were never dropped."""
    answer = "The profile is as follows. " * 40 + "END"
    bot = make_bot([step for _ in range(12) for step in (["Tank", "Squad"], answer)])
    for i in range(12):
        assert bot.ask(f"Question {i}?").endswith("END"), i
        assert not bot.incomplete
    last = bot.client.calls[-1].messages
    text = "\n".join(c or "" for _, c in last)
    assert text.count("SHEET Tank") == 1                        # only this question's lookup...
    assert "Question 10?" in text and "Question 11?" in text    # ...but earlier questions are remembered
    assert "Lookup results from earlier questions are no longer shown" in text
    assert max(c.prompt for c in bot.client.calls) < 16384 - agent.ANSWER_ROOM


def test_first_question_has_no_history_note(make_bot):
    bot = make_bot(["Yes."])
    assert bot.ask("Can a unit shoot after it advanced?") == "Yes."
    assert "earlier questions" not in bot.client.calls[0].messages[-1][1]


def test_long_history_keeps_the_newest_questions(make_bot):
    bot = make_bot(["x" * 3000] * 9)
    for i in range(9):
        bot.ask(f"Question {i}?")
    users = [c for r, c in bot.client.calls[-1].messages if r == "user"]
    assert "Question 0?" not in users and "Question 7?" in users
    assert users[-1].startswith("Question 8?")


def test_lookups_stop_while_there_is_room_to_answer(make_bot):
    bot = make_bot([["A", "B"], ["C", "D"], ["E", "F"], "Never needed."])
    events = []
    answer = bot.ask("Compare everything", events.append)
    assert answer == "Answer from what was gathered." and not bot.incomplete
    assert not bot.client.calls[-1].tools
    assert bot.client.calls[-1].prompt <= 16384 - agent.ANSWER_ROOM
    assert sum(e.kind == "tool_result" for e in events) == 4


def test_cut_off_answer_is_retried(make_bot):
    bot = make_bot([["A", "B", "C"], "x" * 30000, "The full answer."])
    events = []
    assert bot.ask("Compare them", events.append) == "The full answer."
    assert not bot.incomplete
    assert [e.kind for e in events][-3:] == ["tool_call", "answer_delta", "answer"]
    assert "draft_clear" in [e.kind for e in events]            # the partial text is taken off the screen
    assert bot.client.calls[-1].prompt < bot.client.calls[-2].prompt


def test_answer_cut_off_twice_says_so(make_bot):
    for stream in (True, False):
        bot = make_bot(["x" * 60000, "y" * 60000], stream=stream)
        answer = bot.ask("Describe every unit")
        assert bot.incomplete and answer.startswith("yyy") and answer.endswith(agent.INCOMPLETE_NOTE)
    bot.client.script = ["Fine."]
    assert bot.ask("And now?") == "Fine." and not bot.incomplete


def test_retry_turns_reasoning_off(make_bot):
    bot = make_bot(["x" * 60000, "Done."], think=True)
    assert bot.ask("Think hard") == "Done."
    assert [c.think for c in bot.client.calls] == [True, False]
    bot.client.script = ["Again."]
    bot.ask("Next")
    assert bot.client.calls[-1].think                           # only for the retry


def test_small_window_still_gets_a_lookup(make_bot, monkeypatch):
    monkeypatch.setattr(agent, "NUM_CTX", 8192)
    monkeypatch.setattr(agent, "ANSWER_ROOM", 8192 // 7)
    bot = make_bot([["Tank"], "Short answer."])
    assert bot.ask("What is its profile?") == "Short answer."
    assert bot.client.calls[0].tools and any("SHEET Tank" in (c or "") for _, c in bot.client.calls[-1].messages)


def test_calculator_figures_carried_to_the_follow_up(make_bot):
    bot = make_bot(["Two die."] + ["More die."] * 3)     # asked again for the calculator, see test_what_if...
    bot.ask("First")
    bot._last_calc = "RESULT: on average 2.20 of 5 models destroyed"
    bot.ask("What if they were not in cover?")
    assert "<previous_calculation>\nRESULT: on average 2.20" in bot.client.calls[1].messages[-1][1]


def test_follow_up_is_told_which_unit_was_discussed(make_bot, monkeypatch):
    """Seen with the real model: "What is that unit's Toughness?" was answered with "which unit?"."""
    monkeypatch.setattr(agent.stats, "units_mentioned",
                        lambda q: [(n, ["Orks"]) for n in ("Warboss", "Boyz") if n in q])
    bot = make_bot([])
    prompts = []
    for q in ("How strong is a Warboss?", "What is that unit's Toughness?", "And for Boyz?", "Can it advance?"):
        bot.client = FakeOllama([["Sheet"], "An answer."])
        bot.ask(q)
        prompts.append(bot.client.calls[0].messages[-1][1])
    assert "units_discussed_before" not in prompts[0] and "units_discussed_before" not in prompts[2]
    assert "<units_discussed_before>Warboss (Orks)." in prompts[1]
    assert "<units_discussed_before>Boyz (Orks)." in prompts[3]
    bot.reset()
    bot.client.script = ["e"]
    bot.ask("Can it advance?")
    assert "units_discussed_before" not in bot.client.calls[-1].messages[-1][1]


def test_facts_must_be_looked_up(make_bot):
    """Seen in the benchmark: "costs 85 points" (it is 150), answered without any lookup."""
    question = "How many points does that squad cost?"
    bot = make_bot(["It costs 85 points.", ["Squad"], "It costs 150 points."])
    events = []
    assert bot.ask(question, events.append) == "It costs 150 points."
    assert "draft_clear" in [e.kind for e in events]            # the made-up figure is taken off the screen
    first, *_, last = bot.client.calls
    assert not any("answer_format" in (c or "") for _, c in first.messages)     # must not discourage the lookup
    assert last.messages[-1][0] == "tool" and last.messages[-1][1].endswith("</answer_format>")
    bot = make_bot([["Rule"], "Because of the rule."])
    bot.ask("Why does cover help?")
    assert not any("answer_format" in (c or "") for _, c in bot.client.calls[-1].messages)


def test_a_model_that_never_looks_up_still_answers(make_bot):
    bot = make_bot(["85 points."] * 3)
    assert bot.ask("How many points does that squad cost?") == "85 points."


def test_what_if_reruns_the_calculator(make_bot, monkeypatch):
    """Seen in the benchmark: "What if they were in cover?" repeated the old result."""
    monkeypatch.setitem(agent.TOOLS, "calculate_attack", lambda **k: "ATTACK CALCULATION\nRESULT: on average 1.47 of 5")
    call = [ollama.Message.ToolCall(function=ollama.Message.ToolCall.Function(name="calculate_attack", arguments={}))]
    bot = make_bot(["First result."])
    bot.ask("First")
    bot._last_calc = "RESULT: on average 2.20 of 5"
    replies = iter([("Still 2.2.", None), ("", call), ("Now 1.5.", None)])

    def chat(**kwargs):
        text, calls = next(replies)
        return iter([SimpleNamespace(message=ollama.Message(role="assistant", content=text, tool_calls=calls),
                                     done_reason="stop", prompt_eval_count=3000)])
    bot.client = SimpleNamespace(chat=chat)
    answer = bot.ask("What if they were in cover?")
    assert answer.startswith("Now 1.5.") and "RESULT: on average 1.47" in answer


def test_breakdown_is_added_to_the_answer(make_bot, monkeypatch):
    report = "ATTACK CALCULATION\nRESULT: on average 1.47 of 5"

    def calculate(**_):
        agent._LAST_ANALYSIS.value = {"report": report, "headline": "1.5 die.", "breakdown": agent.combat.BREAKDOWN_TITLE + "\n- Hits on 5+."}
        return report
    monkeypatch.setitem(agent.TOOLS, "calculate_attack", calculate)
    call = [ollama.Message.ToolCall(function=ollama.Message.ToolCall.Function(name="calculate_attack", arguments={}))]
    replies, seen = iter([("", call), ("1.5 die.", None), ("Because of cover.", None)]), []

    def chat(messages, **kwargs):
        seen.append([m["content"] for m in messages])
        text, calls = next(replies)
        return iter([SimpleNamespace(message=ollama.Message(role="assistant", content=text, tool_calls=calls),
                                     done_reason="stop", prompt_eval_count=3000)])
    bot = make_bot([])
    bot.client = SimpleNamespace(chat=chat)
    head, calc = bot.ask("First").split("\n---\nCalculator output (exact figures):\n")
    assert head.startswith("1.5 die.") and "Hits on 5+." in head and "answer_format" not in head
    assert "RESULT" in calc
    follow_up = bot.ask("Why so few?")
    assert "Hits on 5+." in seen[-1][-1] and "Hits on 5+." not in follow_up


def test_new_conversation_forgets_everything(make_bot):
    bot = make_bot(["One.", "Two."])
    bot.ask("First")
    bot.reset()
    bot.ask("Second")
    assert [r for r, _ in bot.client.calls[-1].messages] == ["system", "user"]
