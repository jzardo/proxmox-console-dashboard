# Proxmox Console Dashboard

A full-screen, adaptive terminal dashboard for the local console of a Proxmox
VE host. It starts on `tty1` before login and turns an otherwise idle monitor
into a simple, glanceable view of infrastructure health.

```text
 PROXMOX // CONSOLE DASHBOARD                         pve01 | 14:32:18
 HOST UP 12d 04h // VMs 5/6 RUNNING // LINK eno1 1000 Mb/s // PROBES 2s

 + CONNECTIVITY / LATENCY / OPTIONAL HOSTS ---------------------------+
 | INTERNET [ ONLINE ]   DNS [ ONLINE ]   GATEWAY [ ONLINE ]          |
 +--------------------------------------------------------------------+
 | PROXMOX STORAGES    | LOCAL DISKS / SMART     | ZFS POOLS           |
 | usage and state     | health, temperature     | health and capacity |
 +--------------------------------------------------------------------+
 | HOST / CPU AND RESOURCES        | NETWORK / GATEWAY BANDWIDTH      |
 | CPU history                     | RX history                       |
 | RAM: used + cache + ZFS ARC      | TX history                       |
 +--------------------------------------------------------------------+
 | VIRTUAL MACHINES: status, CPU, RAM, uptime and network totals      |
 +--------------------------------------------------------------------+
 ALT+F2 LOCAL LOGIN                                      READ ONLY
```

## Why this exists

This project started for fun: how much useful situational awareness can fit on
the text console of a hypervisor?

It is also practical. Proxmox hosts often live in remote sites, branch offices,
small racks, labs and unattended locations. A nearby employee may not know
Linux or virtualization, but they can still report “Internet is red”, “the
gateway is offline” or “three out of four VMs are running.” No browser, API
token or authenticated session is needed just to understand the basics.

The dashboard is designed to be useful for:

- non-technical staff helping with first-line checks;
- remote sites and branch offices;
- homelabs, small server rooms and wall-mounted console displays;
- technicians who want a quick status view before logging in;
- anyone who thinks an idle text console deserves a little personality.

## Features

- full-screen `curses` TUI that adapts to wide and compact consoles;
- Internet status with ICMP and HTTPS fallback;
- automatic discovery and periodic refresh of the default gateway;
- direct health checks for every DNS server in `/etc/resolv.conf`;
- zero to three optional monitored hosts with labels and latency;
- smooth sliding CPU and stacked RAM history charts;
- separate RAM layers for non-reclaimable use, Linux cache and ZFS ARC;
- CPU temperature from CPU-specific Linux hwmon sensors;
- Proxmox storage usage and availability widgets;
- local disk SMART health, temperature and NVMe wear when available;
- ZFS pool health, allocation, capacity and last-scrub widgets;
- RX/TX history and live gateway-uplink utilization;
- Proxmox VM and LXC status, CPU, RAM, uptime and network totals;
- automatic physical-uplink and link-speed detection for Linux bridges;
- readable color palette for standard Linux 8/16-color consoles;
- no third-party Python packages and no stored credentials;
- local login preserved on `tty2` with `Alt+F2`.

## Requirements

- a Proxmox VE host using systemd;
- Python 3 with the standard `curses` module;
- standard Proxmox and Linux tools: `pvesh`, `lsblk`, `ip`, `ping`,
  `systemctl`, `dmesg` and `setterm`;
- `smartctl` and `zpool` are optional; their widgets degrade gracefully when
  SMART or ZFS is not present;
- root access for installation.

## Installation

Clone the repository on the Proxmox host and run the installer as root:

```bash
git clone https://github.com/jzardo/proxmox-console-dashboard.git
cd proxmox-console-dashboard
chmod +x install.sh uninstall.sh proxmox-console-dashboard
sudo ./install.sh
```

The installer:

1. backs up an existing installation;
2. reserves `tty1` for the dashboard;
3. explicitly enables a login prompt on `tty2`;
4. installs and starts `proxmox-console-dashboard.service`.

Press `Alt+F2` on a text console to reach the local login prompt. SSH access is
not changed.

## Configuration

Configuration lives at:

```text
/etc/default/proxmox-console-dashboard
```

Gateway, DNS servers, route interface, physical uplink and link speed are
autodetected. No site-specific settings are required.

### Optional monitored hosts

Configure up to three additional targets. Entries with an empty target are
hidden:

```bash
OPTIONAL_HOST_1_LABEL="Main datacenter"
OPTIONAL_HOST_1_TARGET="192.0.2.10"
OPTIONAL_HOST_2_LABEL="Branch router"
OPTIONAL_HOST_2_TARGET="branch-router.example.net"
OPTIONAL_HOST_3_LABEL=""
OPTIONAL_HOST_3_TARGET=""
```

Apply configuration changes with:

```bash
systemctl restart proxmox-console-dashboard.service
```

Optional overrides are available for unusual network layouts:

```bash
MONITOR_INTERFACE=""
LINK_CAPACITY_MBPS=""
```

Leave both empty for automatic detection.

Storage, disk and SMART data refresh every 15 seconds by default. This can be
changed independently from the one-second charts:

```bash
HARDWARE_INTERVAL=15
```

## Diagnostics

Test every data source without opening the TUI:

```bash
/usr/local/sbin/proxmox-console-dashboard --check
```

Inspect the service:

```bash
systemctl status proxmox-console-dashboard.service
journalctl -u proxmox-console-dashboard.service
```

## Console behavior

### Matrix screensaver

After five minutes without keyboard input, the console displays green ASCII
digital rain. Press any key to return; the wake key is consumed, including
Ctrl+C while the screensaver is active. Metrics and history keep updating in
the background. Resizing the terminal adapts the animation without waking it.
The animation works on the local Linux console and over SSH, with no extra
packages, and is limited to 10 frames per second.

Set the inactivity delay (seconds) in `/etc/default/proxmox-console-dashboard`:

```bash
SCREENSAVER_TIMEOUT=300
```

Use `0` to disable it. Invalid or negative values fall back to 300 seconds.
For installations retaining `/etc/default/proxmox-status-dashboard`, edit that
legacy file instead: it takes precedence unless `--config` or `DASHBOARD_CONFIG`
selects another file. Restart the dashboard service to apply changes.

This is a visual screensaver, not a security lock. A modifier key alone (such as
Shift) may not generate terminal input; press a letter, arrow or other normal
key. Ctrl+C still exits a dashboard launched over SSH when it is already awake.

### Optional render-progress watchdog

The watchdog is disabled by default. To enable it, for example:

```bash
RENDER_WATCHDOG_TIMEOUT=30
```

The value is in seconds: `0` disables it; otherwise use a finite value of at
least one second. Allow enough time for normal startup and refreshes. Invalid
or duplicate watchdog assignments prevent the TUI from starting. The watchdog
starts before curses setup
and is rearmed only after a dashboard or screensaver refresh completes. If no
refresh completes in time, the process is terminated by SIGALRM. This is a
failure exit, not graceful curses cleanup; a supervisor may restart the process
according to its own policy. `--check` does not use the watchdog.

Enabling it requires an unblocked SIGALRM with its default disposition and an
unused ITIMER_REAL; otherwise the TUI refuses to start. It detects a lack of
completed main-thread render progress, not stale collector data or physical
display visibility, and cannot guarantee recovery from uninterruptible kernel
stalls or an unscheduled process.

### Boot and logging

The installer adds a small systemd manager drop-in with `ShowStatus=no`, starts
the dashboard without waiting for the network or Proxmox cluster services, and
disables kernel/terminal console forwarding while the TUI owns `tty1`. This
prevents boot progress and late service messages from overwriting the screen.
Logging itself is not disabled: messages remain available in the journal. The
manager setting and console state are restored by the uninstaller.

The dashboard is read-only. It queries local Proxmox state but does not start,
stop or reconfigure VMs, containers or networking.

## Uninstall

```bash
/usr/local/sbin/uninstall-proxmox-console-dashboard
```

This disables the dashboard and restores the previous local-console state. The
installed files are retained for auditing or easy reinstallation.

## License

MIT. You may use, copy, modify, distribute and use this project commercially.
See [LICENSE](LICENSE).

Proxmox is a trademark of Proxmox Server Solutions GmbH. This community project
is not affiliated with or endorsed by Proxmox Server Solutions GmbH.
