#!/bin/bash
# Weekly backup of ThinkPad-local-only state (production MT5 profile/config,
# collector state) to the VM. Files are fetched one by one (the proxy breaks
# sustained transfers). Keeps the newest 4 dated folders.
set -u
DATE=$(date +%F)
DEST=~/workspace/backups/thinkpad/$DATE
mkdir -p "$DEST"
SSHCFG=~/workspace/ssh-mac/ssh_config
FAIL=0
fetch() { # $1 remote path, $2 local name
  if ! timeout 60 scp -F "$SSHCFG" "thinkpad:$1" "$DEST/$2" >/dev/null 2>&1; then
    echo "FAIL $1"; FAIL=1
  fi
}
DATA="C:/Users/user/AppData/Roaming/MetaQuotes/Terminal/D0E8209F77C8CF37AD8BF550E51FF075"
fetch "$DATA/config/common.ini" prod_common.ini
fetch "$DATA/config/terminal.ini" prod_terminal.ini
fetch "$DATA/config/accounts.dat" prod_accounts.dat
fetch "$DATA/config/servers.dat" prod_servers.dat
fetch "$DATA/config/settings.ini" prod_settings.ini
fetch "C:/ea-bridge/journal-state.json" journal-state.json
fetch "C:/ea-bridge/collector.py" collector.py
fetch "C:/MT5Demo/config/common.ini" demo_common.ini
LIST=$(timeout 90 ssh -F "$SSHCFG" thinkpad 'dir /s /b C:\Users\user\AppData\Roaming\MetaQuotes\Terminal\D0E8209F77C8CF37AD8BF550E51FF075\MQL5\Profiles\Charts | findstr /I "\.chr$"' 2>/dev/null | iconv -f CP932 -t UTF-8 2>/dev/null)
echo "$LIST" | while IFS= read -r line; do
  win=$(echo "$line" | tr -d '\r')
  [ -z "$win" ] && continue
  case "$win" in *deleted*) continue;; esac
  fwd=$(echo "$win" | sed 's/\\/\//g')
  rel=${fwd##*Charts/}
  flat=$(echo "$rel" | sed 's/\//__/g')
  timeout 60 scp -F "$SSHCFG" "thinkpad:$fwd" "$DEST/chart__$flat" >/dev/null 2>&1 || echo "FAIL chart $win"
done
ls -la "$DEST" > "$DEST/manifest.txt"
cd ~/workspace/backups/thinkpad && ls -d 20??-??-?? 2>/dev/null | sort -r | tail -n +5 | while read -r d; do rm -rf "$d"; done
echo "BACKUP_DONE $DATE fail=$FAIL files=$(ls "$DEST" | wc -l)"
