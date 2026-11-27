import ollama

CHAT_MODEL = "qwen3.5:9b"
EMBED_MODEL = "nomic-embed-text"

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