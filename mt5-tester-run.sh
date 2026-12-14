#!/usr/bin/env bash
# mt5-tester-run.sh: run an MT5 strategy test headlessly on the Mac mini's
# MT5Test (demo) terminal. On-demand since 2026-12-04 (decision 311):
# the forward lane (GoldFreq F4a) has ended and the terminal is NOT
# restored after a run; it starts only for a test and stays stopped.
#
# Recipe (verified 2026-11-29): the tester only starts when the terminal
# is launched inside the GUI session, so a one-shot LaunchAgent runs the
# MetaTrader 5.app Wine with /portable /config:<ini>. Plain SSH launches
# exit in ~1 s without testing. While the run flag exists, the
# mt5test-recovery-watch hook leaves MT5Test alone.
#
# Process identification is lsof-based (which terminal holds which log
# file open). ps command lines are NOT reliable here: Wine sometimes
# renders an MT5Test process with the main install's path, which broke
# pgrep-based stop detection on 2026-11-29.
#
# Completion detection (reworked 2026-12-06): three independent signals
# — (1) the "automatic testing finished" marker count in the Tester log
# rising above the pre-launch baseline, (2) a report .htm newer than the
# run flag, (3) a final reconciliation re-check of (1)+(2) after the
# terminal exits. The old single-signal count broke whenever the
# baseline was 0 (first run of the day): grep -c exits 1 on zero
# matches, so `|| echo 0` appended a second "0" and the baseline became
# the two-line string "0\n0", which made every -gt comparison fail; the
# finished poc_short_mini run (2026-12-04) was then misreported as
# "exited-without-finish". Counts are now sanitized to a single integer
# and summed across the launch-day and current-day logs so a run that
# crosses midnight still compares against the right files.
#
# Usage: mt5-tester-run.sh <ini-file-name in ~/MT5Test> [timeout-sec]
# The ini needs a [Tester] section with ShutdownTerminal=1.
# Prints a summary; exit 0 = test finished, 1 = failed/timeout.
set -uo pipefail

INI="${1:?usage: mt5-tester-run.sh <ini-name> [timeout-sec]}"
TIMEOUT="${2:-1200}"
SSH="ssh -F $HOME/workspace/ssh-mac/ssh_config macmini"
LABEL="com.muse.mt5-tester-run"
WINE="/Applications/MetaTrader 5.app/Contents/SharedSupport/wine/bin/wine"
PREFIX="/Users/manabu/Library/Application Support/muse.mt5test.wine"
MAINLOG="/Users/manabu/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/Program Files/MetaTrader 5/logs"

# PIDs holding today's or yesterday's MT5Test terminal log open.
TEST_PIDS="$SSH 'for d in \$(date +%Y%m%d) \$(date -v-1d +%Y%m%d); do lsof -t ~/MT5Test/logs/\$d.log 2>/dev/null; done | sort -un | tr \"\n\" \" \"'"
# PIDs holding the main (live) terminal's recent logs open.
MAIN_PIDS="$SSH 'for d in \$(date +%Y%m%d) \$(date -v-1d +%Y%m%d); do lsof -t \"$MAINLOG/\$d.log\" 2>/dev/null; done | sort -un | tr \"\n\" \" \"'"

cleanup_agent() {
  $SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null; rm -f ~/Library/LaunchAgents/$LABEL.plist" >/dev/null 2>&1 || true
}
restore_terminal() {
  # On-demand mode (2026-12-04, decision 311): the resident terminal and the
  # F4a forward lane have ended. The tester run self-terminates via
  # ShutdownTerminal=1; leave MT5Test stopped afterwards.
  echo "on-demand mode: MT5Test left stopped after the run"
}
fail() {
  echo "FAILED: $1"
  cleanup_agent
  $SSH 'rm -f ~/MT5Test/.tester-run-active' >/dev/null 2>&1 || true
  restore_terminal
  exit 1
}

# --- completion detection helpers (2026-12-06) ---
# count_finishes: total "automatic testing finished" markers across the
# launch-day and current-day Tester logs (deduped), as ONE clean
# integer; prints "?" when the mini cannot be reached. The remote side
# always exits 0 and the local side strips everything but digits, so a
# zero count can never corrupt the value the way `grep -c ... || echo 0`
# corrupted the old baseline.
count_finishes() {
  local out
  out="$($SSH "for d in \$(printf '%s\n%s\n' '$LAUNCH_DATE' \"\$(date +%Y%m%d)\" | sort -u); do iconv -f UTF-16LE -t UTF-8 ~/MT5Test/Tester/logs/\$d.log 2>/dev/null; done | grep -c 'automatic testing finished' || true" 2>/dev/null | tr -dc '0-9')"
  [ -n "$out" ] && { echo "$out"; return; }
  echo "?"
}
# report_seen: a report .htm newer than the run flag (touched in step 2,
# before launch) is an independent completion artifact of the tester.
report_seen() {
  [ -n "$($SSH 'find ~/MT5Test -maxdepth 1 -name "*.htm" -newer ~/MT5Test/.tester-run-active 2>/dev/null | head -1' 2>/dev/null)" ]
}

# 1. Precheck: ini exists. Snapshot the LIVE terminal's PIDs (lsof on its
#    logs): a stray duplicate of the main MT5 appeared during the first
#    packaged run (2026-11-29 19:23, cause unproven). Any main-terminal
#    PID that is new after the run gets killed in the restore phase;
#    PIDs that existed before the run are never touched.
$SSH "test -f ~/MT5Test/$INI" || fail "ini not found: ~/MT5Test/$INI"
MAIN_PIDS_BEFORE="$(eval "$MAIN_PIDS" 2>/dev/null || echo "")"

# 2. Flag + stop MT5Test (kill the PIDs holding its logs; wait up to ~50 s
#    — a freshly restored terminal can take >16 s to exit).
$SSH 'touch ~/MT5Test/.tester-run-active' || fail "cannot set run flag"
for pid in $(eval "$TEST_PIDS" 2>/dev/null); do
  $SSH "kill $pid" >/dev/null 2>&1 || true
done
stopped=0
for i in $(seq 1 25); do
  [ -z "$(eval "$TEST_PIDS" 2>/dev/null)" ] && { stopped=1; break; }
  sleep 2
done
[ "$stopped" = "1" ] || fail "MT5Test did not stop"

# 3. One-shot LaunchAgent in the GUI session.
$SSH "cat > ~/Library/LaunchAgents/$LABEL.plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$WINE</string>
    <string>Z:\Users\manabu\MT5Test\terminal64.exe</string>
    <string>/portable</string>
    <string>/config:Z:\Users\manabu\MT5Test\\$INI</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>WINEPREFIX</key>
    <string>$PREFIX</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/Users/manabu/mt5-tester-run.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/manabu/mt5-tester-run.log</string>
</dict>
</plist>
PLIST
# Baseline finish-marker count BEFORE launch: the Tester log is
# append-only per day, so a bare count would match earlier runs and end
# the wait instantly (this killed the first v040 run at its first poll,
# 2026-11-29). Only a count ABOVE the baseline belongs to this run.
# LAUNCH_DATE pins the launch-day log so a run crossing midnight still
# compares against the right files (count_finishes sums both).
LAUNCH_DATE="$($SSH 'date +%Y%m%d' 2>/dev/null | tr -dc '0-9')"
FINISHED_BASE="$(count_finishes)"
$SSH "plutil -lint ~/Library/LaunchAgents/$LABEL.plist >/dev/null && launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/$LABEL.plist" || fail "LaunchAgent bootstrap failed"

# 4. Poll for completion.
echo "tester running (ini: $INI, timeout: ${TIMEOUT}s)..."
STARTED=$(date +%s)
STATUS="timeout"
while :; do
  NOW=$(date +%s)
  [ $((NOW - STARTED)) -gt "$TIMEOUT" ] && break
  sleep 15
  OUT="$(count_finishes)"
  if [ "$OUT" != "?" ] && [ "$OUT" -gt "$FINISHED_BASE" ] 2>/dev/null; then
    STATUS="finished"
    break
  fi
  if report_seen; then
    STATUS="finished"
    break
  fi
  if [ -z "$(eval "$TEST_PIDS" 2>/dev/null)" ] && [ $((NOW - STARTED)) -gt 60 ]; then
    STATUS="exited-without-finish"
    break
  fi
done

# 5. Report tail + cleanup + stray check + restore.
echo "--- tester log tail ---"
$SSH 'iconv -f UTF-16LE -t UTF-8 ~/MT5Test/Tester/logs/$(date +%Y%m%d).log 2>/dev/null | tail -5' 2>/dev/null || true
echo "--- reports ---"
$SSH 'ls -t ~/MT5Test/*.htm 2>/dev/null | head -3' 2>/dev/null || true
# Final reconciliation: if the poll missed the finish (log-flush race,
# transient ssh failure), re-check both signals once now that the
# terminal has exited and the files are flushed.
if [ "$STATUS" != "finished" ]; then
  FINAL_COUNT="$(count_finishes)"
  if { [ "$FINAL_COUNT" != "?" ] && [ "$FINAL_COUNT" -gt "$FINISHED_BASE" ] 2>/dev/null; } || report_seen; then
    echo "NOTE: completion detected at final check (poll missed it)"
    STATUS="finished"
  fi
fi
cleanup_agent
$SSH 'rm -f ~/MT5Test/.tester-run-active' >/dev/null 2>&1 || true
echo "--- stray-duplicate check (live MT5) ---"
MAIN_PIDS_AFTER="$(eval "$MAIN_PIDS" 2>/dev/null || echo "")"
for pid in $MAIN_PIDS_AFTER; do
  case " $MAIN_PIDS_BEFORE " in
    *" $pid "*) ;;
    *) echo "NOTE: new main-terminal log holder pid $pid appeared during the run (report-only; NOT killed — a watchdog-restarted legitimate terminal looks identical to a stray, and the 2026-11-29 19:48 guard kill took the production terminal down)" ;;
  esac
done
echo "--- restoring MT5Test ---"
restore_terminal
[ "$STATUS" = "finished" ] && { echo "RESULT: finished"; exit 0; }
echo "RESULT: $STATUS"
exit 1
