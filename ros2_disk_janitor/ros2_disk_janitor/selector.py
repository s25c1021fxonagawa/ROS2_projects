# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

from dataclasses import dataclass
from fnmatch import fnmatchcase
import os
from pathlib import Path
import stat
from typing import Sequence

from .monitor import watch_root, watch_roots


DAY_NS = 86_400 * 1_000_000_000


@dataclass(frozen=True)
class Candidate:
    path: Path
    mtime_ns: int
    size_bytes: int
    identity: tuple[int, int, int] | None = None

    @classmethod
    def snapshot(cls, path, metadata):
        identity = (metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns)
        return cls(path, metadata.st_mtime_ns, metadata.st_size, identity)


def validate_selection(patterns, max_age_days, max_depth, max_delete_files,
                       max_delete_bytes, audit_log_path):
    if not isinstance(patterns, (list, tuple)) or not patterns:
        raise ValueError('patterns must be a non-empty list')
    for pattern in patterns:
        if (not isinstance(pattern, str) or not pattern.strip() or '/' in pattern
                or pattern in ('.', '..') or '\x00' in pattern):
            raise ValueError('patterns must contain filename globs only')
    for name, value, minimum in (
            ('max_age_days', max_age_days, 0), ('max_depth', max_depth, 1),
            ('max_delete_files', max_delete_files, 0), ('max_delete_bytes', max_delete_bytes, 0)):
        if type(value) is not int or value < minimum:
            raise ValueError(f'{name} must be an integer >= {minimum}')
    if audit_log_path != '':
        if not isinstance(audit_log_path, str) or '\x00' in audit_log_path:
            raise ValueError('invalid audit_log_path')
        path = Path(audit_log_path)
        if (not path.is_absolute() or '..' in path.parts or audit_log_path.endswith('/')
                or path.is_symlink() or (path.exists() and not path.is_file())):
            raise ValueError('audit_log_path must be an absolute file path or empty')


def matches_file(name: str, metadata: os.stat_result, patterns: Sequence[str],
                 max_age_days: int, now_ns: int) -> bool:
    """Filter one basename and its lstat result, not a path for deletion.

    The caller must check the directory boundary separately and use the same
    reference time for all entries in a scan.
    """
    if type(max_age_days) is not int or max_age_days < 0:
        raise ValueError('max_age_days must be a non-negative integer')
    if isinstance(patterns, str):
        raise ValueError('patterns must be a sequence of glob patterns')
    if not name or '/' in name or name in ('.', '..'):
        return False
    if not stat.S_ISREG(metadata.st_mode):
        return False
    cutoff_ns = now_ns - max_age_days * DAY_NS
    if metadata.st_mtime_ns >= cutoff_ns:
        return False
    return any(fnmatchcase(name, pattern) for pattern in patterns)


def scan_candidates(root: Path, patterns: Sequence[str], max_age_days: int,
                    now_ns: int, max_depth: int = 1) -> list[Candidate]:
    """Scan one validated watch directory. Depth 1 includes only direct files.

    Return unsorted matches for inspection, not an authorized deletion list.
    """
    if type(max_depth) is not int or max_depth < 1:
        raise ValueError('max_depth must be a positive integer')
    root = watch_root(root)

    def raise_error(error):
        raise error

    candidates = []
    for directory, children, files, fd in os.fwalk(
            root, topdown=True, onerror=raise_error, follow_symlinks=False):
        current = Path(directory)
        depth = len(current.relative_to(root).parts) + 1
        if depth >= max_depth:
            children.clear()
        for name in files:
            try:
                metadata = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not matches_file(name, metadata, patterns, max_age_days, now_ns):
                    continue
                # A parent may have been replaced since fwalk opened it.
                path = current / name
                if os.path.realpath(path, strict=True) == str(path):
                    candidates.append(Candidate.snapshot(path, metadata))
            except FileNotFoundError:
                # A recorder may rotate its logs during the scan.
                continue
    return candidates


def scan_watch_dirs(paths: Sequence[Path | str], patterns: Sequence[str],
                    max_age_days: int, now_ns: int, max_depth: int = 1) -> list[Candidate]:
    """Order unique paths globally, oldest first with a stable tie-breaker."""
    unique = {}
    for root in watch_roots(paths):
        for item in scan_candidates(root, patterns, max_age_days, now_ns, max_depth):
            unique[item.path] = item
    return sorted(unique.values(), key=lambda item: (item.mtime_ns, item.path))


def limit_candidates(ordered: Sequence[Candidate], max_delete_files: int,
                     max_delete_bytes: int = 2 ** 31) -> list[Candidate]:
    """Take the oldest prefix. Never skip a large file to select newer ones."""
    for limit in (max_delete_files, max_delete_bytes):
        if type(limit) is not int or limit < 0:
            raise ValueError('limits must be non-negative integers')
    selected = []
    remaining = max_delete_bytes
    for item in ordered:
        if len(selected) >= max_delete_files or not remaining or item.size_bytes > remaining:
            break
        selected.append(item)
        remaining -= item.size_bytes
    return selected
