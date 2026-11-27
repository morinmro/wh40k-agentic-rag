"""Look and feel. The plain look is Gradio's standard theme; the terminal look is a CSS layer that only applies while
the page body has the `wh-terminal` class, so switching modes is just toggling that class (see MODE_JS)."""
from __future__ import annotations

from pathlib import Path

import gradio as gr

CSS_PATH = Path(__file__).with_name("terminal.css")
STORAGE_KEY = "wh40k-display-mode"

# Plain mode: Gradio's standard look with readable defaults.
THEME = gr.themes.Default(primary_hue="emerald", neutral_hue="slate")

# Terminal fonts (fall back to Consolas/monospace if offline).
HEAD = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Share+Tech+Mono&family=VT323&display=swap" rel="stylesheet">
"""

# Runs once when the page loads: apply the saved mode before anything renders (no flash of the wrong theme).
LOAD_JS = f"""
() => {{
  const mode = localStorage.getItem('{STORAGE_KEY}') || 'Terminal';
  document.body.classList.toggle('wh-terminal', mode === 'Terminal');
  document.body.classList.toggle('wh-plain', mode !== 'Terminal');
}}
"""

# Used on the mode switch: apply + remember the mode, and pass the inputs (mode, model) on to Python unchanged.
# These handlers must return one value per event input.
MODE_JS = f"""
(mode, model) => {{
  document.body.classList.toggle('wh-terminal', mode === 'Terminal');
  document.body.classList.toggle('wh-plain', mode !== 'Terminal');
  localStorage.setItem('{STORAGE_KEY}', mode);
  return [mode, model];
}}
"""

# Used on page load to tell the Python side which mode is saved (inputs: mode, model).
SAVED_MODE_JS = f"(mode, model) => [localStorage.getItem('{STORAGE_KEY}') || 'Terminal', model]"


def css() -> str:
    return CSS_PATH.read_text(encoding="utf-8")
