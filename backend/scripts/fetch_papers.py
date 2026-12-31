"""Download the benchmark PDFs that are missing and have a link. They stay on this computer (git ignores them).

    python -m scripts.fetch_papers
"""

from __future__ import annotations

import sys
import time
import urllib.request

from scripts.eval import BACKEND, ROOT, load_cases

MAX_BYTES = 40 * 1024 * 1024


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SpecPhys benchmark)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(MAX_BYTES + 1)


def main(get=fetch) -> int:
    failed = 0
    for c in load_cases(BACKEND / "eval" / "cases.json", None):
        path = ROOT / c["pdf"]
        if path.exists() or not c.get("url"):
            continue
        try:
            data = get(c["url"])
            if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
                raise ValueError("the link did not give a PDF")
        except (OSError, ValueError) as exc:
            failed += 1
            print(f"{c['id']}: {exc}\n  Download it in the browser: {c['url']}\n  and save it as {c['pdf']}")
            continue
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        print(f"{c['id']}: {len(data) / 1e6:.1f} MB")
        time.sleep(3)  # arXiv asks for a pause between downloads
    print("Done." if not failed else f"{failed} missing.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
