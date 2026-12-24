# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import json
import os
from pathlib import Path
import time
from uuid import uuid4

import pytest


@pytest.mark.parametrize('dry_run', [True, False])
def test_interfaces(tmp_path, dry_run):
    rclpy = pytest.importorskip('rclpy')
    from diagnostic_msgs.msg import DiagnosticArray
    from rclpy.executors import SingleThreadedExecutor
    from std_msgs.msg import Float32
    from std_srvs.srv import Trigger
    from ros2_disk_janitor.node import DiskJanitor

    # Keep test requests separate from any running storage service.
    args = ['--ros-args', '-p', f'watch_dirs:=["{tmp_path}"]',
            '-p', 'poll_interval_s:=0.1', '-p', 'max_delete_bytes:=3',
            '-p', 'patterns:=["*.data"]', '-p', 'max_depth:=2']
    audit = tmp_path / 'audit.data'
    args.extend(['-p', f'audit_log_path:="{audit}"'])
    if not dry_run:
        args.extend(['-p', 'dry_run:=false'])
    prefix = '/test_' + uuid4().hex
    for topic in ['/storage/purge', '/storage/usage_percent', '/diagnostics']:
        args.extend(['-r', f'{topic}:={prefix}{topic}'])
    with rclpy.init(args=args):
        node = DiskJanitor()
        peer = rclpy.create_node('janitor_test')
        executor = SingleThreadedExecutor()
        executor.add_node(node)
        executor.add_node(peer)
        try:
            folder = tmp_path / 'logs'
            folder.mkdir()
            for name in ['a.data', 'b.data', 'ignored.log']:
                path = folder / name
                path.write_bytes(b'abc')
                os.utime(path, ns=(0, 0))
            selected = node.select_candidates(time.time_ns())
            assert [item.path for item in selected] == [folder / 'a.data']
            report = json.loads(node.preview_purge(time.time_ns()).to_json())
            assert report["candidates"] == 1 and report["estimated_bytes"] == 3
            assert report["deleted"] == report["freed_bytes"] == 0
            assert (folder / "a.data").read_bytes() == b"abc"
            assert node.max_delete_files == 100
            assert node.max_age_days == 7
            assert node.audit_log_path == str(audit)
            readings, reports = [], []
            peer.create_subscription(Float32, '/storage/usage_percent', readings.append, 1)
            peer.create_subscription(DiagnosticArray, '/diagnostics', reports.append, 1)
            client = peer.create_client(Trigger, '/storage/purge')
            assert client.wait_for_service(timeout_sec=5.0)
            assert (folder / 'a.data').exists()
            future = client.call_async(Trigger.Request())
            deadline = time.monotonic() + 5
            while not (readings and reports and future.done()):
                assert time.monotonic() < deadline
                executor.spin_once(timeout_sec=0.1)
            assert 0 <= readings[0].data <= 100
            assert reports[0].status[0].name == f'ros2_disk_janitor: {tmp_path}'
            assert future.result().success
            if not dry_run:
                report.update(dry_run=False, deleted=1, freed_bytes=3)
            assert json.loads(future.result().message) == report
            assert (folder / 'a.data').exists() == dry_run
            assert (folder / 'b.data').read_bytes() == b'abc'
            assert (folder / 'ignored.log').read_bytes() == b'abc'
            expected_count = '2' if dry_run else '1'
            deadline = time.monotonic() + 5
            while True:
                values = {kv.key: kv.value for kv in reports[-1].status[0].values}
                if values['candidate_count'] == expected_count:
                    break
                assert time.monotonic() < deadline
                executor.spin_once(timeout_sec=0.1)
            if dry_run:
                assert values['last_purge_epoch'] == '0'
                assert not audit.exists()
            else:
                entry = json.loads(audit.read_text())
                assert entry['path'] == str(folder / 'a.data')
                assert int(values['last_purge_epoch']) == int(entry['timestamp']) > 0
                os.utime(audit, ns=(0, 0))
                assert [item.path for item in node.select_candidates(time.time_ns())] == [
                    folder / 'b.data']
        finally:
            executor.shutdown()
            peer.destroy_node()
            node.destroy_node()


def test_bundled_parameters():
    rclpy = pytest.importorskip('rclpy')
    from ros2_disk_janitor.node import DiskJanitor

    config = Path(__file__).resolve().parents[1] / 'config' / 'disk_janitor.yaml'
    args = ['--ros-args', '--params-file', str(config)]
    for topic in ['/storage/purge', '/storage/usage_percent', '/diagnostics']:
        args.extend(['-r', f'{topic}:=/test_config{topic}'])
    with rclpy.init(args=args):
        node = DiskJanitor()
        try:
            assert node.paths == [Path('/var/log')]
            assert node.patterns == ['*.mcap', '*.db3', '*.log']
            assert (node.max_age_days, node.max_depth) == (7, 1)
            assert (node.max_delete_files, node.max_delete_bytes) == (100, 2 ** 31)
            assert node.get_parameter('dry_run').value is True
            assert node.audit_log_path == ''
        finally:
            node.destroy_node()


def test_concurrent_purge_returns_busy(tmp_path, monkeypatch):
    rclpy = pytest.importorskip('rclpy')
    from threading import Event
    from rclpy.executors import MultiThreadedExecutor
    from std_srvs.srv import Trigger
    from ros2_disk_janitor.node import DiskJanitor

    entered, release = Event(), Event()

    def pause_scan(now_ns):
        entered.set()
        assert release.wait(10)
        return []

    args = ['--ros-args', '-p', f'watch_dirs:=["{tmp_path}"]',
            '-r', f'/storage/purge:=/test_{uuid4().hex}/purge']
    with rclpy.init(args=args):
        node = DiskJanitor()
        monkeypatch.setattr(node, 'select_candidates', pause_scan)
        executor = MultiThreadedExecutor(num_threads=3)
        executor.add_node(node)
        try:
            client = node.create_client(Trigger, '/storage/purge')
            assert client.wait_for_service(timeout_sec=5)
            first = client.call_async(Trigger.Request())
            deadline = time.monotonic() + 5
            while not entered.is_set():
                assert time.monotonic() < deadline
                executor.spin_once(timeout_sec=0.05)
            second = client.call_async(Trigger.Request())
            executor.spin_until_future_complete(second, timeout_sec=5)
            assert second.done() and not second.result().success
            assert json.loads(second.result().message)['error'] == 'busy'
            assert not first.done()
            release.set()
            executor.spin_until_future_complete(first, timeout_sec=5)
            assert first.done() and first.result().success
        finally:
            release.set()
            executor.shutdown()
            node.destroy_node()


@pytest.mark.parametrize('mode', ['run', 'launch'])
def test_installed_node(mode, tmp_path, monkeypatch):
    """Start the installed executable and verify diagnostics from a separate process."""
    rclpy = pytest.importorskip('rclpy')
    import signal
    import subprocess
    from diagnostic_msgs.msg import DiagnosticArray

    monkeypatch.setenv('ROS_AUTOMATIC_DISCOVERY_RANGE', 'LOCALHOST')
    monkeypatch.setenv('ROS_DOMAIN_ID', str(10 + uuid4().int % 80))
    watched = tmp_path / 'records'
    watched.mkdir()
    record = watched / 'example.log'
    record.write_bytes(b'test')
    os.utime(record, ns=(0, 0))
    if mode == 'run':
        command = ['ros2', 'run', 'ros2_disk_janitor', 'disk_janitor_node', '--ros-args',
                   '-p', f'watch_dirs:=["{watched}"]', '-p', 'poll_interval_s:=0.2']
    else:
        config = tmp_path / 'test.yaml'
        config.write_text('disk_janitor_node:\n  ros__parameters:\n'
                          f'    watch_dirs: ["{watched}"]\n    poll_interval_s: 0.2\n')
        command = ['ros2', 'launch', 'ros2_disk_janitor', 'disk_janitor.launch.py',
                   f'params_file:={config}']

    with rclpy.init(args=[]):
        peer = rclpy.create_node('janitor_cli_test')
        reports = []
        peer.create_subscription(DiagnosticArray, '/diagnostics', reports.append, 10)
        process = subprocess.Popen(command, start_new_session=True)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                assert process.poll() is None, f'ros2 {mode} exited early'
                rclpy.spin_once(peer, timeout_sec=0.2)
                for report in reports:
                    for status in report.status:
                        if status.name == f'ros2_disk_janitor: {watched}':
                            values = {kv.key: kv.value for kv in status.values}
                            assert values['candidate_count'] == '1'
                            assert values['last_purge_epoch'] == '0'
                            assert record.read_bytes() == b'test'
                            return
                reports.clear()
            pytest.fail(f'No diagnostics from ros2 {mode}')
        finally:
            peer.destroy_node()
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    pytest.fail(f'ros2 {mode} did not stop on SIGINT')


def test_missing_root_aborts_batch_and_allows_retry(tmp_path):
    rclpy = pytest.importorskip('rclpy')
    from std_srvs.srv import Trigger
    from ros2_disk_janitor.node import DiskJanitor

    first, second = tmp_path / 'a', tmp_path / 'b'
    first.mkdir()
    second.mkdir()
    record = first / 'old.log'
    record.write_bytes(b'old')
    os.utime(record, ns=(0, 0))
    args = ['--ros-args', '-p', f'watch_dirs:=["{first}","{second}"]',
            '-p', 'dry_run:=false', '-r', f'/storage/purge:=/test_{uuid4().hex}/purge']
    with rclpy.init(args=args):
        node = DiskJanitor()
        try:
            second.rmdir()
            failed = node.purge(Trigger.Request(), Trigger.Response())
            assert not failed.success and 'error' in json.loads(failed.message)
            assert record.read_bytes() == b'old'
            assert node._last_purge == {first: 0, second: 0}
            second.mkdir()
            retry = node.purge(Trigger.Request(), Trigger.Response())
            assert retry.success and json.loads(retry.message)['deleted'] == 1
            assert not record.exists()
            assert node._last_purge[first] > 0 and node._last_purge[second] == 0
        finally:
            node.destroy_node()
