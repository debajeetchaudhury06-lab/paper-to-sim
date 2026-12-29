"""One server for the website and the API, used when deployed (see Dockerfile).

    /api/...  the same API as in development, where Vite forwards /api to it
    /...      the built frontend
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles

from .main import app as api
from .main import lifespan

SITE_DIR = Path(os.getenv("SITE_DIR", Path(__file__).resolve().parents[2] / "frontend" / "dist"))


class Site(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        # Built files carry a hash in their name and never change; index.html names them, so it must be fresh.
        fixed = path.startswith("assets/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if fixed else "no-cache"
        return response


# A mounted app's own lifespan is not run, so pass it here: it shuts the sweep workers down.
site = FastAPI(title="SpecPhys", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
site.mount("/api", api)
# gzip only the files: compressing /api would hold back the lines a sweep streams as it runs.
site.mount("/", GZipMiddleware(Site(directory=SITE_DIR, html=True), minimum_size=1000))
