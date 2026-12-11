"""Render docs/diagrams/*.mmd to PNG with Mermaid in a headless browser.

    pip install playwright && playwright install chromium   (or use an installed Edge/Chrome)
    python scripts/render_diagrams.py
"""

import html
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIAGRAMS = ROOT / "docs" / "diagrams"
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
<style>body{{margin:0;background:#fff;font-family:Arial,sans-serif}} #d{{display:inline-block;padding:16px}}</style>
</head><body><div id="d"><pre class="mermaid">{src}</pre></div>
<script>mermaid.initialize({{startOnLoad:true, theme:'default', securityLevel:'loose',
  themeVariables:{{fontFamily:'Arial', fontSize:'15px'}}, er:{{layoutDirection:'LR'}}}});</script></body></html>"""


def main(channel: str | None = "msedge") -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        for src in sorted(DIAGRAMS.glob("*.mmd")):
            page.set_content(PAGE.format(src=html.escape(src.read_text(encoding="utf-8"))))
            page.wait_for_selector("#d svg", timeout=20000)
            out = src.with_suffix(".png")
            page.locator("#d").screenshot(path=str(out))
            print("rendered", out.relative_to(ROOT))
        browser.close()


if __name__ == "__main__":
    main(None if "--bundled" in sys.argv else "msedge")
