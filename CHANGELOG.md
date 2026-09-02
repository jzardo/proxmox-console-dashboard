# Changelog

## 1.2.0 - 2026-09-02

- add an adaptive Matrix-style ASCII screensaver after configurable keyboard inactivity;
- default to five minutes; set `SCREENSAVER_TIMEOUT=0` to disable;
- consume the wake key and return to the dashboard, including Ctrl+C while asleep;
- continue collecting metrics and chart history during the animation;
- handle terminal resizing without waking or losing history; limit animation to 10 FPS.

## 1.1.1 - 2026-08-27

- add a clear blank row between the CPU and RAM history charts;
- show CPU temperature from CPU-specific Linux hwmon sensors;
- show the last completed ZFS scrub, an active scrub percentage, or `NEVER`.

## 1.1.0 - 2026-08-27

- reserve tty1 earlier and suppress visual systemd boot status without losing journal logs;
- add Proxmox storage, local disk/SMART and ZFS pool widgets;
- replace the violet RAM chart with a subdued stacked used/cache/ZFS ARC view;
- keep the new hardware row adaptive on wide and compact consoles.

## 1.0.0 - 2026-08-25

- Initial public release.
- Adaptive full-screen console dashboard.
- Internet, DNS, gateway and optional-host probes.
- CPU, RAM, RX and TX history charts.
- VM and LXC resource table.
- Automatic gateway, DNS, uplink and link-speed discovery.
- Clean `tty1` output with local login preserved on `tty2`.
