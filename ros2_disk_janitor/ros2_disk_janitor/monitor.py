# Copyright 2026 s25c1021fxonagawa

import math
import os
from pathlib import Path


def validate_settings(paths, interval, warn, error):
    if not paths:
        raise ValueError('watch_dirs is required')
    if not math.isfinite(interval) or interval < 1e-9 or interval >= 2**63 / 1e9:
        raise ValueError('invalid poll_interval_s')
    if not 0 <= warn < error <= 100:
        raise ValueError('expected 0 <= warn_percent < min_free_percent <= 100')

    roots = set()
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            raise ValueError(f'expected absolute path: {raw}')
        path = path.resolve(strict=True)
        if len(path.parts) < 3 or not path.is_dir():
            raise ValueError(f'unsafe or invalid watch directory: {path}')
        roots.add(path)
    return sorted(roots)


def usage_percent(path):
    if not path.is_dir():
        raise OSError(f'not a directory: {path}')
    stats = os.statvfs(path)
    if stats.f_blocks <= 0:
        raise OSError('filesystem reports no capacity')
    available = min(stats.f_blocks, max(0, stats.f_bavail))
    return 100.0 * (stats.f_blocks - available) / stats.f_blocks
