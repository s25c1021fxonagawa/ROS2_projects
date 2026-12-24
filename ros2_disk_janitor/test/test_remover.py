# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import json
import os

import pytest

from ros2_disk_janitor.remover import checked_parent, preview, remove_one, remove_selected
from ros2_disk_janitor.selector import Candidate, limit_candidates, scan_candidates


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


def old_log(root, name='old.log'):
    path = root / name
    path.write_bytes(b'abc')
    os.utime(path, ns=(0, 0))
    return path


@pytest.mark.parametrize('change', ['replace', 'modify', 'link', 'parent', 'missing', 'outside'])
def test_reject_changed_target(tmp_path, change):
    root = tmp_path / 'watch'
    root.mkdir()
    folder = root / 'sub'
    folder.mkdir()
    path = old_log(folder)
    outside = old_log(tmp_path)
    item, = scan_candidates(root, ['*.log'], 0, 1, 2)
    if change == 'replace':
        outside.replace(path)
    elif change == 'modify':
        path.write_bytes(b'new content')
    elif change == 'link':
        path.unlink()
        path.symlink_to(outside)
    elif change == 'parent':
        folder.rename(tmp_path / 'moved')
        folder.symlink_to(tmp_path)
    elif change == 'missing':
        path.unlink()
    else:
        item = Candidate.snapshot(outside, outside.stat())
    with pytest.raises((OSError, ValueError)), checked_parent(item, [root]):
        pytest.fail('unsafe candidate accepted')


def test_remove_only_selected_regular_file(tmp_path):
    folder = tmp_path / 'logs'
    folder.mkdir()
    path = old_log(folder)
    keep = old_log(folder, 'keep.txt')
    item, = scan_candidates(tmp_path, ['*.log'], 0, 1, 2)
    remove_one(item, [tmp_path])
    assert not path.exists()
    assert folder.is_dir() and keep.read_bytes() == b'abc'
    with pytest.raises(FileNotFoundError):
        remove_one(item, [tmp_path])


def test_partial_failure_continues_and_caps_details(tmp_path, monkeypatch):
    for i in range(7):
        old_log(tmp_path, f'{i}.log')
    items = sorted(scan_candidates(tmp_path, ['*.log'], 0, 1), key=lambda item: item.path)
    unlink = os.unlink

    def deny_first_six(name, *, dir_fd):
        if name != '6.log':
            raise PermissionError('denied')
        unlink(name, dir_fd=dir_fd)

    monkeypatch.setattr(os, 'unlink', deny_first_six)
    report = remove_selected(items, [tmp_path])
    assert not report.dry_run
    assert (report.candidates, report.failed, report.deleted) == (7, 6, 1)
    assert (report.estimated_bytes, report.freed_bytes) == (21, 3)
    errors = json.loads(report.to_json())['errors']
    assert len(errors) == 5 and '4.log' in errors[-1]
    assert all(item.path.exists() for item in items[:6])
    assert not items[-1].path.exists()


def test_empty_deletion(tmp_path):
    report = remove_selected([], [tmp_path])
    assert not report.dry_run
    assert report.candidates == report.failed == report.deleted == report.freed_bytes == 0


def test_audit_appends_successes_only(tmp_path):
    log = tmp_path / 'audit.jsonl'
    log.write_text('{}\n')
    old_log(tmp_path, 'a.log')
    gone = old_log(tmp_path, 'b.log')
    items = scan_candidates(tmp_path, ['*.log'], 0, 1)
    gone.unlink()
    report = remove_selected(items, [tmp_path], str(log))
    assert (report.deleted, report.failed) == (1, 1)
    previous, entry = map(json.loads, log.read_text().splitlines())
    assert previous == {} and entry['timestamp'] > 0
    assert entry['path'] == str(tmp_path / 'a.log') and entry['size_bytes'] == 3


def test_audit_open_failure_prevents_deletion(tmp_path):
    path = old_log(tmp_path)
    log = tmp_path / 'link'
    log.symlink_to(path)
    report = remove_selected(scan_candidates(tmp_path, ['*.log'], 0, 1), [tmp_path], str(log))
    assert report.audit_error and report.deleted == 0 and path.read_bytes() == b'abc'


def test_audit_write_failure_stops_batch(tmp_path, monkeypatch):
    old_log(tmp_path, 'a.log')
    old_log(tmp_path, 'b.log')
    items = scan_candidates(tmp_path, ['*.log'], 0, 1)
    monkeypatch.setattr(os, 'write', lambda fd, data: 0)
    report = remove_selected(items, [tmp_path], str(tmp_path / 'audit.jsonl'))
    assert report.audit_error and report.deleted == 1 and items[1].path.exists()


@pytest.mark.parametrize('kind', ['hardlink', 'fifo', 'linked_parent', 'missing_parent'])
def test_unsafe_audit_target_stops_before_unlink(tmp_path, kind):
    record = old_log(tmp_path)
    target = tmp_path / 'audit.jsonl'
    if kind == 'hardlink':
        os.link(record, target)
    elif kind == 'fifo':
        os.mkfifo(target)
    elif kind == 'linked_parent':
        (tmp_path / 'alias').symlink_to(tmp_path)
        target = tmp_path / 'alias' / target.name
    else:
        target = tmp_path / 'missing' / target.name
    items = scan_candidates(tmp_path, ['*.log'], 0, 1)
    report = remove_selected(items, [tmp_path], str(target))
    assert report.audit_error and report.deleted == report.freed_bytes == 0
    assert record.read_bytes() == b'abc'
    if kind == 'linked_parent':
        assert not (tmp_path / 'audit.jsonl').exists()
