"""The video library as real folders on disk.

The library root (``$LLA_LIBRARY_DIR``, else ``~/Videos/Language Library``) holds the user's folders.
Every path the API takes is relative to that root and may not leave it. Moving or renaming a video
keeps its media id (so progress, subtitles and words stay attached); only ``media.local_path`` changes.
Videos added with "+" are copied in by a ``library_copy`` job, then processed like any import.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from app.media.library import import_path, is_media_file


class LibraryError(ValueError):
    """A bad library path or a name clash."""


def library_root() -> Path:
    """The library folder, created on first use."""
    env = os.environ.get("LLA_LIBRARY_DIR")
    if env:
        root = Path(env).expanduser()
    else:
        videos = None
        try:  # the localised XDG videos folder ("Videos", "Vidéos"…)
            out = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2, check=False)
            videos = out.stdout.strip() if out.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            pass
        base = Path(videos) if videos and videos != str(Path.home()) else Path.home() / "Videos"
        root = base / "Language Library"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def resolve(rel: str | None) -> Path:
    """Absolute path for a library-relative path; refuses anything outside the root."""
    root = library_root()
    parts = PurePosixPath((rel or "").strip("/")).parts
    if any(p in ("..", "") or p.startswith(".") for p in parts):
        raise LibraryError(f"bad library path: {rel!r}")
    p = root.joinpath(*parts).resolve()
    if p != root and root not in p.parents:
        raise LibraryError(f"outside the library: {rel!r}")
    return p


def rel_of(p: Path) -> str:
    """Path relative to the library root, with forward slashes."""
    return p.resolve().relative_to(library_root()).as_posix()


def _check_name(name: str) -> str:
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or name.startswith("."):
        raise LibraryError(f"bad name: {name!r}")
    return name


def _count(d: Path) -> int:
    try:
        return sum(1 for p in d.rglob("*") if is_media_file(p))
    except OSError:
        return 0


def listing(engine: Any, rel: str | None) -> dict[str, Any]:
    """Folders and videos directly inside a library folder. New files found here are imported."""
    d = resolve(rel)
    if not d.is_dir():
        raise FileNotFoundError(rel or "/")
    folders, files = [], []
    for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if p.name.startswith("."):
            continue
        if p.is_dir():
            folders.append({"name": p.name, "path": rel_of(p), "count": _count(p)})
        elif is_media_file(p):
            files.append(p)
    known = {
        r["local_path"]: r["id"]
        for r in _under(engine, str(d), "id, local_path")
    }
    items = []
    for f in files:
        mid = known.get(str(f))
        if mid is None:  # dropped in from outside the app: import it now
            done = import_path(engine, f)
            mid = done[0][0] if done else None
        items.append({"name": f.name, "path": rel_of(f), "mediaId": mid})
    return {"root": str(library_root()), "path": rel_of(d) if d != library_root() else "",
            "folders": folders, "items": items}


def tree(rel: str | None = None, depth: int = 6) -> list[dict[str, Any]]:
    """Nested folder tree for the sidebar."""
    d = resolve(rel)
    out = []
    for p in sorted((x for x in d.iterdir() if x.is_dir() and not x.name.startswith(".")),
                    key=lambda x: x.name.lower()):
        out.append({"name": p.name, "path": rel_of(p), "count": _count(p),
                    "children": tree(rel_of(p), depth - 1) if depth > 1 else []})
    return out


def make_folder(parent: str | None, name: str) -> str:
    """Create a folder; returns its library path."""
    p = resolve(parent) / _check_name(name)
    if p.exists():
        raise LibraryError(f"{name} already exists")
    p.mkdir(parents=True)
    return rel_of(p)


def move(engine: Any, src: str, dest_folder: str | None = None, new_name: str | None = None) -> str:
    """Move and/or rename a video or folder inside the library; keeps media ids. Returns the new path."""
    s = resolve(src)
    if s == library_root() or not s.exists():
        raise LibraryError(f"no such item: {src!r}")
    folder = resolve(dest_folder) if dest_folder is not None else s.parent
    if not folder.is_dir():
        raise LibraryError(f"no such folder: {dest_folder!r}")
    name = _check_name(new_name) if new_name else s.name
    if s.is_file() and new_name and not Path(name).suffix:
        name += s.suffix  # renaming "Episode 1" keeps ".mp4"
    d = folder / name
    if d == s:
        return rel_of(s)
    if d.exists():
        raise LibraryError(f"{name} already exists there")
    if s.is_dir() and (d == s or s in d.parents):
        raise LibraryError("can't move a folder into itself")
    old = str(s)
    shutil.move(old, d)
    _repoint(engine, old, str(d), is_dir=d.is_dir())
    return rel_of(d)


def _under(engine: Any, folder: str, cols: str) -> list[Any]:
    """Media rows stored under `folder` (paths use the OS separator: backslash on Windows; no LIKE wildcards)."""
    prefix = folder + os.sep
    rows: list[Any] = engine.db.query(f"SELECT {cols} FROM media WHERE substr(local_path, 1, ?) = ?",
                                      (len(prefix), prefix))
    return rows


def _repoint(engine: Any, old: str, new: str, *, is_dir: bool) -> None:
    """Update stored file paths after a move (media rows and their playable-file prefs)."""
    if is_dir:
        rows = _under(engine, old, "id, local_path")
        moves = [(r["id"], new + r["local_path"][len(old):]) for r in rows]
    else:
        rows = engine.db.query("SELECT id FROM media WHERE local_path=?", (old,))
        moves = [(r["id"], new) for r in rows]
    for mid, path in moves:
        engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (path, mid))
        pref = engine.prefs.get(f"playable:{mid}")
        if pref and (pref == old or pref.startswith(old + os.sep)):
            engine.prefs.set(f"playable:{mid}", new + pref[len(old):])
    if not is_dir:  # the file name is the title shown everywhere (player header, cards)
        from app.media.library import parse_title

        title, episode = parse_title(Path(new))
        for mid, _ in moves:
            engine.db.execute("UPDATE media SET title=?, episode=? WHERE id=?", (title, episode, mid))
    if not is_dir:  # sidecar subtitles (<stem>.srt, <stem>.ja.srt…) travel with the video
        o, n = Path(old), Path(new)
        for f in o.parent.glob(glob_escape(o.stem) + ".*"):
            if f.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa") and f.is_file():
                target = n.parent / (n.stem + f.name[len(o.stem):])
                if not target.exists():
                    shutil.move(str(f), target)


def glob_escape(s: str) -> str:
    """Escape glob metacharacters in a file name."""
    return "".join(f"[{c}]" if c in "*?[" else c for c in s)


def unique_dest(folder: Path, name: str) -> Path:
    """`name` in `folder`, suffixed " (2)", " (3)"… if taken."""
    d = folder / name
    n = 2
    while d.exists():
        d = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return d


def copy_in(engine: Any, source: Path, folder_rel: str | None, progress: Any = None, move: bool = False) -> dict[str, Any]:
    """Copy a video (and its sidecar subtitles) into a library folder, then import it. With `move`, the video is
    moved instead (a rename on the same disk; copied then removed across disks)."""
    source = source.expanduser().resolve()
    if not is_media_file(source):
        raise LibraryError(f"not a video or audio file: {source}")
    dest = unique_dest(resolve(folder_rel), source.name)
    if move:
        try:
            source.rename(dest)
        except OSError:  # another disk: copy below, then remove the original
            pass
        else:
            if progress:
                progress(0.95, f"moved {source.name}")
            imported = import_path(engine, dest)
            return {"path": rel_of(dest), "mediaId": imported[0][0] if imported else None,
                    "jobId": imported[0][1] if imported else None}
    total = source.stat().st_size or 1
    done = 0
    tmp = dest.with_name("." + dest.name + ".part")
    with open(source, "rb") as fi, open(tmp, "wb") as fo:
        while chunk := fi.read(8 << 20):
            fo.write(chunk)
            done += len(chunk)
            if progress:
                progress(done / total * 0.95, f"copying {source.name}")
    shutil.copystat(source, tmp)
    tmp.replace(dest)
    if move:
        source.unlink(missing_ok=True)
    for f in source.parent.glob(glob_escape(source.stem) + ".*"):
        if f.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa") and f.is_file():
            t = dest.parent / (dest.stem + f.name[len(source.stem):])
            if not t.exists():
                shutil.copy2(f, t)
    imported = import_path(engine, dest)
    return {"path": rel_of(dest), "mediaId": imported[0][0] if imported else None,
            "jobId": imported[0][1] if imported else None}


def trash(p: Path) -> Path:
    """Move a file or folder to the desktop Trash (freedesktop spec; Windows: Recycle Bin), so a delete can be undone."""
    if os.name == "nt":
        from send2trash import send2trash  # type: ignore[import-untyped,import-not-found,unused-ignore]

        send2trash(str(p))
        return p
    from datetime import datetime
    from urllib.parse import quote

    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Trash"
    (base / "files").mkdir(parents=True, exist_ok=True)
    (base / "info").mkdir(parents=True, exist_ok=True)
    dest = unique_dest(base / "files", p.name)
    (base / "info" / f"{dest.name}.trashinfo").write_text(
        f"[Trash Info]\nPath={quote(str(p.resolve()))}\nDeletionDate={datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}\n",
        encoding="utf-8")
    shutil.move(str(p), dest)
    return dest


def forget_media(engine: Any, media_id: str) -> None:
    """Remove a video from the library database (its subtitles go too; saved cards keep their text)."""
    engine.db.execute("DELETE FROM media WHERE id=?", (media_id,))
    engine.prefs.delete(f"playable:{media_id}")
    from app.media.library import media_dirs

    cache = media_dirs(engine)[1]
    for d in (cache, cache / "thumbs"):  # extracted audio, thumbnails
        for f in d.glob(f"{glob_escape(media_id)}.*"):
            if f.is_file():
                f.unlink(missing_ok=True)


def delete(engine: Any, rel: str) -> int:
    """Move a library video (with its sidecar subtitles) or a whole folder to the Trash and forget its
    media. Returns how many videos were removed."""
    p = resolve(rel)
    if p == library_root():
        raise LibraryError("can't delete the library itself")
    if not p.exists():
        raise LibraryError(f"no such file or folder: {rel}")
    old = str(p)
    if p.is_dir():
        rows = _under(engine, old, "id")
    else:
        rows = engine.db.query("SELECT id FROM media WHERE local_path=?", (old,))
        for f in list(p.parent.glob(glob_escape(p.stem) + ".*")):
            if f != p and f.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa", ".ttml") and f.is_file():
                trash(f)
    trash(p)
    for r in rows:
        forget_media(engine, r["id"])
    return len(rows)
