"""Write docs/protocol.md from the protocol message definitions."""

from pathlib import Path

from live_interpreter.protocol.docs import render_markdown

TARGET = Path(__file__).resolve().parents[1] / "docs" / "protocol.md"

if __name__ == "__main__":
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(render_markdown(), encoding="utf-8")
    print(f"Wrote {TARGET}")
