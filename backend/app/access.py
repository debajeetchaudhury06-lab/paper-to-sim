"""Who may spend the Claude API key.

Only /extract and /ask call Claude. On a public server they need an access code; demos, sliders,
sweeps and checks stay open. Without ACCESS_CODE (a local run) nothing is locked.
"""

from __future__ import annotations

import hmac
import os
import threading
import time
from typing import Optional

from fastapi import Header, HTTPException

WRONG_CODE_DELAY_S = 0.5


def access_code() -> Optional[str]:
    code = os.getenv("ACCESS_CODE", "").strip()
    if code:
        return code
    if os.getenv("K_SERVICE"):  # set by Cloud Run: never leave the key open there by mistake
        raise HTTPException(status_code=503, detail="Reading papers is switched off: the server has no access code set.")
    return None


def is_allowed(given: Optional[str]) -> bool:
    code = access_code()
    if code is None:
        return True
    # compare_digest takes the same time however many characters match
    return bool(given) and hmac.compare_digest(given.strip().encode(), code.encode())


class DailyLimit:
    """Calls per UTC day. Kept in memory, so it starts again when the server restarts or wakes up:
    a brake on heavy use, not a spending guarantee. The hard cap is the limit in the Claude Console."""

    def __init__(self, env: str, what: str):
        self.env, self.what = env, what
        self._lock = threading.Lock()
        self._day, self._used = "", 0

    def take(self) -> None:
        limit = int(os.getenv(self.env, "0") or 0)
        if limit <= 0:
            return
        with self._lock:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            if today != self._day:
                self._day, self._used = today, 0
            if self._used >= limit:
                raise HTTPException(
                    status_code=429, detail=f"Today's limit of {limit} {self.what} is used up. It resets at midnight UTC."
                )
            self._used += 1


papers = DailyLimit("DAILY_PAPERS", "papers")
questions = DailyLimit("DAILY_QUESTIONS", "questions")


def _guard(limit: DailyLimit):
    def check(x_access_code: Optional[str] = Header(default=None)) -> None:
        if not is_allowed(x_access_code):
            time.sleep(WRONG_CODE_DELAY_S)
            raise HTTPException(status_code=401, detail="This needs the access code.")
        limit.take()

    return check


paper_guard = _guard(papers)
question_guard = _guard(questions)
