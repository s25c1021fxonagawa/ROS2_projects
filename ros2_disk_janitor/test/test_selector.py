# Copyright 2026 s25c1021fxonagawa

import os
import socket

import pytest

from ros2_disk_janitor.selector import matches_file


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
