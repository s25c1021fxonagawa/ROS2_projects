# ros2_disk_janitor

[![ROS 2 tests](https://github.com/s25c1021fxonagawa/ROS2_projects/actions/workflows/ros2.yml/badge.svg?branch=main)](https://github.com/s25c1021fxonagawa/ROS2_projects/actions/workflows/ros2.yml)

`ros2_disk_janitor` は、rosbag やログの保存先を監視する ROS 2 パッケージです。`disk_janitor_node` が使用率と古いファイルの件数を配信します。ディスクの使用率が上がっても自動では削除しません。既定では `/storage/purge` を呼んでも候補の確認だけを行います。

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
| 配信 | `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | 監視先ごとの状態、使用率、しきい値、削除候補数、最終削除時刻。 |
| サービス提供 | `/storage/purge` | `std_srvs/srv/Trigger` | 引数なし。候補を集計し、実行結果を JSON で返します。 |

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
| `dry_run` | `true` | `true` は確認のみ。`false` はサービス呼び出し時に削除します。 |

しきい値は `0 ≤ warn_percent < min_free_percent ≤ 100` とします。

以下は候補選定用の設定です。監視タイマーは候補を数えますが、削除は行いません。

| パラメータ | 同梱設定 | 意味 |
|---|---|---|
| `patterns` | `['*.mcap', '*.db3', '*.log']` | ファイル名に適用する glob パターン。 |
| `max_age_days` | `7` | 更新から指定日数を超えた通常ファイルが対象です。 |
| `max_depth` | `1` | 直下を 1 とする走査の深さ。 |
| `max_delete_files` | `100` | 古い順に選ぶ件数の上限。 |
| `max_delete_bytes` | `2147483648` | 候補の合計サイズの上限（2 GiB）。件数または容量の上限が 0 なら選びません。 |
| `audit_log_path` | `''` | 監査ログの絶対パス。空文字なら記録しません。 |

## 削除候補の確認と実行

同梱設定は確認専用です。別の端末でノードが 1 台だけ起動していることと、`dry_run` が `true` であることを確認します。`false` の場合はサービスを呼ばず、設定を変更して再起動してください。

```console
$ ros2 service info /storage/purge
$ ros2 param get /disk_janitor_node dry_run
Boolean value is: True
```

```console
$ ros2 service call /storage/purge std_srvs/srv/Trigger '{}'
```

`message` の例：

```json
{"candidates":2,"estimated_bytes":4096,"dry_run":true,"deleted":0,"failed":0,"freed_bytes":0}
```

`candidates` は上限適用後の件数、`estimated_bytes` はその合計サイズです。複数の監視先で同じパスを検出しても、サービスでは 1 回だけ数えます。古い順に選び、次のファイルが容量上限を超えるとそこで止めます。新しい小さなファイルを代わりに選ぶことはありません。

### 実際に削除する場合

コピーした YAML の `watch_dirs` を専用の保存先に変更し、まず `true` で件数と容量を確認してください。`/var/log` のまま実削除を有効にしないでください。`dry_run: false` に変更して再起動すると、**サービスを呼ぶたびに再走査し、確認なしで対象ファイルを削除します**。前回の確認時と候補が変わることがあります。タイマーによる自動削除はありません。

信頼できる端末だけが接続する ROS 2 環境で、記録やファイルの移動を停止してから使用してください。削除直前の確認と削除は別操作です。`freed_bytes` は削除に成功したファイルのサイズの合計で、ディスクの空き容量の増分とは限りません。失敗がある場合は `success=false` になり、個別の失敗は `failed` と `errors`（先頭 5 件）で確認できます。成功した削除は取り消されません。

## 同時実行・監査ログ・診断

`/storage/purge` の処理中に同じノードが別の要求を受けると、後の要求には `success=false` を返し、JSON の `error` に `busy` を設定します。後の要求は実行されません。

`audit_log_path` には、書き込み可能な既存ディレクトリ内のファイルを指定します。監視先の外に置くことを推奨します。実削除に成功したときだけ、次の形式で 1 件ずつ追記します。監査ログ自体は削除候補に含めません。

```json
{"timestamp": 1798000000.5, "path": "/home/robot/rosbags/old.mcap", "size_bytes": 4096}
```

ログを開けなければ削除せず、書き込みに失敗した場合は以降の削除を中止します。どちらも `success=false` と `audit_error` を返します。書き込み失敗直前の削除は取り消せません。

`/diagnostics` の `status[].values` では次の値を確認できます。

- `candidate_count`：各監視先で条件に一致した件数。上限適用前のため、サービスの `candidates` とは異なる場合があります。走査失敗時は `unavailable` です。
- `last_purge_epoch`：各監視先で最後に削除に成功した時刻（Unix 秒）。起動後に削除がなければ `0` です。確認のみの場合や削除失敗では更新しません。

## テスト

ビルド後、ROS 2 とワークスペースの環境を読み込んだ端末で実行します。

```console
$ cd ~/ros2_ws
$ colcon test --packages-select ros2_disk_janitor --return-code-on-test-failure
$ colcon test-result --verbose
```

[テスト](ros2_disk_janitor/test) では監視先の検証、ファイルの抽出、件数・容量の上限、集計結果を確認します。通信テストでは `ros2 run` と `ros2 launch` の両方でノードを起動して診断を受信します。サービスのテストでは一時ディレクトリ内のファイルを使い、確認と削除の違い、多重実行の拒否、監視先が消失した後の復旧を検証します。

## 生成AIの使用用途

- スクリプトの添削・バグが発生しやすい箇所の指摘
- README及びLICENSEの添削
- テストスクリプトの添削

## ライセンス

Copyright (c) 2026 Kosei Onagawa

本リポジトリのコードは [MIT License](LICENSE) の下で公開します。SPDX 識別子は `MIT` です。
