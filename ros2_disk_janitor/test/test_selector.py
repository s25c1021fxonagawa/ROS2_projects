# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import os
import socket
from unittest.mock import patch

import pytest

from ros2_disk_janitor.selector import Candidate, limit_candidates, validate_selection
from ros2_disk_janitor.selector import matches_file, scan_candidates, scan_watch_dirs


PATTERNS = ('*.mcap', '*.db3', '*.log')
WEEK_NS = 604_800_000_000_000


@pytest.fixture
def metadata(tmp_path):
    path = tmp_path / 'record.log'
    path.touch()
    return path.lstat()


@pytest.mark.parametrize('name, expected', [
    ('bag.mcap', True), ('bag.db3', True), ('record.log', True),
    ('record.LOG', False), ('record.log.tmp', False), ('../record.log', False),
])
def test_basename(metadata, name, expected):
    now = metadata.st_mtime_ns + WEEK_NS + 1
    assert matches_file(name, metadata, PATTERNS, 7, now) is expected


@pytest.mark.parametrize('age, expected', [
    (-1, False), (WEEK_NS - 1, False), (WEEK_NS, False), (WEEK_NS + 1, True),
])
def test_strict_age(metadata, age, expected):
    now = metadata.st_mtime_ns + age
    assert matches_file('record.log', metadata, PATTERNS, 7, now) is expected


def test_zero_days_and_empty_patterns(metadata):
    now = metadata.st_mtime_ns + 1
    assert matches_file('record.log', metadata, ['rec*.log'], 0, now)
    assert not matches_file('record.log', metadata, [], 0, now)


@pytest.mark.parametrize('days', [-1, 1.5, True])
def test_invalid_age(metadata, days):
    with pytest.raises(ValueError):
        matches_file('record.log', metadata, PATTERNS, days, 0)


def test_invalid_pattern_list(metadata):
    with pytest.raises(ValueError):
        matches_file('record.log', metadata, '*.log', 7, 0)


def test_exclude_non_regular_entries(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'target').touch()
    (tmp_path / 'link.log').symlink_to('target')
    (tmp_path / 'directory.log').mkdir()
    os.mkfifo('pipe.log')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind('socket.log')
        for name in ('link.log', 'directory.log', 'pipe.log', 'socket.log'):
            info = (tmp_path / name).lstat()
            now = info.st_mtime_ns + WEEK_NS + 1
            assert not matches_file(name, info, PATTERNS, 7, now)


def test_scan_depth_and_filters(tmp_path):
    child = tmp_path / 'bags'
    nested = child / 'older'
    nested.mkdir(parents=True)
    files = [tmp_path / 'a.log', child / 'b.db3', nested / 'c.mcap']
    for path in [*files, tmp_path / 'ignored.txt']:
        path.touch()
        os.utime(path, ns=(0, 0))
    (tmp_path / 'new.log').touch()
    now = WEEK_NS + 1
    direct = scan_candidates(tmp_path, PATTERNS, 7, now)
    assert [item.path for item in direct] == files[:1]
    for depth in (2, 3, 4):
        found = scan_candidates(tmp_path, PATTERNS, 7, now, depth)
        assert [item.path for item in found] == files[:depth]
    assert all(path.exists() for path in files)


def test_default_depth_prunes_before_open(tmp_path, monkeypatch):
    (tmp_path / 'child').mkdir()
    original_open = os.open

    def check_open(path, *args, **kwargs):
        assert os.path.basename(path) != 'child'
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, 'open', check_open)
    assert scan_candidates(tmp_path, PATTERNS, 7, WEEK_NS) == []


def test_scan_skips_links(tmp_path):
    root = tmp_path / 'watch'
    root.mkdir()
    outside = tmp_path / 'outside.log'
    outside.touch()
    (root / 'alias.log').symlink_to(outside)
    (root / 'parent').symlink_to(tmp_path)
    now = outside.stat().st_mtime_ns + WEEK_NS + 1
    assert scan_candidates(root, PATTERNS, 7, now, 3) == []
    with pytest.raises(ValueError):
        scan_candidates(root / 'parent', PATTERNS, 7, now)


@pytest.mark.parametrize('depth', [0, -1, 1.5, True])
def test_invalid_scan_depth(tmp_path, depth):
    with pytest.raises(ValueError, match='max_depth'):
        scan_candidates(tmp_path, PATTERNS, 7, WEEK_NS, depth)


def test_reject_indirect_roots(tmp_path):
    (tmp_path / 'logs').mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(tmp_path)
    for root in (alias / 'logs', tmp_path / 'logs' / '..', tmp_path / 'logs' / '../logs'):
        with pytest.raises(ValueError):
            scan_candidates(root, PATTERNS, 7, WEEK_NS)


def test_parent_replaced_during_scan(tmp_path, monkeypatch):
    root = tmp_path / 'watch'
    outside = tmp_path / 'watch_backup'
    for directory in (root, outside):
        directory.mkdir()
        (directory / 'data.log').touch()
    now = (root / 'data.log').stat().st_mtime_ns + WEEK_NS + 1

    def swap_after_match(*args):
        root.rename(tmp_path / 'original')
        root.symlink_to(outside)
        return True

    monkeypatch.setattr('ros2_disk_janitor.selector.matches_file', swap_after_match)
    assert scan_candidates(root, PATTERNS, 7, now) == []
    assert root.is_symlink()


def test_scan_each_root_once(tmp_path):
    first, second = tmp_path / 'logs', tmp_path / 'logs_backup'
    for root in (first, second):
        root.mkdir()
        record = root / 'record.log'
        record.touch()
        os.utime(record, ns=(0, 0))

    paths = [second, first, str(first), f'{first}/.', f'{second}/']
    with patch('os.fwalk', wraps=os.fwalk) as walk:
        found = scan_watch_dirs(paths, PATTERNS, 7, WEEK_NS + 1)
    assert walk.call_count == 2
    assert [item.path for item in found] == [first / 'record.log', second / 'record.log']


def test_validate_all_roots_before_scanning(tmp_path):
    with patch('os.fwalk') as walk, pytest.raises(ValueError):
        scan_watch_dirs([tmp_path, 'relative'], PATTERNS, 7, WEEK_NS)
    walk.assert_not_called()


def test_oldest_first_across_roots(tmp_path):
    child = tmp_path / 'logs'
    child.mkdir()
    paths = [child / 'old.log', tmp_path / 'a.log', tmp_path / 'b.log']
    for path, stamp in zip(paths, (1, 2, 2)):
        path.touch()
        os.utime(path, ns=(stamp, stamp))
    found = scan_watch_dirs([tmp_path, child], PATTERNS, 7, WEEK_NS + 3, 2)
    assert [item.path for item in found] == paths


def test_candidate_size(tmp_path):
    path = tmp_path / 'bag.db3'
    path.write_bytes(b'abc')
    now = path.stat().st_mtime_ns + WEEK_NS + 1
    item, = scan_watch_dirs([tmp_path], PATTERNS, 7, now)
    assert item.size_bytes == 3


@pytest.mark.parametrize('limit, expected', [(0, 0), (1, 1), (2, 2), (3, 2)])
def test_file_limit(tmp_path, limit, expected):
    items = [Candidate(tmp_path / str(i), i, 1) for i in range(2)]
    assert limit_candidates(items, limit) == items[:expected]


def test_negative_file_limit():
    with pytest.raises(ValueError):
        limit_candidates([], -1)


@pytest.mark.parametrize('files, budget, count', [
    (3, 0, 0), (3, 3, 0), (3, 4, 1), (3, 5, 1), (3, 7, 2), (3, 8, 3), (1, 8, 1),
])
def test_combined_limits(tmp_path, files, budget, count):
    items = [Candidate(tmp_path / str(i), i, n) for i, n in enumerate([4, 3, 1])]
    assert limit_candidates(items, files, budget) == items[:count]


def test_negative_budget():
    with pytest.raises(ValueError):
        limit_candidates([], 1, -1)


@pytest.mark.parametrize('name, value', [
    ('patterns', []), ('patterns', [' ']), ('patterns', ['../*.log']),
    ('patterns', '*.log'), ('max_age_days', -1), ('max_depth', 0),
    ('max_delete_files', -1), ('max_delete_bytes', -1), ('max_delete_files', True),
    ('audit_log_path', 'relative.log'), ('audit_log_path', '/tmp/../audit.log'),
])
def test_invalid_selection(name, value):
    settings = dict(patterns=PATTERNS, max_age_days=7, max_depth=1,
                    max_delete_files=100, max_delete_bytes=2 ** 31, audit_log_path='')
    settings[name] = value
    with pytest.raises(ValueError, match=name):
        validate_selection(**settings)


def test_zero_limits_and_optional_audit(tmp_path):
    audit = tmp_path / 'audit.jsonl'
    validate_selection(PATTERNS, 0, 1, 0, 0, str(audit))
    assert not audit.exists()
    with pytest.raises(ValueError, match='audit_log_path'):
        validate_selection(PATTERNS, 0, 1, 0, 0, str(tmp_path))
