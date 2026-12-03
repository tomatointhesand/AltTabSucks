#!/usr/bin/env bash
# Starts wine-guard.ahk in a Wine game's prefix, on its wineserver, and returns at once (the guard
# runs in the background and exits by itself once the game and its launcher are gone).
#
#   run-wine-guard.sh WINE GAME.exe [WATCH.exe ...]
#
# WINE is the wine launcher the game runs on (the same build, or it can't reach the game's
# wineserver); WINEPREFIX must be set. For a LUG Helper sc-launch.sh, after its wineserver -k:
#   /path/to/alttabsucks/linux/wineguard/run-wine-guard.sh "$wine_path/wine" StarCitizen.exe "RSI Launcher.exe"
# Uses the portable AutoHotkey background input downloads (~/.local/share/alttabsucks/ahk),
# fetching it the first time. Its output goes to $XDG_STATE_HOME/alttabsucks/wine-guard.log.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
wine="${1:?usage: run-wine-guard.sh WINE GAME.exe [WATCH.exe ...]}"
shift
[ -n "${WINEPREFIX:-}" ] || { echo "run-wine-guard.sh: WINEPREFIX isn't set" >&2; exit 1; }

state="${XDG_STATE_HOME:-$HOME/.local/state}/alttabsucks"
mkdir -p "$state"
log="$state/wine-guard.log"

ahk="$(cd "$here/../bginput" && python3 -c 'import wine_target; print(wine_target.ensure_ahk())' 2>>"$log")" \
    || { echo "run-wine-guard.sh: no portable AutoHotkey (see $log)" >&2; exit 1; }

script="Z:$(printf '%s' "$here/wine-guard.ahk" | tr / '\\')"
echo "$(date '+%F %T') starting for $* in $WINEPREFIX" >>"$log"
WINEDEBUG=-all nohup "$wine" "$ahk" /ErrorStdOut "$script" "$@" >>"$log" 2>&1 </dev/null &
