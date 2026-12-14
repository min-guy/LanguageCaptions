"""Settings service: portable user prefs (settings table) vs per-device profile (device_profile)."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from app.contracts import Settings
from app.store.paths import private_dir, write_private
from app.store.repos import DeviceProfileRepo, SettingsRepo

PORTABLE_KEYS = ("helpLang", "targetLangs", "offlineMode")
_DEVICE_EXTRA_KEY = "device_extra:"


def machine_id(data_directory: Path) -> str:
    """Stable per-machine id (hash of /etc/machine-id, else a generated id kept in data dir)."""
    for src in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            raw = src.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if raw:
            return hashlib.sha256(f"lla:{raw}".encode()).hexdigest()[:32]
    f = private_dir(data_directory) / "machine-id"
    if f.exists() and f.read_text(encoding="utf-8").strip():
        return f.read_text(encoding="utf-8").strip()
    mid = uuid.uuid4().hex
    write_private(f, mid)
    return mid


class SettingsService:
    """Reads and writes the settings document, with change listeners."""
    def __init__(self, prefs: SettingsRepo, device: DeviceProfileRepo, data_directory: Path) -> None:
        self.prefs = prefs
        self.device = device
        self.data_directory = data_directory

    @property
    def _extra_key(self) -> str:
        return _DEVICE_EXTRA_KEY + self.device.machine_id

    def _device_defaults(self) -> dict[str, Any]:
        return {
            "modelsDir": str(self.data_directory / "models"),
            "mediaDir": str(self.data_directory / "media"),
        }

    def offline_mode(self) -> bool:
        return bool(self.prefs.get("offlineMode", False))

    def get(self) -> Settings:
        device: dict[str, Any] = {
            **self._device_defaults(),
            **self.prefs.get(self._extra_key, {}),
            "selectedModels": self.device.get_selected_models(),
        }
        return Settings(
            helpLang=self.prefs.get("helpLang", "en"),
            targetLangs=self.prefs.get("targetLangs", []),
            offlineMode=self.offline_mode(),
            user=self.prefs.get("user", {}),
            device=device,  # type: ignore[arg-type]
        )

    def update(self, new: Settings) -> Settings:
        """Merge-patch: provided fields replace; `user` and `device.*` merge shallowly
        (a None value deletes the key). Omitted (None) top-level fields are left untouched."""
        for key in PORTABLE_KEYS:
            value = getattr(new, key)
            if value is not None:
                self.prefs.set(key, value)
        if new.user is not None:
            self.prefs.set("user", _merge(self.prefs.get("user", {}), new.user))
        if new.device is not None:
            dev = new.device.model_dump(exclude_none=False)
            sel = dev.pop("selectedModels", None)
            if sel is not None:
                merged = _merge(self.device.get_selected_models(), sel)
                self.device.set_selected_models({k: str(v) for k, v in merged.items()})
            if dev:
                self.prefs.set(self._extra_key, _merge(self.prefs.get(self._extra_key, {}), dev))
        return self.get()


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = v
    return out
