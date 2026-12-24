# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

from types import SimpleNamespace

import pytest

from ros2_disk_janitor.monitor import usage_percent, validate_settings


@pytest.mark.parametrize('paths', [[], ['/'], ['/home'], ['relative']])
def test_invalid_paths(paths):
    with pytest.raises(ValueError):
        validate_settings(paths, 60, 75, 90)


@pytest.mark.parametrize('settings', [(0, 75, 90), (60, 90, 75), (60, 75, 110)])
def test_invalid_settings(tmp_path, settings):
    with pytest.raises(ValueError):
        validate_settings([str(tmp_path)], *settings)


def test_duplicate_paths(tmp_path):
    assert validate_settings([str(tmp_path)] * 2, 60, 75, 90) == [tmp_path]


def test_reject_alias(tmp_path):
    alias = tmp_path / 'alias'
    alias.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        validate_settings([str(alias)], 60, 75, 90)
    with pytest.raises(OSError):
        usage_percent(alias)


def test_usage(tmp_path, monkeypatch):
    assert 0 <= usage_percent(tmp_path) <= 100
    stats = SimpleNamespace(f_blocks=200, f_bavail=50)
    monkeypatch.setattr('os.statvfs', lambda path: stats)
    assert usage_percent(tmp_path) == 75.0
    stats.f_blocks = 0
    with pytest.raises(OSError):
        usage_percent(tmp_path)
