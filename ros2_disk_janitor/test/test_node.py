# Copyright 2026 s25c1021fxonagawa

import json
import time

import pytest


def test_interfaces(tmp_path):
    rclpy = pytest.importorskip('rclpy')
    from diagnostic_msgs.msg import DiagnosticArray
    from rclpy.executors import SingleThreadedExecutor
    from std_msgs.msg import Float32
    from std_srvs.srv import Trigger
    from ros2_disk_janitor.node import DiskJanitor

    # Keep test requests separate from any running storage service.
    args = ['--ros-args', '-p', f'watch_dirs:=["{tmp_path}"]',
            '-p', 'poll_interval_s:=0.1']
    for topic in ['/storage/purge', '/storage/usage_percent', '/diagnostics']:
        args.extend(['-r', f'{topic}:=/test_{tmp_path.name.replace("-", "_")}{topic}'])
    with rclpy.init(args=args):
        node = DiskJanitor()
        peer = rclpy.create_node('janitor_test')
        executor = SingleThreadedExecutor()
        executor.add_node(node)
        executor.add_node(peer)
        try:
            readings, reports = [], []
            peer.create_subscription(Float32, '/storage/usage_percent', readings.append, 1)
            peer.create_subscription(DiagnosticArray, '/diagnostics', reports.append, 1)
            client = peer.create_client(Trigger, '/storage/purge')
            assert client.wait_for_service(timeout_sec=5.0)
            future = client.call_async(Trigger.Request())
            deadline = time.monotonic() + 5
            while not (readings and reports and future.done()):
                assert time.monotonic() < deadline
                executor.spin_once(timeout_sec=0.1)
            assert 0 <= readings[0].data <= 100
            assert reports[0].status[0].name == f'ros2_disk_janitor: {tmp_path}'
            assert not future.result().success
            assert json.loads(future.result().message)['error'] == 'not_implemented'
        finally:
            executor.shutdown()
            peer.destroy_node()
            node.destroy_node()
