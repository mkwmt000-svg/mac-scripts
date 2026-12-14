#!/usr/bin/env bash
# mini-backup.sh -- Mac mini の大切なファイルの控えを VM 側へ取る。
# 2026-11-29 作成（ユーザー指示で実装）。対象：
#   - くーちゃんの STATE.md（~/claude-work/STATE.md）
#   - ~/claude-work/share/（副設計台帳など、存在すれば）
#   - ハブ共有 /Users/manabu/agent-exchange/shared/（三者の正本）
# 保存先：~/workspace/backups/mini/<YYYY-MM-DD>/、14日より古い日付
# フォルダは回転で削除する（このバックアップ領域の中だけ）。
# 結果は JSON 1行で標準出力へ（ok / state_bytes / prev_state_bytes）。
set -uo pipefail

DEST_ROOT="$HOME/workspace/backups/mini"
TODAY="$(date +%F)"
DEST="$DEST_ROOT/$TODAY"
SSH_CFG="$HOME/workspace/ssh-mac/ssh_config"
mkdir -p "$DEST/claude-work" "$DEST/agent-exchange"

PREV_STATE=""
for d in $(ls -d "$DEST_ROOT"/20??-??-?? 2>/dev/null | sort | tail -3); do
  if [ -f "$d/claude-work/STATE.md" ] && [ "$d" != "$DEST" ]; then
    PREV_STATE="$(stat -c %s "$d/claude-work/STATE.md")"
  fi
done

ok=1
rsync -rt --timeout=180 -e "ssh -F $SSH_CFG" \
  macmini:claude-work/STATE.md "$DEST/claude-work/STATE.md" || ok=0
rsync -rt --timeout=180 -e "ssh -F $SSH_CFG" \
  macmini:claude-work/share/ "$DEST/claude-work/share/" 2>/dev/null || true
rsync -rt --timeout=300 -e "ssh -F $SSH_CFG" \
  macmini:/Users/manabu/agent-exchange/shared/ "$DEST/agent-exchange/shared/" || ok=0

STATE_BYTES=0
[ -f "$DEST/claude-work/STATE.md" ] && STATE_BYTES="$(stat -c %s "$DEST/claude-work/STATE.md")"
FILES="$(find "$DEST" -type f | wc -l | tr -d ' ')"

# rotation: delete date folders older than 14 days (backup area only)
find "$DEST_ROOT" -maxdepth 1 -type d -name "20??-??-??" -mtime +14 -exec rm -rf {} + 2>/dev/null || true

python3 -c '
import json, sys
ok = int(sys.argv[1]) == 1
print(json.dumps({"ok": ok, "date": sys.argv[2],
                  "state_bytes": int(sys.argv[3]),
                  "prev_state_bytes": int(sys.argv[4] or 0),
                  "files": int(sys.argv[5])}))
' "$ok" "$TODAY" "$STATE_BYTES" "${PREV_STATE:-0}" "$FILES"
[ "$ok" = "1" ]
