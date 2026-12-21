#!/bin/bash
# Run gvhmr_run.py on several job lists, one after the other, with a room check before each (track G, G2 "hmr").
#
# Runs ON THE CLUB PC (shared), copied there and started by tools/presenter_batch.py, so it needs neither the laptop
# nor the VPN while it runs. One job list = one speaker. Between speakers the GVHMR process ends (its GPU memory is
# freed) and the next one starts only when there is room for it; otherwise it waits and looks again every 5 min.
#
#   cd ~/bmcox2/GVHMR && bash gvhmr_queue.sh <min free RAM GB> <min free GPU GB> jobs_a.json [jobs_b.json ...]
# Ends with "[queue done]", also when it gives up after 24 h without room ("[room] gave up").
min_ram=$1; min_gpu=$2; shift 2
source .venv/bin/activate || exit 1
export TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1

room() {  # sets ram / gpu (free GB); true if both are enough. Unreadable values count as no room.
  ram=$(free -g | awk '/Mem:/{print $7}')
  gpu=$(nvidia-smi --query-gpu=memory.total,memory.used --format=csv,noheader,nounits | awk -F, '{print int(($1-$2)/1024)}')
  [ "${ram:-0}" -ge "$min_ram" ] && [ "${gpu:-0}" -ge "$min_gpu" ]
}

k=0; n=$#
for jobs in "$@"; do
  k=$((k + 1)); waited=0
  sleep 10  # let the previous process give its memory back
  until room; do
    [ $((waited % 60)) -eq 0 ] && echo "[room] $(date +%H:%M) list $k of $n waits: ${ram:-?} GB RAM, ${gpu:-?} GB GPU free"
    if [ $waited -ge 1440 ]; then echo "[room] gave up"; echo "[queue done]"; exit 1; fi
    sleep "${ROOM_POLL_S:-300}"; waited=$((waited + 5))
  done
  echo "[room] $(date +%H:%M) list $k of $n starts ($(basename "$jobs" .json)): $ram GB RAM, $gpu GB GPU free"
  nice -n 10 python gvhmr_run.py --jobs "$jobs"
done
echo "[queue done]"
