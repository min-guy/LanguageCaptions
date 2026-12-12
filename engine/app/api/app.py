"""FastAPI app factory. Route modules in app/api/routes/<feature>.py are auto-included."""

from __future__ import annotations

import importlib
import pkgutil

from fastapi import APIRouter, FastAPI

from app.api import routes as routes_pkg

API_PREFIX = "/api/v1"


def discover_routers() -> list[tuple[str, APIRouter]]:
    found: list[tuple[str, APIRouter]] = []
    for info in sorted(pkgutil.iter_modules(routes_pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{routes_pkg.__name__}.{info.name}")
        router = getattr(mod, "router", None)
        if isinstance(router, APIRouter):
            found.append((info.name, router))
    return found


def create_app() -> FastAPI:
    app = FastAPI(title="Language Learning Engine", version="0.0.0")
    api = APIRouter(prefix=API_PREFIX)
    for _name, router in discover_routers():
        api.include_router(router)
    app.include_router(api)
    return app
