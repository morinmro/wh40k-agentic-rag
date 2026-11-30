"""Ask Warhammer 40,000 11th edition rules questions, answered by a local LLM.

    python ask.py "Can a unit shoot after it advanced?"     # one question
    python ask.py                                          # interactive chat (follow-ups keep context)
    python ask.py --demo "How does cover work?"            # the invented demo dataset
    python ask.py -v --think "..."                         # show tool calls / let the model reason first

In interactive mode:  /reset clears the conversation, /quit exits.
"""
import argparse
import sys

import ollama

from wh40k.agent import Assistant, Event
from wh40k.config import CHAT_MODEL, OLLAMA_HOST

DIM, CYAN, RESET = "\033[2m", "\033[36m", "\033[0m"


def make_printer(verbose: bool):
    def on_event(e: Event):
        if e.kind == "tool_call":
            print(f"{CYAN}  > {e.name}({e.text}){RESET}", file=sys.stderr, flush=True)
        elif verbose and e.kind == "tool_result":
            preview = e.text if len(e.text) < 600 else e.text[:600] + " ..."
            print(f"{DIM}{preview}{RESET}", file=sys.stderr, flush=True)
        elif verbose and e.kind == "thinking":
            print(f"{DIM}[thinking] {e.text.strip()}{RESET}", file=sys.stderr, flush=True)
    return on_event


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question", nargs="*", help="question to ask (omit for interactive mode)")
    p.add_argument("-m", "--model", default=CHAT_MODEL, help=f"Ollama chat model (default {CHAT_MODEL})")
    p.add_argument("--think", action="store_true", help="enable the model's reasoning mode (slower, often better)")
    p.add_argument("-v", "--verbose", action="store_true", help="show tool results and reasoning")
    p.add_argument("--demo", action="store_true", help="use the invented demo dataset (python build.py --demo)")
    a = p.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        ollama.Client(host=OLLAMA_HOST).show(a.model)
    except Exception as e:
        sys.exit(f"Cannot reach model '{a.model}' at {OLLAMA_HOST}: {e}\n"
                 f"Start Ollama (`ollama serve`) and pull the model (`ollama pull {a.model}`).")

    bot = Assistant(model=a.model, think=a.think)
    printer = make_printer(a.verbose)

    if a.question:
        print(bot.ask(" ".join(a.question), printer))
        return

    print(f"WH40K rules assistant ({a.model}). Ask a question, /reset to start over, /quit to exit.")
    while True:
        try:
            q = input("\n? ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            continue
        if q in ("/quit", "/exit"):
            break
        if q == "/reset":
            bot.reset()
            print("(conversation cleared)")
            continue
        print("\n" + bot.ask(q, printer))


if __name__ == "__main__":
    main()
