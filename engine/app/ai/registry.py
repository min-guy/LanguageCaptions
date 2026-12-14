# ruff: noqa: BLE001  (probing/IO boundaries must never raise)
"""Model/asset registry loader (A4.3).

Reads ``registry.yaml`` and merges optional asset fragments written by other workstreams
(``engine/app/langpacks/*/assets.yaml``, ``data-pipeline/assets.yaml``); missing fragments are fine and
malformed entries are skipped (recorded in ``Registry.errors``) so one bad fragment never breaks the engine.
"""

from __future__ import annotations

import logging
import re
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse

import yaml

from app.contracts import ModelFile, ModelRegistryEntry

from .paths import models_dir

log = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent
REGISTRY_YAML = _HERE / "registry.yaml"
_ENGINE_APP = _HERE.parent
FRAGMENT_GLOBS: list[tuple[Path, str]] = [
    (_ENGINE_APP / "langpacks", "*/assets.yaml"),
    (_ENGINE_APP.parent.parent / "data-pipeline", "assets.yaml"),
]
INSTALLED_MARKER = ".installed"
_OPAQUE_KEYS = {"options"}


@dataclass(frozen=True)
class FileSpec:
    """One file of a model: URL, size, checksum, optional archive kind."""
    name: str
    url: str
    sha256: str | None
    size_gb: float


@dataclass
class RegistryItem:
    """A model registry entry plus its install state on disk."""
    entry: ModelRegistryEntry
    files: list[FileSpec]
    dir: str
    options: dict[str, Any] = field(default_factory=dict)
    extract: str | None = None
    source: str = "registry.yaml"

    @property
    def id(self) -> str:
        return self.entry.id

    @property
    def total_gb(self) -> float:
        return round(sum(f.size_gb for f in self.files), 4)

    def local_dir(self, base: Path | None = None) -> Path:
        return (base or models_dir()) / self.dir

    def local_path(self, name: str | None = None, base: Path | None = None) -> Path:
        """Path of the primary (or named) file; for ``extract`` assets, the extraction folder."""
        d = self.local_dir(base)
        if self.extract or not self.files:
            return d
        return d / (name or self.files[0].name)

    def is_installed(self, base: Path | None = None) -> bool:
        d = self.local_dir(base)
        if self.extract:
            return (d / INSTALLED_MARKER).exists()
        return bool(self.files) and all((d / f.name).is_file() for f in self.files)


@dataclass
class Registry:
    """All known models, from registry.yaml plus fragments."""
    items: dict[str, RegistryItem]
    errors: list[str] = field(default_factory=list)

    def get(self, model_id: str) -> RegistryItem | None:
        return self.items.get(model_id)

    def by_kind(self, kind: str) -> list[RegistryItem]:
        return [i for i in self.items.values() if i.entry.kind == kind]


def _camel(key: str) -> str:
    if "_" not in key:
        return key
    head, *rest = key.split("_")
    return head + "".join(p[:1].upper() + p[1:] for p in rest)


def _camelize(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            _camel(str(k)): (v if _camel(str(k)) in _OPAQUE_KEYS else _camelize(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_camelize(v) for v in obj]
    return obj


def _safe_name(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"unsafe file name {name!r}")
    return str(p)


def _file_spec(raw: dict[str, Any]) -> FileSpec:
    url = str(raw["url"])
    name = raw.get("name") or Path(unquote(urlparse(url).path)).name
    if not name:
        raise ValueError(f"cannot derive a file name from {url!r}")
    sha = raw.get("sha256")
    if sha is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", str(sha)):
        raise ValueError(f"bad sha256 for {name}")
    return FileSpec(_safe_name(str(name)), url, str(sha).lower() if sha else None,
                    float(raw.get("sizeGb") or 0.0))


class SkipEntry(Exception):
    """Entry that is not a downloadable asset (e.g. a Python package shipped with the wheel)."""


#: Keys used by language-pack fragments that are not part of the contract: kept as options.
_FRAGMENT_OPTION_KEYS = ("required", "needs", "installer", "source", "upgrade", "language")


def parse_entry(
    raw_in: dict[str, Any], source: str = "registry.yaml", language: str | None = None
) -> RegistryItem:
    """Validate one raw YAML entry into a RegistryItem."""
    if raw_in.get("kind") in ("python-package", "code"):
        raise SkipEntry(str(raw_in.get("id")))
    raw_in = dict(raw_in)
    frag_opts = {k: raw_in.pop(k) for k in _FRAGMENT_OPTION_KEYS if k in raw_in}
    if "size_mb" in raw_in:
        raw_in["_size_gb"] = float(raw_in.pop("size_mb")) / 1024
    path = raw_in.pop("path", None)
    if path and "dir" not in raw_in:
        raw_in["dir"] = str(path).strip("/")
    if language and "langs" not in raw_in:
        raw_in["langs"] = [language]
    raw = _camelize(raw_in)
    est = raw.pop("SizeGb", None)
    files_raw = raw.pop("files", None)
    if files_raw is None and raw.get("file"):
        files_raw = [raw["file"]]
    files_raw = [{**f, "name": f.get("name") or f.get("path")} if isinstance(f, dict) else f
                 for f in (files_raw or [])]
    files = [_file_spec(f) for f in files_raw]
    if est and files and not any(f.size_gb for f in files):
        files = [FileSpec(f.name, f.url, f.sha256, round(est / len(files), 4)) for f in files]
    dir_name = _safe_name(str(raw.pop("dir", None) or raw["id"]))
    options = {**frag_opts, **(raw.pop("options", None) or {})}
    extract = raw.pop("extract", None)
    if extract not in (None, "zip", "tar.gz"):
        raise ValueError(f"unsupported extract {extract!r}")
    raw.pop("features", None)
    raw.pop("path", None)
    total = round(sum(f.size_gb for f in files), 4)
    raw["file"] = (
        ModelFile(url=files[0].url, sha256=files[0].sha256, sizeGb=total).model_dump()
        if files
        else None
    )
    raw.setdefault("kind", "asset")
    raw.setdefault("backend", "none")
    raw.setdefault("langs", [])
    raw.setdefault("quality", 3)
    raw.setdefault("requires", {"weightsGb": total})
    entry = ModelRegistryEntry.model_validate(raw)
    return RegistryItem(entry, files, dir_name, dict(options), extract, source)


def _entries_of(doc: Any) -> list[dict[str, Any]]:
    if isinstance(doc, list):
        return [d for d in doc if isinstance(d, dict)]
    if isinstance(doc, dict):
        for key in ("assets", "models", "entries"):
            if isinstance(doc.get(key), list):
                return [d for d in doc[key] if isinstance(d, dict)]
    return []


def _load_file(path: Path, reg: Registry) -> None:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        reg.errors.append(f"{path}: {e}")
        log.warning("skipping unreadable registry file %s: %s", path, e)
        return
    language = doc.get("language") if isinstance(doc, dict) else None
    for raw in _entries_of(doc):
        try:
            item = parse_entry(raw, source=str(path), language=language)
        except SkipEntry:
            continue
        except Exception as e:
            reg.errors.append(f"{path}: entry {raw.get('id')!r}: {e}")
            log.warning("skipping invalid registry entry in %s: %s", path, e)
            continue
        if item.id in reg.items:
            reg.errors.append(f"{path}: duplicate id {item.id!r} ignored")
            continue
        reg.items[item.id] = item


def load_registry(*, fragments: bool = True) -> Registry:
    """Read the bundled registry (and fragment files)."""
    reg = Registry(items={})
    _load_file(REGISTRY_YAML, reg)
    if fragments:
        for root, pattern in FRAGMENT_GLOBS:
            if root.is_dir():
                for p in sorted(root.glob(pattern)):
                    _load_file(p, reg)
    return reg


_cache: Registry | None = None


def get_registry(reload: bool = False) -> Registry:
    """Cached registry; reload=True re-reads it from disk."""
    global _cache
    if _cache is None or reload:
        _cache = load_registry()
    return _cache


def get_item(model_id: str) -> RegistryItem | None:
    """Registry item by id, or None."""
    return get_registry().get(model_id)


def asset_path(model_id: str, name: str | None = None) -> Path | None:
    """Local path of an installed asset/model, or None when it is not installed (used by language packs
    and backends to point libraries at local files, A13.2 rule 3)."""
    item = get_item(model_id)
    if item is None or not item.is_installed():
        return None
    return item.local_path(name)


def extract_archive(archive: Path, dest: Path, kind: str) -> None:
    """Unpack a downloaded archive (zip/tar) into the model folder, refusing unsafe paths."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            for m in z.namelist():
                if not (root / m).resolve().is_relative_to(root):
                    raise ValueError(f"unsafe path in archive: {m}")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    (dest / INSTALLED_MARKER).write_text("ok", encoding="utf-8")
    archive.unlink(missing_ok=True)

