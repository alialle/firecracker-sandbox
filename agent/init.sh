#!/bin/sh
# Runs as PID 1 inside the guest. Minimal init: mount essential filesystems,
# then hand off to the vsock exec agent. If the agent dies, keep respawning
# it (defensive — normally the VM is torn down after one job anyway).
set -e

mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev 2>/dev/null || true

echo "[init] guest boot complete, starting agent"

while true; do
  python3 /agent/agent.py
  echo "[init] agent exited, respawning in 1s"
  sleep 1
done
