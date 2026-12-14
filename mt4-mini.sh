#!/usr/bin/env bash
# mt4-mini.sh -- Mac mini 上の MT4 (Wine, MetaTrader 4.app) を必要な時だけ
# SSH 経由で起動・停止・状態確認するオンデマンド操作スクリプト。
# 2026-11-29 作成（ユーザー指示「MT4 を必要な時だけ起動」を実装）。
# MT4 は常駐させない前提。天と地の検証などで要る時だけ start し、
# 終わったら stop する。取引・設定変更は一切しない。
set -uo pipefail

SSH="ssh -F $HOME/workspace/ssh-mac/ssh_config macmini"
PATTERN='MetaTrader 4\\terminal\.exe'

remote_status() {
  $SSH "pgrep -f '$PATTERN' >/dev/null 2>&1 && echo RUNNING || echo STOPPED"
}

case "${1:-status}" in
  start)
    if [ "$(remote_status)" = "RUNNING" ]; then
      echo "MT4 は既に起動しています"
      exit 0
    fi
    echo "MT4 を起動します..."
    $SSH 'open -a "MetaTrader 4"'
    for i in $(seq 1 30); do
      sleep 2
      if [ "$(remote_status)" = "RUNNING" ]; then
        echo "MT4 が起動しました"
        exit 0
      fi
    done
    echo "MT4 の起動を確認できませんでした" >&2
    exit 1
    ;;
  stop)
    if [ "$(remote_status)" = "STOPPED" ]; then
      echo "MT4 は止まっています"
      exit 0
    fi
    $SSH "pkill -f '$PATTERN'"
    for i in $(seq 1 15); do
      sleep 2
      if [ "$(remote_status)" = "STOPPED" ]; then
        echo "MT4 を停止しました"
        exit 0
      fi
    done
    echo "MT4 の停止を確認できませんでした" >&2
    exit 1
    ;;
  status)
    echo "MT4: $(remote_status)"
    $SSH 'ls -t "$HOME/Library/Application Support/net.metaquotes.wine.metatrader4/drive_c/Program Files (x86)/MetaTrader 4/logs/"*.log 2>/dev/null | head -1'
    ;;
  *)
    echo "usage: $0 {start|stop|status}" >&2
    exit 2
    ;;
esac
