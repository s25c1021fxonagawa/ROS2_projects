# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import stat
import time
from typing import Callable, Sequence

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
    audit_error: str = ''

    def to_json(self) -> str:
        data = asdict(self)
        if not self.errors:
            del data["errors"]
        if not self.audit_error:
            del data["audit_error"]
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
    with _parent_fd(path) as fd:
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(current.st_mode) or Candidate.snapshot(path, current) != item:
            raise ValueError('file changed since scan')
        yield fd


@contextmanager
def _parent_fd(path: Path):
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('invalid absolute path')
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_PATH
    fd = os.open('/', flags)
    try:
        for part in path.parent.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _audit_file(path):
    if not path:
        yield None
        return
    target = Path(path)
    with _parent_fd(target) as parent:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(target.name, flags, 0o600, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('audit log must be a regular file without hard links')
        yield fd
    finally:
        os.close(fd)


def _record(fd, item, epoch):
    entry = {'timestamp': epoch, 'path': str(item.path), 'size_bytes': item.size_bytes}
    line = (json.dumps(entry) + '\n').encode()
    if os.write(fd, line) != len(line):
        raise OSError('incomplete audit record')
    os.fsync(fd)


def remove_one(item: Candidate, roots: Sequence[Path]) -> None:
    with checked_parent(item, roots) as fd:
        os.unlink(item.path.name, dir_fd=fd)


def remove_selected(selected: Sequence[Candidate], roots: Sequence[Path],
                    audit_log_path: str = '', *,
                    on_deleted: Callable[[Path, float], None] | None = None) -> PurgeReport:
    """Stop on audit errors but retain counts for any completed removals."""
    deleted = freed = failed = 0
    errors = []
    audit_error = ''
    try:
        with _audit_file(audit_log_path if selected else '') as fd:
            for item in selected:
                try:
                    if fd is not None and item.path == Path(audit_log_path):
                        raise ValueError('cannot delete audit log')
                    remove_one(item, roots)
                except (OSError, ValueError) as exc:
                    failed += 1
                    if len(errors) < 5:
                        errors.append(f'{item.path}: {exc}')
                    continue
                deleted += 1
                freed += item.size_bytes
                epoch = time.time()
                if on_deleted is not None:
                    on_deleted(item.path, epoch)
                if fd is not None:
                    _record(fd, item, epoch)
    except (OSError, ValueError) as exc:
        audit_error = str(exc)
    return PurgeReport(candidates=len(selected), dry_run=False,
                       estimated_bytes=sum(item.size_bytes for item in selected),
                       deleted=deleted, failed=failed, freed_bytes=freed,
                       errors=tuple(errors), audit_error=audit_error)
