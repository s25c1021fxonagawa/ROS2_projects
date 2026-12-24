# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

import json
from pathlib import Path
from threading import Lock
import time

from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
import rclpy
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Float32
from std_srvs.srv import Trigger

from .monitor import usage_percent, validate_settings
from .remover import preview, remove_selected
from .selector import limit_candidates, scan_watch_dirs, validate_selection


class DiskJanitor(Node):
    def __init__(self):
        super().__init__('disk_janitor_node')

        def setting(name, default):
            return self.declare_parameter(
                name, default, ParameterDescriptor(read_only=True)).value

        paths = setting('watch_dirs', Parameter.Type.STRING_ARRAY)
        interval = setting('poll_interval_s', 60.0)
        self.warn = setting('warn_percent', 75.0)
        self.error = setting('min_free_percent', 90.0)
        self.patterns = setting('patterns', ['*.mcap', '*.db3', '*.log'])
        self.max_age_days = setting('max_age_days', 7)
        self.max_depth = setting('max_depth', 1)
        self.max_delete_files = setting('max_delete_files', 100)
        self.max_delete_bytes = setting('max_delete_bytes', 2 ** 31)
        self.audit_log_path = setting('audit_log_path', '')
        self.dry_run = setting('dry_run', True)
        validate_selection(self.patterns, self.max_age_days, self.max_depth,
                           self.max_delete_files, self.max_delete_bytes, self.audit_log_path)
        self.paths = validate_settings(paths, interval, self.warn, self.error)
        if not self.dry_run:
            self.get_logger().warning('Live deletion enabled on /storage/purge')
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.usage_pub = self.create_publisher(Float32, '/storage/usage_percent', qos)
        self.diag_pub = self.create_publisher(DiagnosticArray, '/diagnostics', 10)
        self._last_purge = dict.fromkeys(self.paths, 0)
        self._state_lock = Lock()
        self._purge_lock = Lock()
        self._purge_group = ReentrantCallbackGroup()
        self.create_service(Trigger, '/storage/purge', self.purge,
                            callback_group=self._purge_group)
        self.create_timer(interval, self.poll)
        self.poll()

    def _candidates(self, paths, now_ns):
        ordered = scan_watch_dirs(paths, self.patterns, self.max_age_days,
                                  now_ns, self.max_depth)
        if self.audit_log_path:
            audit = Path(self.audit_log_path)
            ordered = [item for item in ordered if item.path != audit]
        return ordered

    def select_candidates(self, now_ns):
        ordered = self._candidates(self.paths, now_ns)
        return limit_candidates(ordered, self.max_delete_files, self.max_delete_bytes)

    def preview_purge(self, now_ns):
        return preview(self.select_candidates(now_ns))

    def _record_deletion(self, path, epoch):
        with self._state_lock:
            for root in self.paths:
                if root in path.parents and len(path.relative_to(root).parts) <= self.max_depth:
                    self._last_purge[root] = int(epoch)

    def poll(self):
        report = DiagnosticArray()
        report.header.stamp = self.get_clock().now().to_msg()
        now_ns = time.time_ns()
        readings = []
        for path in self.paths:
            status = DiagnosticStatus(name=f'ros2_disk_janitor: {path}')
            try:
                usage = usage_percent(path)
            except OSError as exc:
                status.level, status.message = DiagnosticStatus.ERROR, str(exc)
                value = 'unavailable'
            else:
                readings.append(usage)
                value = str(usage)
                if usage >= self.error:
                    status.level, status.message = DiagnosticStatus.ERROR, 'Critical'
                elif usage >= self.warn:
                    status.level, status.message = DiagnosticStatus.WARN, 'High usage'
                else:
                    status.level, status.message = DiagnosticStatus.OK, 'OK'
            try:
                count = str(len(self._candidates([path], now_ns)))
            except (OSError, ValueError) as exc:
                status.level, status.message = DiagnosticStatus.ERROR, str(exc)
                count = 'unavailable'
            with self._state_lock:
                last_purge = self._last_purge[path]
            status.values = [
                KeyValue(key='usage_percent', value=value),
                KeyValue(key='warn_percent', value=str(self.warn)),
                KeyValue(key='min_free_percent', value=str(self.error)),
                KeyValue(key='candidate_count', value=count),
                KeyValue(key='last_purge_epoch', value=str(last_purge)),
            ]
            report.status.append(status)
        if readings:
            self.usage_pub.publish(Float32(data=max(readings)))
        self.diag_pub.publish(report)

    def purge(self, request, response):
        if not self._purge_lock.acquire(blocking=False):
            response.success = False
            response.message = json.dumps({'error': 'busy', 'dry_run': self.dry_run})
            return response
        try:
            selected = self.select_candidates(time.time_ns())
            if self.dry_run:
                report = preview(selected)
            else:
                report = remove_selected(selected, self.paths, self.audit_log_path,
                                         on_deleted=self._record_deletion)
        except (OSError, ValueError) as exc:
            response.success = False
            response.message = json.dumps({'dry_run': self.dry_run, 'error': str(exc)})
        else:
            response.success = report.failed == 0 and not report.audit_error
            response.message = report.to_json()
        finally:
            self._purge_lock.release()
        return response


def main(args=None):
    with rclpy.init(args=args):
        node = DiskJanitor()
        executor = MultiThreadedExecutor(num_threads=3)
        executor.add_node(node)
        try:
            executor.spin()
        except (KeyboardInterrupt, ExternalShutdownException):
            pass
        finally:
            executor.shutdown()
            node.destroy_node()
