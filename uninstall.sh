#!/usr/bin/env bash

set -euo pipefail

if (( EUID != 0 )); then
    echo "Run this uninstaller as root."
    exit 1
fi

systemctl disable --now proxmox-console-dashboard.service 2>/dev/null || true
systemctl unmask getty@tty1.service
systemctl daemon-reload

STATE_DIR="/var/lib/proxmox-console-dashboard"

if grep -qx 'enabled' "$STATE_DIR/getty-enabled-before-install.txt" 2>/dev/null; then
    systemctl enable getty@tty1.service 2>/dev/null || true
fi
if grep -qx 'active' "$STATE_DIR/getty-active-before-install.txt" 2>/dev/null; then
    systemctl start getty@tty1.service
fi

if grep -qx 'disabled' "$STATE_DIR/getty-tty2-enabled-before-install.txt" 2>/dev/null; then
    systemctl disable getty@tty2.service 2>/dev/null || true
fi
if grep -qx 'inactive' "$STATE_DIR/getty-tty2-active-before-install.txt" 2>/dev/null; then
    systemctl stop getty@tty2.service 2>/dev/null || true
fi

echo "Dashboard disabled. The local login is back on tty1."
echo "Installed files were kept for reinstallation or auditing."
