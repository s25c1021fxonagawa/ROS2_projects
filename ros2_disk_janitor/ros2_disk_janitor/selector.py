# Copyright 2026 s25c1021fxonagawa

from fnmatch import fnmatchcase
from os import stat_result
import stat
from typing import Sequence


DAY_NS = 86_400 * 1_000_000_000


def matches_file(name: str, metadata: stat_result, patterns: Sequence[str],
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
