# ros2_disk_janitor

[![ROS 2 tests](https://github.com/s25c1021fxonagawa/ROS2_projects/actions/workflows/ros2.yml/badge.svg?branch=main)](https://github.com/s25c1021fxonagawa/ROS2_projects/actions/workflows/ros2.yml)

`disk_janitor_node` は、rosbag やログの保存先があるファイルシステムの使用率を ROS 2 で配信します。ディレクトリ内のファイルサイズの合計ではなく、保存先のディスクにどれだけ空きがあるかを監視できます。

**この版ではファイルを削除しません。** 削除候補を集計する処理はありますが、`/storage/purge` からはまだ利用できません。`dry_run: false` を指定すると起動を拒否します。

## 動作環境

- Ubuntu 24.04、ROS 2 Kilted、Python 3.12、Bash
- GitHub Actions：Ubuntu 24.04 ランナー、`ros:kilted-ros-base` コンテナ

## インストール

[ROS 2 Kilted](https://docs.ros.org/en/kilted/Installation/Ubuntu-Install-Debs.html) と開発ツール（`colcon`、`rosdep`）、Git をインストールし、`rosdep init` が済んだ環境で実行します。行頭の `$` はプロンプトです。

```console
$ source /opt/ros/kilted/setup.bash
$ mkdir -p ~/ros2_ws/src
$ cd ~/ros2_ws
$ git clone https://github.com/s25c1021fxonagawa/ROS2_projects.git src/ROS2_projects
$ rosdep update
$ rosdep install --from-paths src/ROS2_projects/ros2_disk_janitor --ignore-src --skip-keys ament_python -y
$ colcon build --packages-select ros2_disk_janitor
$ source install/setup.bash
```

## 起動

次のいずれかを実行します。終了するには `Ctrl+C` を押します。

### 同梱の設定で起動する

```console
$ ros2 launch ros2_disk_janitor disk_janitor.launch.py
```

`/var/log` のあるファイルシステムを起動直後と、以後 60 秒ごとに測定します。

### 保存先と測定間隔を指定する

```console
$ mkdir -p "$HOME/rosbags"
$ ros2 run ros2_disk_janitor disk_janitor_node --ros-args -p "watch_dirs:=['$HOME/rosbags']" -p poll_interval_s:=5.0
```

この例では `~/rosbags` のあるファイルシステムを 5 秒ごとに測定します。`watch_dirs` には既存のディレクトリを絶対パスで指定します。`/`、`/home` などの最上位パス、`..` やシンボリックリンクを含むパスは指定できません。

## 使用率と診断の確認

ノードを起動したまま、別の端末で実行します。

```console
$ source /opt/ros/kilted/setup.bash
$ source ~/ros2_ws/install/setup.bash
$ ros2 topic echo /storage/usage_percent --qos-durability transient_local --once
```

出力例（使用率 42.5% の場合）：

```text
data: 42.5
---
```

```console
$ ros2 topic echo /diagnostics --once
```

`status` に監視先ごとの `ros2_disk_janitor: <絶対パス>` が表示されます。診断は次の測定まで待つ場合があります。既定では使用率 75% 未満が `OK`、75% 以上 90% 未満が `WARN`、90% 以上または測定失敗が `ERROR` です。

## ROS 2 インタフェース

| 種類 | 名前 | 型 | 内容 |
|---|---|---|---|
| 配信 | `/storage/usage_percent` | `std_msgs/msg/Float32` | 測定できた監視先の最大使用率（0～100%）。すべて失敗した周期は配信しません。 |
| 配信 | `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | 監視先ごとの状態、使用率、しきい値。候補数は未取得です。 |
| サービス提供 | `/storage/purge` | `std_srvs/srv/Trigger` | 引数なし。現在は `success=false` と `not_implemented` を含む JSON を返します。 |

アプリケーション独自の購読トピックはありません。使用率の QoS は `RELIABLE`、`TRANSIENT_LOCAL`、深さ 1 です。すべての測定に失敗しても直前の値が残るため、測定の成否は `/diagnostics` で確認してください。

## 設定の変更

[同梱 YAML](ros2_disk_janitor/config/disk_janitor.yaml) をコピーし、`disk_janitor_node.ros__parameters` 以下を編集します。変更は起動時に反映されます。

```console
$ cp ~/ros2_ws/src/ROS2_projects/ros2_disk_janitor/config/disk_janitor.yaml ~/disk_janitor.yaml
$ ros2 launch ros2_disk_janitor disk_janitor.launch.py params_file:="$HOME/disk_janitor.yaml"
```

| パラメータ | 同梱設定 | 意味 |
|---|---|---|
| `watch_dirs` | `['/var/log']` | 監視先の配列。直接起動時は必須です。 |
| `poll_interval_s` | `60.0` | 測定周期（秒）。正の小数で指定します。 |
| `warn_percent` | `75.0` | 警告を出す使用率（%）。 |
| `min_free_percent` | `90.0` | エラーとする使用率（%）。空き率ではありません。 |
| `dry_run` | `true` | この版では `true` のみ受け付けます。 |

しきい値は `0 ≤ warn_percent < min_free_percent ≤ 100` とします。

以下は候補選定用の設定です。起動時に検証しますが、監視タイマーでは候補の走査や削除を行いません。

| パラメータ | 同梱設定 | 意味 |
|---|---|---|
| `patterns` | `['*.mcap', '*.db3', '*.log']` | ファイル名に適用する glob パターン。 |
| `max_age_days` | `7` | 更新から指定日数を超えた通常ファイルが対象です。 |
| `max_depth` | `1` | 直下を 1 とする走査の深さ。 |
| `max_delete_files` | `100` | 古い順に選ぶ件数の上限。 |
| `max_delete_bytes` | `2147483648` | 候補の合計サイズの上限（2 GiB）。件数または容量の上限が 0 なら選びません。 |
| `audit_log_path` | `''` | 監査ログの保存先。空文字は無効。この版では書き込みません。 |

## テスト

ビルド後、ROS 2 とワークスペースの環境を読み込んだ端末で実行します。

```console
$ cd ~/ros2_ws
$ colcon test --packages-select ros2_disk_janitor --return-code-on-test-failure
$ colcon test-result --verbose
```

[テスト](ros2_disk_janitor/test) では監視先の検証、ファイルの抽出、件数・容量の上限、集計結果を確認します。通信テストではノードを起動し、トピックの受信とサービスの応答を確認します。

## 生成AIの使用用途

- スクリプトの添削・バグが発生しやすい箇所の指摘
- README及びLICENSEの添削

上記に加え、実装コード、テスト、GitHub Actions の設定、README と LICENSE の原案作成にも生成AIを使用しました。

## ライセンス

Copyright (c) 2026 Kosei Onagawa

本リポジトリのコードは [MIT License](LICENSE) の下で公開します。SPDX 識別子は `MIT` です。
