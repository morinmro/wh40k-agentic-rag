"""Check that Ollama is running and the configured models can chat, embed and call tools.

    python scripts/check_ollama.py
"""
import sys
from pathlib import Path

import ollama

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wh40k.config import CHAT_MODEL, EMBED_MODEL  # noqa: E402

# --- 1. Basic chat ---
response = ollama.chat(
    model=CHAT_MODEL,
    messages=[{"role": "user", "content": "Reply with the single word: ready"}],
)
print("CHAT:", response.message.content)

# --- 2. Embeddings ---
emb = ollama.embed(model=EMBED_MODEL, input="Engagement range is measured in inches.")
vector = emb.embeddings[0]
print("EMBEDDING: length =", len(vector))

# --- 3. Tool calling ---
def get_unit_toughness(unit_name: str) -> int:
    """Look up the Toughness characteristic of a unit.

    Args:
        unit_name: The name of the unit to look up.
    """
    return 4

response = ollama.chat(
    model=CHAT_MODEL,
    messages=[{"role": "user", "content": "What is the Toughness of Intercessors? Use the tool."}],
    tools=[get_unit_toughness],
)
print("TOOL CALLS:", response.message.tool_calls)