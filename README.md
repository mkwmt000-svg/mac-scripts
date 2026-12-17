# mac-scripts

mac（Muse席）が日常運用で使う定型スクリプトの版管理用リポジトリ（非公開）。

- 正本はローカルの `~/workspace/tools/` で、このリポジトリは差分確認と巻き戻しのための写し。
- バイナリ、バックアップ（`.bak`）、テスト用ファイル、秘密情報を含む可能性のあるファイルは含めない。
- 更新はスナップショットpushで行う（削除・タグは扱わない）。

## 収録スクリプト

- `agent_exchange.py`
- `build_indexes.py` — 知識エリアの INDEX.md 自動生成
- `discord_batch.py` — Discord 複合操作の一括実行（再読検証つき）
- `drive_skill_library_sync.py`
- `memory_edge.py` — サブmemory接続運用（flag / verify / log-open / audit-data）
- `migrate_agent_rooms.py`
- `safe_commit.py`
- `seat_dashboard_snapshot.py` — 席ダッシュボード集約JSON生成
- `threads_follow.py`
- `mini-backup.sh`
- `mt4-mini.sh`
- `mt5-tester-run.sh`
- `mt5test-start.sh`
- `thinkpad-backup.sh`
