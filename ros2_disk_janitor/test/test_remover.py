# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import json

from ros2_disk_janitor.remover import preview
from ros2_disk_janitor.selector import Candidate, limit_candidates


def test_empty_preview():
    assert preview([]).candidates == 0
    assert preview([]).estimated_bytes == 0


def test_preview_respects_limits_without_changes(tmp_path):
    items = []
    for index, data in enumerate([b'abc', b'de', b'f']):
        path = tmp_path / f'{index}.log'
        path.write_bytes(data)
        items.append(Candidate(path, index, len(data)))
    report = preview(limit_candidates(items, 3, 5))
    assert report.dry_run and report.candidates == 2
    assert report.estimated_bytes == 5
    assert report.deleted == report.failed == report.freed_bytes == 0
    assert [item.path.read_bytes() for item in items] == [b'abc', b'de', b'f']


def test_estimate_uses_snapshot_sizes(tmp_path):
    items = [Candidate(tmp_path / 'large.db3', 1, 2 ** 32),
             Candidate(tmp_path / 'empty.log', 2, 0)]
    report = preview(items)
    assert report.estimated_bytes == 2 ** 32
    assert report.freed_bytes == 0


def test_preview_json(tmp_path):
    message = preview([Candidate(tmp_path / 'a.log', 0, 123)]).to_json()
    assert len(message.splitlines()) == 1
    assert json.loads(message) == {
        'dry_run': True, 'candidates': 1, 'estimated_bytes': 123,
        'deleted': 0, 'failed': 0, 'freed_bytes': 0,
    }
