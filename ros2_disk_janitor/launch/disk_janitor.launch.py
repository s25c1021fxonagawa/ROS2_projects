# Copyright 2026 s25c1021fxonagawa

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    default = PathJoinSubstitution([
        FindPackageShare('ros2_disk_janitor'), 'config', 'disk_janitor.yaml'])
    return LaunchDescription([
        DeclareLaunchArgument('params_file', default_value=default),
        Node(package='ros2_disk_janitor', executable='disk_janitor_node',
             parameters=[LaunchConfiguration('params_file')], output='screen'),
    ])
