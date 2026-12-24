# Copyright 2026 s25c1021fxonagawa

from dataclasses import dataclass
from typing import Sequence

from .selector import Candidate


@dataclass(frozen=True)
class PurgeReport:
    candidates: int
    estimated_bytes: int
    dry_run: bool = True
    deleted: int = 0
    failed: int = 0
    freed_bytes: int = 0


def preview(selected: Sequence[Candidate]) -> PurgeReport:
    """Summarize the already limited selection without touching the filesystem."""
    return PurgeReport(candidates=len(selected),
                       estimated_bytes=sum(item.size_bytes for item in selected))
