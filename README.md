# Slimhub

**The living-room interface for your home server.**

Slimhub turns an Ubuntu machine connected to a TV into a coherent home hub: media, photos, storage and system care
share one calm, remote-first interface. It boots straight to the big screen, needs no desktop environment, and keeps
the complexity of a server quietly in the background, visible when it matters and out of the way when it does not.

![Slimhub home screen](docs/img/carousel.jpg)

## Screenshots

| Grid layout | List layout |
|---|---|
| ![Home screen, grid layout](docs/img/grid.jpg) | ![Home screen, list layout](docs/img/list.jpg) |
| **Server status** | **Personalisation** |
| ![Settings, server status](docs/img/system.jpg) | ![Settings, home screen appearance](docs/img/screen.jpg) |

### Storage and RAID

| Array health | Choosing a RAID level |
|---|---|
| ![Disks and RAID overview](docs/img/raid.jpg) | ![RAID level selection](docs/img/raid-create.jpg) |

### Backups

| What to protect, and how often | Backup in progress |
|---|---|
| ![Backup data and schedule](docs/img/backup-setup.jpg) | ![Backup progress](docs/img/backup-progress.jpg) |

<sub>Captured in the built-in demo mode with sample data.</sub>

## Features

- **Three menu layouts** — carousel, list, grid (paged, 8 tiles per page with edge arrows and page dots);
  endless scrolling; deterministic keyboard / TV-remote navigation. Arrows follow logical rows and zones (including settings tabs and grouped controls) instead of
  jumping to the nearest pixel.
- **Shortcuts** for installed programs (found via `.desktop` files, incl. Flatpak and Snap) and for any URL —
  as a Firefox tab or a separate chrome-less window (built-in WebKit; remote arrows move between page elements, 175 % zoom, play/pause and track keys control music sites). Each app gets its own sway workspace and keeps running
  in the background; `Home` brings you back.
- **Cinema for Jellyfin** — the “Кинотеатр” tile opens a remote-friendly Jellyfin shell: sign-in with Quick Connect,
  movies, TV shows and collections as a list with a detail card, cast and file info, search by title, description or actor, sorting and filters, next-episode autoplay;
  playback in mpv (direct play, hardware decoding, own TV controls, pauses when you leave it) with watch progress reported back to Jellyfin.
- **Runtipi integration** — installed apps appear as shortcuts automatically, with launcher-style icons;
  hidden apps can be restored from the “New tile” dialog.
- **Shortcut editor** — add programs or web UIs, choose an icon, reorder or hide tiles (shortcuts are hidden, not deleted); placeholders for
  popular apps fill the home screen until the real app is installed.
- **Live system panel** — CPU load and temperature, memory, system disk, ZFS or mdadm RAID health,
  LAN/Wi-Fi link, internet reachability, AdGuard VPN status and toggle, Docker container list.
- **Backups** — Settings → System → Backups: encrypted, versioned restic backups of Slimhub settings, Runtipi apps and
  their databases, photos and files to the RAID, a USB drive or the cloud (Google Drive, OneDrive, WebDAV, SFTP, S3 and more), on a schedule, with a recovery key and restore of
  everything or selected apps.
- **Network folders (SMB)** — Settings → System → Network folders: share the media library or any folder with computers
  and phones in the home network; users, per-folder rights and a 30-day recycle bin, all set up with the remote.
- **Faster app start** — Settings → System → Resources, five levels from Off to Maximum: caches Cinema posters and
  Photos thumbnails in advance and keeps the most used kiosks, Cinema and Photos loaded in hidden windows, so they
  appear instantly; guarded by free-memory limits.
- **Power consumption and cost** — watts at the wall right now from an averaged model (CPU from the RAPL energy counter
  when available, about ±15 %), a 24-hour chart, a breakdown (CPU, drives by activity, motherboard and memory by CPU load), kWh and cost for the last day and a
  monthly/yearly forecast from the 12-month average, at your price per kWh.
- **Wi-Fi from the launcher** — list of nearby networks, connect with a password (on-screen keyboard), forget saved
  networks; NetworkManager manages only the Wi-Fi adapter, the wired network is left alone.
- **On-screen keyboard for every app** — `slimhub-osk`, a Wayland input method: appears in text fields of the
  launcher, Firefox and kiosk windows, types straight into the field, works with remote arrow keys,
  hides itself when you type on a physical keyboard (ru/en/de, symbols, number pad).
- **TV remote over HDMI-CEC** — with a Pulse-Eight USB-CEC adapter the TV remote drives the launcher and apps;
  the adapter is detected automatically when plugged in.
- **Voice search** — press the microphone button on a Bluetooth remote (e.g. G20S Pro) and say “find Interstellar”,
  “show funny cats on YouTube” or “open sound settings”; speech is recognized on the server (Parakeet TDT v3), nothing is
  sent to the cloud, components update themselves with a self-test and rollback;
- **Screen care** — dims after inactivity (with a clock overlay), turns the display off via DPMS (`swayidle`),
  never during video playback.
- **Themes and wallpapers** — three color themes, built-in backgrounds, your own images.
- **Power** — restart launcher, reboot, shut down (polkit rule, no password prompt).
- **Multilingual** — the launcher UI and the core messages (command errors, VPN states, storage and weather
  descriptions, container uptime) are available in English, Russian and German; switch in
  Settings → Display → Interface language, or set the default with `config.json → language` or `SLIMHUB_LANG`.
- **Small footprint** — Python + GTK4 + WebKitGTK, runs natively under the sway compositor; works offline.

## Quick start

On Ubuntu Server 24.04 or 26.04 LTS, minimized install (autologin on tty1 is enabled by default, `--no-autologin` disables it):

```bash
git clone https://github.com/trpromin/slimhub.git
cd slimhub
sudo ./install.sh
sudo reboot
```

Recommended hardware (not a minimum, but what makes it smooth and comfortable): an 8th gen Intel Core i3 or newer with
built-in graphics (hardware HEVC and VP9 decoding, near-instant speech recognition), 8 GB of DDR4 and a 64 GB SSD for the
system and apps; keep movies and photos on separate drives.

Try the UI on any computer without installing: open `slimhub/web/index.html` in a browser (demo mode with sample data).

## Documentation

Full documentation (Russian): [docs/README.md](docs/README.md)

| | |
|---|---|
| [Overview](docs/01-overview.md) | What Slimhub is and how the screen is organised |
| [Installation](docs/02-installation.md) | Requirements, `install.sh` options, update, removal |
| [Usage](docs/03-usage.md) | Remote/keyboard control, shortcuts, every settings tab, language |
| [Configuration](docs/04-configuration.md) | `settings.json`, `config.json`, default shortcuts, sway, 4K, keyboard layout |
| [Integrations](docs/05-integrations.md) | RAID, Docker, AdGuard VPN, weather, power, display sleep |
| [Architecture](docs/06-architecture.md) | Components, workspaces, JS ↔ Python bridge, multilingual core, repository layout |
| [Development](docs/07-development.md) | Demo mode, dev run, tests, navigation model, adding translations |
| [Troubleshooting](docs/08-troubleshooting.md) | Logs and common problems |
| [Cinema](docs/11-cinema.md) | Jellyfin on the TV: Quick Connect, library, search, mpv player |
| [Music](docs/18-music.md) | Yandex Music on the TV (unofficial API): sign-in with a code from the phone, collections, favourites, search, family profiles, background playback |
| [TV](docs/19-tv.md) | Live TV channels from iptv-org lists or your own m3u link: countries, favourites on digit keys, stream choice and fallback |
| [Photos](docs/12-photos.md) | Immich on the TV: QR sign-in from the phone, photos by month, shared and hideable albums, full-screen viewer, slideshow |
| [Backups](docs/13-backup.md) | Scheduled copies to RAID, a USB drive or the cloud, recovery key, restore |
| [Files and USB drives](docs/15-files.md) | Browse a USB drive on the TV, play and view files, copy them to the server |
| [Network folders](docs/14-shares.md) | SMB shares set up from the TV: users and rights, recycle bin, connecting from computers and phones |
| [Voice assistant](docs/18-voice.md) | The microphone button on the remote: movies, YouTube, settings search, volume, TV and receiver power; on-device speech recognition |
| [Roadmap](docs/10-roadmap.md) | Planned work |

## Contact and contributing

Bug reports, wishes and plugins are welcome: [SECURITY.md](SECURITY.md) says where to write, how to report a security
problem and how your plugin can become part of this repository.

## License

GPL-3.0 — see [LICENSE](LICENSE). Bundled third-party files: Preact + htm (MIT), Inter and Manrope fonts (SIL OFL 1.1),
licenses next to the files in `slimhub/web/vendor` and `slimhub/web/fonts`.
