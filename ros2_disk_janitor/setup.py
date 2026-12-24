# Copyright (c) 2026 Kosei Onagawa
# SPDX-License-Identifier: MIT

from setuptools import setup

name = 'ros2_disk_janitor'
share = 'share/' + name
setup(
    name=name,
    version='0.0.1',
    packages=[name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + name]),
        (share, ['package.xml']),
        (share + '/config', ['config/disk_janitor.yaml']),
        (share + '/launch', ['launch/disk_janitor.launch.py']),
    ],
    install_requires=['setuptools'],
    extras_require={'test': ['pytest']},
    author='Kosei Onagawa',
    maintainer='Kosei Onagawa',
    maintainer_email='s25c1021fx@chibatech.ac.jp',
    description='Monitor filesystem usage for ROS 2 recording directories.',
    license='MIT',
    entry_points={'console_scripts': ['disk_janitor_node = ros2_disk_janitor.node:main']},
)
