#!/bin/bash
# Keep the laptop (Dell XPS 15) cool during long CPU builds (tools/beat2_batch.py): run the
# `balanced` power profile until the chassis gets hot, `power-saver` until it cools, repeat.
#
# Why: one core at full turbo always reads 100 C on this laptop (Intel's own limit, ignored here);
# what heats the machine is total power. balanced runs GMR ~3x faster than power-saver but the
# chassis climbs ~1 C per 10 s; cycling kept it at 51-64 C at ~3x power-saver speed (2026-10-18).
#   hot  = any chassis sensor (SODIMM / Ambient / Other / HDD) >= 65 C, or mean core >= 93 C for 60 s
#   cool = chassis <= 52 C and mean core <= 70 C
# On any exit (build done, crash, kill) it sets power-saver; restore with `powerprofilesctl set balanced`.
# Also run build workers single-threaded: OMP_NUM_THREADS=1 (numpy threads x workers pinned 100 C).
#
# Usage (detached, so it survives the terminal / a Claude Code restart):
#   setsid nohup bash tools/laptop_build_governor.sh > /tmp/governor.log 2>&1 < /dev/null &
# It exits by itself when no `tools/beat2_batch.py --spec` process is left (or none matching $GOVERNOR_PATTERN, a
# `pgrep -f` pattern, e.g. GOVERNOR_PATTERN="[o]vernight.sh" for another long CPU job). Don't stop it with
# `pkill -f governor`: that pattern matches the shell running pkill; use its PID.
#
# With Performance (2026-12-21, presenter shot filter): LEVELS is the ladder of profiles, slowest first. Hot = one step
# down, cool = one step up. Performance alone sits at 97-100 C here, so give it a short hot time and a rest:
#   LEVELS="power-saver balanced performance" EXIT_PROFILE=balanced TOP_CORE_HOT=90 TOP_HOT_S=20 TOP_CHASSIS_HOT=60 \
#     CORE_COOL=80 CHASSIS_COOL=56 REST_S=60 LOG_S=600 GOVERNOR_PATTERN="[p]resenter_shots_all.py" setsid nohup bash tools/laptop_build_governor.sh ...
# TOP_* = limits for the fastest profile only; below it the normal limits above apply (so power-saver stays an emergency
# brake: with one shared limit each Performance burst was followed by ~1 min of power-saver, slower than plain balanced).
# REST_S = least time in a profile before stepping up.
read -ra levels <<<"${LEVELS:-power-saver balanced}"
exit_profile=${EXIT_PROFILE:-power-saver}
core_hot=${CORE_HOT:-93}; hot_s=${HOT_S:-60}; chassis_hot=${CHASSIS_HOT:-65}
core_cool=${CORE_COOL:-70}; chassis_cool=${CHASSIS_COOL:-52}; rest_s=${REST_S:-0}; log_s=${LOG_S:-1800}
top_core_hot=${TOP_CORE_HOT:-$core_hot}; top_hot_s=${TOP_HOT_S:-$hot_s}; top_chassis_hot=${TOP_CHASSIS_HOT:-$chassis_hot}
trap 'powerprofilesctl set "$exit_profile"; echo "$(date +%T) governor exiting: $exit_profile"' EXIT
trap 'exit 1' INT TERM HUP

lvl=0; hot_since=0; cycles=0; last=$(date +%s); changed=$last; prev=$last
max_core=0; max_chassis=0; declare -A secs
current=$(powerprofilesctl get)
for i in "${!levels[@]}"; do [ "${levels[$i]}" = "$current" ] && lvl=$i; done
set_level() { powerprofilesctl set "${levels[$1]}" && lvl=$1 && changed=$now; hot_since=0; }
set_level "$lvl"

while true; do
  s=$(sensors 2>/dev/null)
  core=$(awk '/^Core [0-9]+:/ {gsub(/[+°C]/,"",$3); t+=$3; n++} END {if (n) print int(t/n)}' <<<"$s")
  chassis=$(awk '/^(SODIMM|Ambient|Other|HDD):/ {gsub(/[+°C]/,"",$2); if ($2+0>m) m=$2+0} END {if (m) print int(m)}' <<<"$s")
  now=$(date +%s)
  secs[${levels[$lvl]}]=$(( ${secs[${levels[$lvl]}]:-0} + now - prev )); prev=$now
  if [ -z "$core" ] || [ -z "$chassis" ]; then          # can't read sensors: be safe
    [ "$lvl" -ne 0 ] && set_level 0
  else
    [ "$core" -gt "$max_core" ] && max_core=$core
    [ "$chassis" -gt "$max_chassis" ] && max_chassis=$chassis
    ch=$core_hot; hs=$hot_s; xh=$chassis_hot
    [ "$lvl" -eq $((${#levels[@]} - 1)) ] && { ch=$top_core_hot; hs=$top_hot_s; xh=$top_chassis_hot; }
    if [ "$core" -ge "$ch" ]; then [ $hot_since -eq 0 ] && hot_since=$now; else hot_since=0; fi
    if [ "$chassis" -ge "$xh" ] || { [ $hot_since -ne 0 ] && [ $((now - hot_since)) -ge "$hs" ]; }; then
      [ "$lvl" -gt 0 ] && set_level $((lvl - 1))
    elif [ "$lvl" -lt $((${#levels[@]} - 1)) ] && [ "$chassis" -le "$chassis_cool" ] && [ "$core" -le "$core_cool" ] \
         && [ $((now - changed)) -ge "$rest_s" ]; then
      set_level $((lvl + 1)); cycles=$((cycles + 1))
    fi
  fi
  if ! pgrep -f "${GOVERNOR_PATTERN:-[t]ools/beat2_batch.py --spec}" > /dev/null; then echo "$(date +%T) job gone after $cycles cycles"; exit 0; fi
  if [ $((now - last)) -ge "$log_s" ]; then
    use=""; for l in "${levels[@]}"; do use+=" $l ${secs[$l]:-0}s"; done
    echo "$(date +%H:%M) $cycles cycles; ${levels[$lvl]}, core ${core}C (max ${max_core}), chassis ${chassis}C (max ${max_chassis});$use"
    last=$now; max_core=0; max_chassis=0; secs=()
  fi
  sleep 5
done
