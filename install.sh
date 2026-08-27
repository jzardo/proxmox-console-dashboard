#!/usr/bin/env bash

set -euo pipefail

if (( EUID != 0 )); then
    echo "Run this installer as root."
    exit 1
fi

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="/var/backups/proxmox-console-dashboard/$(date +%Y%m%d-%H%M%S)"
STATE_DIR="/var/lib/proxmox-console-dashboard"

for required in bash python3 ip ping pvesh lsblk systemctl dmesg setterm; do
    if ! command -v "$required" >/dev/null 2>&1; then
        echo "Missing dependency: $required"
        exit 1
    fi
done

mkdir -p "$BACKUP_DIR" "$STATE_DIR" /usr/local/share/doc/proxmox-console-dashboard /etc/systemd/system.conf.d

for destination in \
    /usr/local/sbin/proxmox-console-dashboard \
    /etc/default/proxmox-console-dashboard \
    /etc/systemd/system/proxmox-console-dashboard.service \
    /etc/systemd/system.conf.d/proxmox-console-dashboard.conf; do
    if [[ -e "$destination" ]]; then
        cp -a -- "$destination" "$BACKUP_DIR/"
    fi
done

if [[ ! -e "$STATE_DIR/systemd-manager-dropin-recorded" ]]; then
    if [[ -e /etc/systemd/system.conf.d/proxmox-console-dashboard.conf ]]; then
        cp -a -- /etc/systemd/system.conf.d/proxmox-console-dashboard.conf "$STATE_DIR/systemd-manager-dropin.previous"
    else
        : > "$STATE_DIR/systemd-manager-dropin-was-absent"
    fi
    : > "$STATE_DIR/systemd-manager-dropin-recorded"
fi

if [[ ! -e "$STATE_DIR/getty-enabled-before-install.txt" ]]; then
    systemctl is-enabled getty@tty1.service > "$STATE_DIR/getty-enabled-before-install.txt" 2>&1 || true
    systemctl is-active getty@tty1.service > "$STATE_DIR/getty-active-before-install.txt" 2>&1 || true
    systemctl is-enabled getty@tty2.service > "$STATE_DIR/getty-tty2-enabled-before-install.txt" 2>&1 || true
    systemctl is-active getty@tty2.service > "$STATE_DIR/getty-tty2-active-before-install.txt" 2>&1 || true
fi

install -o root -g root -m 0755 "$SOURCE_DIR/proxmox-console-dashboard" /usr/local/sbin/proxmox-console-dashboard
install -o root -g root -m 0644 "$SOURCE_DIR/proxmox-console-dashboard.service" /etc/systemd/system/proxmox-console-dashboard.service
install -o root -g root -m 0644 "$SOURCE_DIR/proxmox-console-dashboard-systemd.conf" /etc/systemd/system.conf.d/proxmox-console-dashboard.conf
install -o root -g root -m 0644 "$SOURCE_DIR/README.md" /usr/local/share/doc/proxmox-console-dashboard/README.md
install -o root -g root -m 0755 "$SOURCE_DIR/uninstall.sh" /usr/local/sbin/uninstall-proxmox-console-dashboard

if [[ ! -e /etc/default/proxmox-console-dashboard ]]; then
    install -o root -g root -m 0644 "$SOURCE_DIR/proxmox-console-dashboard.conf" /etc/default/proxmox-console-dashboard
else
    echo "Existing configuration preserved: /etc/default/proxmox-console-dashboard"
fi

systemctl daemon-reload
systemctl daemon-reexec
systemctl mask --now getty@tty1.service
systemctl enable --now getty@tty2.service
systemctl enable --now proxmox-console-dashboard.service

echo "Dashboard installed on tty1. Use Alt+F2 for a local login."
echo "Installation backup: $BACKUP_DIR"
systemctl --no-pager --full status proxmox-console-dashboard.service || true

