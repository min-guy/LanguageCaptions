# ruff: noqa: BLE001  (probing/IO boundaries must never raise)
"""Glue used by the routes: models listing, selection, download-all."""

from __future__ import annotations

from typing import Any

from app.contracts import HardwareProfile, ModelInfo, ModelsResponse

from .availability import ROLES, choose_defaults, estimate_availability
from .downloads import local_jobs
from .hardware import get_profile
from .registry import Registry, get_registry
from .state import selected_models


def build_models_response(hw: HardwareProfile | None = None, reg: Registry | None = None,
                          ctx: Any = None) -> ModelsResponse:
    """Models list for the UI: registry entries with availability and selection."""
    hw = hw or get_profile()
    reg = reg or get_registry()
    defaults = choose_defaults(hw, reg)
    selected = {**defaults, **selected_models()}
    sel_ids = set(selected.values())
    models: list[ModelInfo] = []
    for item in reg.items.values():
        installed = item.is_installed()
        av = estimate_availability(item.entry, hw, installed=installed, defaults=defaults)
        job = local_jobs().active_job_for(item.id)
        if job is None and ctx is not None:
            job = _queue_job_for(ctx, item.id)
        models.append(ModelInfo(entry=item.entry, availability=av, installed=installed,
                                selected=item.id in sel_ids and item.entry.kind != "asset",
                                downloadJobId=job))
    return ModelsResponse(models=models, hardware=hw)


def _queue_job_for(ctx: Any, model_id: str) -> str | None:
    try:
        for job in ctx.job_repo.list(("queued", "running", "waiting_network"), 200):
            if job.kind == "model.download" and (job.payload or {}).get("modelId") == model_id:
                return str(job.id)
    except Exception:
        return None
    return None


__all__ = ["ROLES", "build_models_response"]
