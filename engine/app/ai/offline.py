"""Offline env setup (A13.2 rule 3) and per-feature readiness (A13.1)."""

from __future__ import annotations

import os
from pathlib import Path

from app.contracts import OfflineAsset, OfflineFeature, OfflineStatus

from .availability import ROLES, choose_defaults
from .hardware import get_profile
from .paths import data_dir, models_dir
from .registry import Registry, get_registry
from .state import offline_mode, selected_models

_OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "DO_NOT_TRACK": "1",
    "ANONYMIZED_TELEMETRY": "False",
}


def setup_offline_env(*, force: bool = True) -> dict[str, str]:
    """Stop libraries from touching the network and point them at local asset folders.

    Returns the variables set. With ``force=False`` values the user already exported are kept.
    """
    env = dict(_OFFLINE_ENV)
    env["LLA_MODELS_DIR"] = str(models_dir())
    env["HF_HOME"] = str(data_dir() / "hf")
    env["HF_HUB_CACHE"] = str(Path(env["HF_HOME"]) / "hub")
    applied: dict[str, str] = {}
    for k, v in env.items():
        if force or k not in os.environ:
            os.environ[k] = v
            applied[k] = v
    return applied


FEATURE_ROLES = {
    "subtitles.whisper": "asr",
    "subtitles.translation": "mt",
    "explain.llm": "llm",
    "ocr.hardsubs": "ocr",
}
#: Always work offline (A13.1): nothing to install.
ALWAYS_OFFLINE = ("player.local", "srs.review", "vocabulary", "mining")


def _role_choice(role: str, reg: Registry) -> str | None:
    hw = get_profile()
    sel = selected_models().get(role)
    if sel and reg.get(sel):
        return sel
    return choose_defaults(hw, reg).get(role)


def build_offline_status(reg: Registry | None = None) -> OfflineStatus:
    """Which features work offline right now and which downloads each one is missing."""
    reg = reg or get_registry()
    assets = [
        OfflineAsset(id=i.id, kind=i.entry.kind, installed=i.is_installed(),
                     sizeGb=i.total_gb or None)
        for i in reg.items.values()
    ]
    features = [OfflineFeature(feature=f, available=True) for f in ALWAYS_OFFLINE]

    for feature, role in FEATURE_ROLES.items():
        mid = _role_choice(role, reg)
        item = reg.get(mid) if mid else None
        missing = [mid] if mid and item and not item.is_installed() else []
        features.append(OfflineFeature(feature=feature, available=bool(item) and not missing,
                                       missingAssets=missing or None))

    # per-language packs/dictionaries: asset entries tied to exactly one language
    per_lang: dict[str, list[str]] = {}
    shared: list[str] = []
    for i in reg.by_kind("asset"):
        (per_lang.setdefault(i.entry.langs[0], []) if len(i.entry.langs) == 1 else shared).append(
            i.id)
    installed = {i.id for i in reg.items.values() if i.is_installed()}
    for lang in sorted(per_lang):
        miss = [a for a in per_lang[lang] if a not in installed]
        features.append(OfflineFeature(feature=f"language.{lang}", available=not miss,
                                       missingAssets=miss or None))
    if shared:
        miss = [a for a in shared if a not in installed]
        features.append(OfflineFeature(feature="assets.shared", available=not miss,
                                       missingAssets=miss or None))
    return OfflineStatus(offlineMode=offline_mode(), assets=assets, features=features,
                         fullyOffline=all(f.available for f in features))


def download_all_targets(reg: Registry | None = None) -> list[str]:
    """Ids installed by "Download everything for offline": every asset plus the profile defaults and
    the user's selections for each role (not the whole zoo, which would be >100 GB)."""
    from .availability import base_availability

    reg = reg or get_registry()
    hw = get_profile()
    ids = [i.id for i in reg.by_kind("asset")]
    wanted = choose_defaults(hw, reg)
    wanted.update({r: m for r, m in selected_models().items() if r in ROLES})
    ids += [m for m in wanted.values() if reg.get(m)]
    out: list[str] = []
    for mid in dict.fromkeys(ids):
        item = reg.items[mid]
        if item.is_installed() or not item.files:
            continue
        if base_availability(item.entry, hw, installed=False).status == "unavailable":
            continue
        out.append(mid)
    return out
