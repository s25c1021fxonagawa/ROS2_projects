# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import math
import os
from pathlib import Path


def watch_root(raw) -> Path:
    """Require a direct absolute path below a top-level directory."""
    path = Path(raw)
    if not path.is_absolute() or len(path.parts) < 3 or '..' in path.parts:
        raise ValueError(f'unsafe watch directory: {path}')
    if os.path.realpath(path, strict=True) != str(path) or not path.is_dir():
        raise ValueError(f'expected a directory without symlinks: {path}')
    return path


def watch_roots(paths) -> list[Path]:
    if not paths or isinstance(paths, str):
        raise ValueError('watch_dirs is required')
    return sorted({watch_root(raw) for raw in paths})


def validate_settings(paths, interval, warn, error):
    if not math.isfinite(interval) or interval < 1e-9 or interval >= 2**63 / 1e9:
        raise ValueError('invalid poll_interval_s')
    if not 0 <= warn < error <= 100:
        raise ValueError('expected 0 <= warn_percent < min_free_percent <= 100')

    return watch_roots(paths)


def usage_percent(path):
    try:
        root = watch_root(path)
    except ValueError as exc:
        raise OSError(str(exc)) from exc
    stats = os.statvfs(root)
    if stats.f_blocks <= 0:
        raise OSError('filesystem reports no capacity')
    available = min(stats.f_blocks, max(0, stats.f_bavail))
    return 100.0 * (stats.f_blocks - available) / stats.f_blocks
