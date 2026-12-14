#!/bin/bash
# MT5Test (demo forward terminal) launcher — runs in the GUI domain via
# LaunchAgent com.muse.mt5test so Wine gets the display driver.
# Uses the dedicated prefix muse.mt5test.wine (separated from production).
export WINEPREFIX="$HOME/Library/Application Support/muse.mt5test.wine"
exec "/Applications/MetaTrader 5.app/Contents/SharedSupport/wine/bin/wine" "Z:\Users\manabu\MT5Test\terminal64.exe" /portable >> "$HOME/MT5Test/launch-agent.log" 2>&1
