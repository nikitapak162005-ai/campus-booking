"""Print slides/slides.html to slides/slides.pdf (16:9, 1280x720 px per slide).

    python scripts/build_slides.py
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main(channel: str | None = "msedge") -> None:
    src, out = ROOT / "slides" / "slides.html", ROOT / "slides" / "slides.pdf"
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.goto(src.as_uri())
        page.wait_for_load_state("networkidle")
        page.pdf(path=str(out), width="1280px", height="720px", print_background=True,
                 margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        browser.close()
    print("slides ->", out)


if __name__ == "__main__":
    main(None if "--bundled" in sys.argv else "msedge")
