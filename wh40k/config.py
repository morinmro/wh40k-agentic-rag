"""Central paths and model settings. Override models with env vars WH40K_CHAT_MODEL / WH40K_EMBED_MODEL."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW_RULES = DATA / "raw" / "rules"
RAW_STATS = DATA / "raw" / "stats"
PROCESSED = DATA / "processed"

DB_PATH = PROCESSED / "wh40k.db"
RULES_CHUNKS = PROCESSED / "rules_chunks.json"
RULES_EMBEDDINGS = PROCESSED / "rules_embeddings.npy"

# Rules documents, in priority order: later documents override earlier ones.
RULE_SOURCES = [
    ("Core Rules", RAW_RULES / "warhammer40k_11th_core_rules.pdf"),
    ("Universal Rules Updates v1.1", RAW_RULES / "warhammer40k_11th_core_rules_updates.pdf"),
]

CHAT_MODEL = os.environ.get("WH40K_CHAT_MODEL", "qwen3.5:9b")
EMBED_MODEL = os.environ.get("WH40K_EMBED_MODEL", "nomic-embed-text")
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
# Context window for the chat model; tool results (datasheets, rules) can be long.
NUM_CTX = int(os.environ.get("WH40K_NUM_CTX", "16384"))
