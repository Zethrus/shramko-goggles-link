# Linux launcher (DJI Goggles 3)

The Linux launcher runs from a checkout of this repository. It needs no USB driver: a udev rule gives your user
access to the goggles.

```bash
bash linux/setup.sh                                   # ffmpeg, adb, libusb, the venv, the udev rule
.venv/bin/python linux/goggles_link_linux.py --detect # read-only: is it the goggles, which firmware
.venv/bin/python linux/goggles_link_linux.py          # deploy the receiver and stream the screen
```

Only Goggles 3 are supported by this launcher. Integra and Goggles 2 go through the Windows program. The N3 is not supported.

## Read-only N3 hardware diagnostics

Connect only the N3 among DJI devices, power it on, and run this from the repository root as your
normal user. The command needs Python and `iproute2`. It works without ADB or a GPU.

```bash
python linux/n3_linux.py --hardware
```

The check reads Linux USB metadata, file permissions and local IPv4 addresses for the adapter
belonging to the N3. It omits the headset serial number. It never opens the USB device, sends
packets to the goggles, starts capture or changes network settings. USB write permission is
informational and isn't required for this check.

If the driver is `rndis_host` and carrier is up, allow automatic addressing to finish and rerun
the check. On our Omarchy setup with reported firmware `01.00.0600`, the link came up without an
IPv4 address. If automatic assignment repeatedly fails or leaves only a link-local address,
manual IPv4 assignment on the headset's PC adapter is a possible fallback. Check for subnet
conflicts first. The `--hardware` check never assigns addresses.

Exit code 0 means the N3 adapter has carrier and an IPv4 address beyond link-local. Code 1 means
the check is incomplete or a condition is missing. Neither result verifies firmware, routing,
headset reachability or live video support.

### Temporary N3 network test on Omarchy

Use this separate mode only after automatic addressing has had time to finish. Run it from a
desktop session with NetworkManager, `iproute2` and Arch's `python-dbus` installed. The launcher
uses the system Python for D-Bus even when you start it from a virtual environment.

```bash
python linux/n3_linux.py --network-test
```

The test leaves an existing IPv4 address beyond link-local alone. With no usable address, it
checks for conflicting routes and addresses, then asks NetworkManager for a checkpoint on the
identified N3 adapter only. Approve the desktop authorization prompt if shown. A changed
connection during authorization can require a retry.

The test creates a temporary profile for `192.168.60.1/24`, checks the connected route and
default routes, then immediately rolls back. No profile is saved to disk. NetworkManager drops
the temporary profile when the helper disconnects and has a 90-second checkpoint rollback timer
if the helper is killed. If restoration is unconfirmed, check the adapter in NetworkManager
and run `--hardware` again before retrying. The test never starts ADB or streams to the N3.

### N3 addressing observations

In a local test with an N3 reported to run `01.00.0600`, NetworkManager requested automatic IPv4
configuration. The USB adapter had carrier but received no packets during the observation period.
Temporarily assigning `192.168.60.1/24` to the PC side of that link gave Linux a connected route
to `192.168.60.0/24` and the host check passed. We checked for conflicting addresses and routes
first and kept the adapter out of the default routes. After reapplying the saved profile, the
active IPv4 method was automatic again, with no static address or temporary route left. The test
did not probe the headset or verify video.

The [Linux proposal in #112](https://github.com/AndriiShramko/shramko-goggles-link/issues/112#issuecomment-7680677086)
and [Bazzite research in #367](https://github.com/AndriiShramko/shramko-goggles-link/pull/367)
cover a different setup on `01.00.0900`. Recheck the adapter after USB reconnection.
[Issue #309](https://github.com/AndriiShramko/shramko-goggles-link/issues/309) reports a static
address left behind on Windows. Keep the Linux diagnostic read-only and avoid persistent changes
to a shared network profile.

## N3 local video test on Omarchy (Arch Linux, NVIDIA)

Run these from the repository root. The N3 test uses the PC only. It never opens USB, calls ADB, or
connects to a remote host. Firmware 01.00.0600 remains unverified and blocked for live video.
Skip the Goggles 3 setup script and udev rule for this test.

Use the system Python for the PipeWire helper. On Omarchy the desktop portal should be
`xdg-desktop-portal-hyprland`. The test uses FFmpeg with NVENC, FFprobe, GNU timeout and an NVIDIA driver.
The following Arch packages cover the video tools and portal dependencies if missing.

```bash
sudo pacman -S --needed ffmpeg coreutils python python-gobject gstreamer gst-plugins-base gst-plugin-pipewire xdg-desktop-portal xdg-desktop-portal-hyprland
```

```bash
python linux/n3_linux.py --check
python linux/n3_linux.py --selftest
```

The check queries the portal and encodes one generated frame. The self-test sends 360 synthetic
frames at a target of 1080p60 and 12 Mbit/s through the N3 sender to a localhost TCP receiver.
It checks frame boundaries, the first keyframe and the decoded H.264 frame count, dimensions and
absence of B-frames. The reported rate includes encoder startup. It does not measure headset latency.

For a **real monitor share**, launch Liftoff or Uncrashed and run the following separately for each game.
The portal lets you choose the monitor. Everything visible on it, including notifications, may be captured.

```bash
python linux/n3_linux.py --desktop
```

The test waits up to 65 seconds for the first frame, including monitor selection. It reports the input
resolution and startup time separately from the 360-frame transfer, normally about six seconds.
Decoding is checked after the transfer. The test keeps video in memory and discards
its temporary portal token. Check the game at 1920×1080 first. Compare fullscreen and windowed runs.
A passing count can include repeated images when a game runs below 60 fps.

For a 30-second flight benchmark, load the map first and start flying as soon as you share the monitor.

```bash
python linux/n3_linux.py --desktop --benchmark
```

This checks 1,800 output frames. Compare the time between frames at the local receiver, especially
the longest gap and the count over 50 ms. The 95th percentile (p95) shows the gap that 95% of
intervals fall below. The final frame waits for FFmpeg to close its output, so its gap is reported
separately from the in-flight statistics. GPU and encoder utilization are sampled once per second on NVIDIA GPU 0
when `nvidia-smi` is available. These percentages include other applications.
Use `--selftest --benchmark` for a generated pattern without sharing a monitor.

For development, use an isolated environment with the project's pinned Python libraries.

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python pyusb==1.3.1 pyzmq==26.4.0 pytest ruff
.venv/bin/python -m pytest -q tests/test_linux*.py tests/test_capture_pipewire.py tests/test_n3*.py
```

## X11 or Wayland

`echo $XDG_SESSION_TYPE` tells which session you are in.

- **X11:** the default grabber, `x11grab`, captures the screen. `--region WxH+X+Y` grabs one part of it.
- **Wayland** (default on recent KDE Plasma and GNOME): `x11grab` only sees XWayland and sends a **black picture**.
  The launcher therefore stops before anything starts, with one line that points to `--capture pipewire`. If
  you still want `x11grab`, give `--capture x11grab` and it runs.

## `--capture pipewire` (Wayland)

```bash
.venv/bin/python linux/goggles_link_linux.py --capture pipewire
```

The screen is shared through your desktop's screen-share portal (xdg-desktop-portal), as a video call shares it:

- On the **first run**, your desktop asks which screen to share. Pick one within 30 s. The choice is kept
  (a restore token in `~/.config/shramko-goggles-link/pipewire-restore-token`, readable only by you), so the next
  runs start without the dialog. To choose again, delete that file.
- Stopping the share from your desktop (the tray icon in KDE, the top bar in GNOME) ends the stream with one line.
  Cancelling the dialog does the same.
- `--region` does not apply (pick the screen in the dialog). `--zoom`, `--pan`, the encoders and their settings
  work as with `x11grab`. `--world` is not available with it yet.

It needs PyGObject and GStreamer's PipeWire plugin for the **system** `python3` (a small helper,
`linux/portal_capture.py`, runs under it; the venv stays as it is), and the portal with your desktop's backend:

| Distribution | Packages |
|---|---|
| Debian, Ubuntu | `python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-pipewire xdg-desktop-portal` + `xdg-desktop-portal-kde`, `-gnome` or `-wlr` |
| Fedora | `python3-gobject gstreamer1-plugins-base pipewire-gstreamer xdg-desktop-portal` + the backend |
| Arch | `python-gobject gst-plugins-base gst-plugin-pipewire xdg-desktop-portal` + the backend |

`bash linux/setup.sh --check-wayland` names what is missing on your system. It installs nothing; the full
`setup.sh` runs the same check at its end.

Checked so far (2026-12): KDE Plasma 6 on Wayland, NVIDIA (NVENC), up to the encoder. Not yet run with goggles,
and not yet on GNOME or with VAAPI.
