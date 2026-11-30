"""Put a finished set of files in place together, or leave the previous set alone."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def replace_together(pairs: list[tuple[Path, Path]]) -> None:
    """Replace every destination. If one replace fails, put the previous files back.

    Each pair is (finished file, destination). Destination folders are created
    first. An existing file is copied aside, not moved, so a failed replace
    leaves that file where it was.
    """
    if not pairs:
        return
    for source, _dest in pairs:
        if not source.is_file():
            raise FileNotFoundError(source)
    for _source, dest in pairs:
        dest.parent.mkdir(parents=True, exist_ok=True)
    backups: list[tuple[Path, Path | None]] = []
    try:
        for source, dest in pairs:
            backup = _copy_aside(dest)
            try:
                os.replace(source, dest)
            except Exception:
                _drop_copy(backup)
                raise
            backups.append((dest, backup))
    except Exception:
        for dest, backup in reversed(backups):
            _restore(dest, backup)
        raise
    for _dest, backup in backups:
        _drop_copy(backup)


def _backup_path(dest: Path) -> Path:
    return dest.with_name(f".{dest.name}.calder-prev")


def _copy_aside(dest: Path) -> Path | None:
    if not dest.exists():
        return None
    backup = _backup_path(dest)
    if backup.exists():
        backup.unlink()
    shutil.copy2(dest, backup)
    return backup


def _drop_copy(backup: Path | None) -> None:
    if backup is not None and backup.exists():
        backup.unlink()


def _restore(dest: Path, backup: Path | None) -> None:
    if backup is None:
        if dest.exists():
            dest.unlink()
        return
    if not backup.exists():
        return
    shutil.copy2(backup, dest)
    backup.unlink()
