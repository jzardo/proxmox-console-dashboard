# Contributing

Bug reports, portability notes and focused pull requests are welcome.

Please keep the dashboard:

- read-only toward Proxmox resources;
- usable without third-party Python packages;
- readable on standard Linux text consoles;
- adaptive at both `80x25` and wide-screen console sizes;
- free of site-specific addresses, credentials and hostnames.

Before opening a pull request, run:

```bash
python3 -m py_compile proxmox-console-dashboard
./proxmox-console-dashboard --check
bash -n install.sh
bash -n uninstall.sh
systemd-analyze verify proxmox-console-dashboard.service
```

