"""Filesystem layout, atomic photo writes, and collision policy."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
from pathlib import Path

from .subject_parser import ParsedSubject

_BAD_FS_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_basename(name: str) -> str:
    name = name.strip().replace("\\", "_").replace("/", "_")
    name = _BAD_FS_CHARS.sub("_", name)
    # Strip leading dots so a hostile filename can't produce '..' or hidden-file
    # prefixes after our regex pass.
    name = name.lstrip(".")
    return name or "photo"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def target_path(base: Path, parsed: ParsedSubject, original_name: str) -> Path:
    """Compute the canonical target path. Does not check for collisions."""
    safe = _safe_basename(original_name)
    filename = f"{parsed.time_prefix}_{parsed.camera_slug}_{safe}"
    return base / parsed.date_bucket / filename


def save_photo(base: Path, parsed: ParsedSubject, original_name: str, data: bytes) -> Path:
    """Save bytes to the canonical path. Collision policy:
      - existing file with identical SHA-256  -> skip, return existing path
      - existing file with different content  -> append -<short-uid> to basename
    Writes are atomic (tmp + os.replace).
    """
    target = target_path(base, parsed, original_name)
    target.parent.mkdir(parents=True, exist_ok=True)

    final = target
    if final.exists():
        new_digest = hashlib.sha256(data).hexdigest()
        if _sha256(final) == new_digest:
            return final
        suffix = secrets.token_hex(3)
        final = target.with_name(f"{target.stem}-{suffix}{target.suffix}")

    tmp = final.with_suffix(final.suffix + ".tmp")
    with tmp.open("wb") as f:
        f.write(data)
    os.replace(tmp, final)
    return final


def list_photos(base: Path) -> list[Path]:
    """Return every photo under base, sorted by (dir, name) ascending."""
    if not base.exists():
        return []
    exts = {".jpg", ".jpeg", ".png"}
    out = [p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in exts]
    out.sort(key=lambda p: (str(p.parent), p.name))
    return out


def relpath(base: Path, p: Path) -> str:
    return p.relative_to(base).as_posix()


def copy_to_humanactivity(src: Path, fotopasca_base: Path, humanactivity_base: Path) -> Path:
    """Copy src into humanactivity/<YYYYMMDD>/ preserving filename and day bucket."""
    rel = src.relative_to(fotopasca_base)
    dest = humanactivity_base / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return dest
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dest)
    return dest


def write_sidecar(photo: Path, verdict: dict) -> Path:
    """Write a JSON verdict sidecar next to the photo (used in humanactivity dir)."""
    import json
    side = photo.with_suffix(photo.suffix + ".json")
    side.parent.mkdir(parents=True, exist_ok=True)
    tmp = side.with_suffix(side.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(verdict, f, indent=2, sort_keys=True)
    os.replace(tmp, side)
    return side
