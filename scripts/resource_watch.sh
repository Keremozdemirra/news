#!/usr/bin/env bash
# Runs beside a video step (publish.yml). 28 Dec 2026: three publish runs (08:10, 17:50, 18:11 UTC) stopped inside a video step, reached
# the job's limit and were force-ended five minutes later. The Commit step, `if: always()`, never ran and no log was kept, so the runner
# itself had stopped answering. Memory or disk running out can do that; no record says which. So: print both once a minute, and below
# the floor name the largest processes and end the largest build process. The step then fails, and the runner and its log stay.
set -u
mem_floor=${WATCH_MEM_FLOOR_MB:-1024}
disk_floor=${WATCH_DISK_FLOOR_MB:-1024}
every=${WATCH_SECONDS:-5}
meminfo=${WATCH_MEMINFO:-/proc/meminfo}
kill_with=${WATCH_KILL:-kill -KILL}
n=0
while :; do
  mem=$(awk '/^MemAvailable:/ { print int($2 / 1024) }' "$meminfo" 2>/dev/null)
  disk=$(df -Pm . | awk 'NR == 2 { print $4 }')
  procs=$(ps -eo pid=,rss=,comm= | sort -k2,2nr)   # names only: arguments are never printed
  low=
  [ -n "$mem" ] && [ "$mem" -lt "$mem_floor" ] && low=memory
  [ -n "$disk" ] && [ "$disk" -lt "$disk_floor" ] && low="${low:+$low and }disk"
  if [ -n "$low" ] || [ $(( n % 12 )) -eq 0 ]; then
    echo "watch $(date -u +%T) memory free ${mem:-?} MB, disk free ${disk:-?} MB; largest (pid KB name): $(echo "$procs" | head -5 | awk '{ printf "%s %s %s; ", $1, $2, $3 }')"
  fi
  if [ -n "$low" ]; then
    # never the runner's own processes: without them the log is lost, which is what this is here to prevent
    pid=$(echo "$procs" | awk '$3 ~ /^(ffmpeg|ffprobe|chrome|python|node|claude|whisper|cc1plus)/ { print $1; exit }')
    echo "::warning::runner low on $low; ending build process ${pid:-none found}"
    [ -n "$pid" ] && $kill_with "$pid"
  fi
  n=$(( n + 1 ))
  [ -n "${WATCH_ONCE:-}" ] && exit 0
  sleep "$every"
done
