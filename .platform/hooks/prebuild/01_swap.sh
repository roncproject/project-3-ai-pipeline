#!/bin/bash
# Elastic Beanstalk prebuild hook: make sure the instance has a swap file.
# Safety net so an OOM kill on the t3.medium cannot take Project 1 down with it.
# Idempotent: does nothing if swap is already active. Size via P3_SWAP_MB (default 2048).
set -eu

SWAP_FILE=/swapfile
SWAP_MB="${P3_SWAP_MB:-2048}"

if [ "$(swapon --noheadings --show | wc -l)" -gt 0 ]; then
    echo "[swap] swap already active - nothing to do"
    exit 0
fi

if [ ! -f "$SWAP_FILE" ]; then
    echo "[swap] creating ${SWAP_MB} MB swap file at $SWAP_FILE"
    dd if=/dev/zero of="$SWAP_FILE" bs=1M count="$SWAP_MB" status=none
    chmod 600 "$SWAP_FILE"
    mkswap "$SWAP_FILE" >/dev/null
fi

swapon "$SWAP_FILE"
grep -q "^$SWAP_FILE " /etc/fstab || echo "$SWAP_FILE none swap sw 0 0" >> /etc/fstab
sysctl -w vm.swappiness=10 >/dev/null   # prefer RAM, use swap only under pressure
echo "[swap] enabled: $(swapon --noheadings --show)"
