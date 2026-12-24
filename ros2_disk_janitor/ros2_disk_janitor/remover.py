# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import stat
from typing import Sequence

from .monitor import watch_root
from .selector import Candidate


@dataclass(frozen=True)
class PurgeReport:
    candidates: int
    estimated_bytes: int
    dry_run: bool = True
    deleted: int = 0
    failed: int = 0
    freed_bytes: int = 0
    errors: tuple[str, ...] = ()

    def to_json(self) -> str:
        data = asdict(self)
        if not self.errors:
            del data["errors"]
        return json.dumps(data, separators=(",", ":"))


def preview(selected: Sequence[Candidate]) -> PurgeReport:
    """Summarize the already limited selection without touching the filesystem."""
    return PurgeReport(candidates=len(selected),
                       estimated_bytes=sum(item.size_bytes for item in selected))


@contextmanager
def checked_parent(item: Candidate, roots: Sequence[Path]):
    """Verify the scanned file and keep its directory open through unlink."""
    path = item.path
    if '..' in path.parts or not any(root in path.parents for root in roots):
        raise ValueError('outside watch directories')
    root = next(root for root in path.parents if root in roots)
    watch_root(root)
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_PATH
    fd = os.open('/', flags)
    try:
        for part in path.parent.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(current.st_mode) or Candidate.snapshot(path, current) != item:
            raise ValueError('file changed since scan')
        yield fd
    finally:
        os.close(fd)


def remove_one(item: Candidate, roots: Sequence[Path]) -> None:
    with checked_parent(item, roots) as fd:
        os.unlink(item.path.name, dir_fd=fd)


def remove_selected(selected: Sequence[Candidate], roots: Sequence[Path]) -> PurgeReport:
    """Process the limited snapshot once, without replacing failed candidates."""
    deleted = freed = failed = 0
    errors = []
    for item in selected:
        try:
            remove_one(item, roots)
        except (OSError, ValueError) as exc:
            failed += 1
            if len(errors) < 5:
                errors.append(f'{item.path}: {exc}')
        else:
            deleted += 1
            freed += item.size_bytes
    return PurgeReport(candidates=len(selected), dry_run=False,
                       estimated_bytes=sum(item.size_bytes for item in selected),
                       deleted=deleted, failed=failed, freed_bytes=freed, errors=tuple(errors))
