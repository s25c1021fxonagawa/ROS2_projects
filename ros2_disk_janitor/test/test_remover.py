# Copyright 2026 s25c1021fxonagawa

from ros2_disk_janitor.remover import preview
from ros2_disk_janitor.selector import Candidate, limit_candidates


def test_empty_preview():
    assert preview([]).candidates == 0


def test_preview_respects_limits_without_changes(tmp_path):
    items = []
    for index, data in enumerate([b'abc', b'de', b'f']):
        path = tmp_path / f'{index}.log'
        path.write_bytes(data)
        items.append(Candidate(path, index, len(data)))
    report = preview(limit_candidates(items, 3, 5))
    assert report.dry_run and report.candidates == 2
    assert report.deleted == report.failed == report.freed_bytes == 0
    assert [item.path.read_bytes() for item in items] == [b'abc', b'de', b'f']
