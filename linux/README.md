# Linux launchers

## Goggles N3 on Omarchy

For local tests, run this from the repository root with the firmware version shown in
**Settings > About**. The menu opens without starting a test or accessing a device.

```bash
python linux/n3_linux.py --menu --n3-firmware 01.00.0600
```

Choose **1** for the read-only compatibility report. It checks video dependencies and
the N3 USB adapter independently, so you can still check the PC with the goggles unplugged.
The version comes from your command. Omit `--n3-firmware` if you don't know it. To run
the same report without opening the menu, replace `--menu` with `--report`. Exit code 0
means both host checks passed. Exit code 1 means at least one check was incomplete.
**Live N3 video remains disabled on Linux regardless of the report.**

Choose **4** to test generated video. For Liftoff or Uncrashed, load a map first, then
choose **5** for a six-second monitor share or **6** for a 30-second benchmark. The
portal asks which monitor to share. The whole monitor is visible to the local test.
Options **8** and **9** can temporarily change the N3 adapter's IPv4 settings. Both require
typing `TEST`. Option **8** checks the host route. Option **9** also pings the N3.
See the [network test](#temporary-n3-network-test-on-omarchy) before using either.
Choose **10** to [test automatic video recovery](#automatic-recovery-on-localhost) with generated frames.
Choose **11** for [recovery during a simulator flight](#recovery-during-a-simulator-flight).
Choose **12** for the [five-minute endurance benchmark](#five-minute-endurance-benchmark).

To add the menu to **Super + Space**, run the following from the checkout on Omarchy.
Adjust the version for your goggles. Repeat if the checkout moves or the firmware changes.

```bash
omarchy tui install "Goggles Link N3" \
  "/usr/bin/python3 -I \"$PWD/linux/n3_linux.py\" --menu --n3-firmware 01.00.0600" \
  tile "$PWD/packaging/icon/shramko-goggles-link.png"
```

Remove the shortcut with `omarchy tui remove "Goggles Link N3"`. Skip the Goggles 3 setup
below for N3 tests. See [N3 video dependencies](#n3-local-video-test-on-omarchy-arch-linux-nvidia)
if the PC check fails.

## DJI Goggles 3

The Linux launcher runs from a checkout of this repository. It needs no USB driver: a udev rule gives your user
access to the goggles.

```bash
bash linux/setup.sh                                   # ffmpeg, adb, libusb, the venv, the udev rule
.venv/bin/python linux/goggles_link_linux.py --detect # read-only: is it the goggles, which firmware
.venv/bin/python linux/goggles_link_linux.py          # deploy the receiver and stream the screen
```

Only Goggles 3 are supported by this launcher. Integra and Goggles 2 go through the Windows program. The N3 is not supported.

## Can an N3 on 01.00.0600 display a simulator from Omarchy?

**Live video is unverified and the project blocks it on this firmware.** The version in this
assessment was reported by the owner. Linux identifies the headset model from USB metadata.
It does not read the installed firmware version.

| Check | Result | What remains unknown |
|---|---|---|
| Hyprland capture, RTX 3060 NVENC and N3 framing | Two [five-minute Liftoff flights](#liftoff-endurance-results) each delivered all 18,000 1080p frames to localhost without a restart. [Four deliberate resets](#liftoff-reset-comparison) each reproduced pauses at the PipeWire source. | Exact origin of the source pauses, Uncrashed recovery, headset decoding, visible frame rate and motion-to-display latency |
| N3 USB identification | Linux recognized the N3 and bound the RNDIS driver. | Whether the headset accepts this video stream |
| USB networking with temporary IPv4 | The N3 answered 12 of 12 pings in each of [two five-minute Liftoff tests](#check-n3-connectivity-during-a-simulator-flight). The revised helper verified restoration after DHCP retries. | Video receiver availability and display recovery after a stream |
| [Stock N3 Album](N3_RECEIVER.md#can-album-index-a-pc-generated-mp4) | With USB disconnected, the N3 played three six-second 1080p60 H.264 clips from microSD. The pattern, Liftoff flight and [reconnect clip](N3_RECEIVER.md#replaying-a-recovered-h264-stream-in-album) all played through. Early exit, immediate replay and menu controls worked on the third clip. | Displayed frame rate, live input and stream recovery |
| [0600 HTTP reader under QEMU](N3_RECEIVER.md#can-the-0600-library-decode-http-before-the-sender-finishes) | The archived FFmpeg library decoded the first picture while the sender was running. All 360 Liftoff pictures matched the saved flight. | A way to select a live PC source, display performance and recovery on the headset |
| [Bundled C receiver](#simulate-liftoff-resets-through-the-c-receiver) | All 1,800 generated PipeWire frames reached the simulated display on the PC through four clusters of pauses. | Whether this receiver can decode and display live video on `0600` |
| [0600 Assistant cache](N3_RECEIVER.md#verified-0600-assistant-cache) | The reconstructed system image matched the recorded hash. Its libraries export all 17 DJI functions and match all 56 versioned Android imports. | Runtime loading, buffer and callback compatibility, visible video and recovery |

Two separate constraints apply. The [firmware table](../orchestrator/n3_firmware.py) marks
`0600` as partial because a PC driver issue interrupted an earlier test. The
[main launcher](../shramko_goggles_link.py) refuses it before device access. Only `0400`
and `0900` have picture reports accepted by that experimental path. Separately, the
[Linux N3 tool](n3_linux.py) sends video only to a local test receiver on **every** firmware.
Changing firmware alone would not enable Linux streaming.

**Keep 0600 if the reason to upgrade is this Linux port.** The
[0900 gameplay report](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7942085600)
used Windows. The [0600 report](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412006100)
used a different HEVC receiver. Neither establishes stock display recovery
after an interrupted session with this Linux sender. Even a one-picture
test would require changing which process controls the display.
[DJI's 0900 release notes](https://dl.djicdn.com/downloads/DJI_Goggles_N3/20260326/DJI_Goggles_N3_Release_Notes_EN.pdf)
warn that flight settings may reset. A 0600 refresh or a cached package
does not establish that Assistant 2 will offer 0600 after an upgrade.

### Which receiver would be needed?

**No supported live PC input was found for stock 0600.**
[DJI's N3 support page](https://www.dji.com/support/product/goggles-n3)
explicitly excludes flight simulators. It gives no firmware-specific exception.
The [N3 0600 release notes](https://dl.djicdn.com/downloads/DJI_Goggles_N3/20251030/DJI_Goggles_N3_Release_Notes_EN.pdf)
list Neo 2 support and fixes. The restart advice covers firmware updates.
There is no PC video input or recovery procedure for a lost stream in that entry.

| Candidate | What it carries |
|---|---|
| USB-C, HDMI | [DJI's N3 FAQ](https://www.dji.com/goggles-n3/faq) describes live sharing from the goggles to a phone and rules out direct HDMI input. |
| DJI Virtual Flight | [DJI's supported devices](https://support.dji.com/help/content?customId=01700008917&lang=en&re=US&spaceId=17) exclude goggles on Windows and omit the N3 on mobile. |
| DLNA casting | [GoggleCast](https://github.com/beaver-fpv/GoggleCast) excludes the N3 from its compatibility list. The 0600 cache has the DLNA player mode disabled. |
| Audience mode | The [N3 manual, sections 5.4–5.5](https://dl.djicdn.com/downloads/DJI_Goggles_N3/DJI_Goggles_N3_User_Manual_en.pdf#page=20) describes receiving a nearby pilot's broadcast for the same aircraft model. The PC connection is for exporting recordings. |
| HTTP over USB networking | The [archived decoder test](N3_RECEIVER.md#can-the-0600-library-decode-http-before-the-sender-finishes) used a client that requested video. The stock menus have no known way to make that request. A working IP address alone cannot start playback. |
| O4 Air Unit or O4 Air Unit Pro | [N3 firmware 0300](https://dl.djicdn.com/downloads/DJI_Goggles_N3/20250109/DJI_Goggles_N3_Release_Notes_EN.pdf) added support for these camera links. [DJI's O4 documentation](https://www.dji.com/support/product/o4-air-unit) excludes other camera brands and provides no PC video input procedure. |
| Album | A completed Liftoff MP4 played from microSD after USB disconnection. The [0600 media configuration check](N3_RECEIVER.md#which-stock-media-configurations-did-we-check) found no selectable live PC source. |

Keep the current firmware and avoid buying an O4 unit as a PC video adapter.
For a direct live test we need a receiver that accepts the PC's video on
0600 and a verified way to return control to the DJI display after a disconnect.
The [disconnect test](N3_RECEIVER.md#what-recovers-after-a-broken-http-connection)
verified new video frames in an isolated decoder. It cannot confirm a
picture or working controls on the physical N3.

This project bundles [OpenN3Display v0.4.2's receiver](../goggles-mods/dist-n3-video0/README.md).
That program has to be running on the goggles before the sender can
deliver frames. An ICMP reply gives no information about whether that program is running.
The [pinned upstream release](https://github.com/nitinbngowda/OpenN3Display/tree/38f6c0dcd09d975707f760bfec55e35827adbafa)
documents Windows and N3 firmware `01.00.0900`. Its [receiver source](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c)
selects H.264 and loads `libduml_hal.so` and `libduml_vcodec.so` for hardware decoding
and display. Its output path uses NV12 frame buffers and the VIDEO0 display plane.

**Keep H.264 for the bundled receiver.** The [offline comparison](#test-the-bundled-receivers-frame-reader)
found two independent obstacles to switching codecs. The sender needs to recognize HEVC
frame boundaries, and the receiver needs to recognize HEVC keyframes before it will submit
the stream. Even with both changes, the receiver would still have to select and initialize
an HEVC decoder and present its output on the target firmware. The decoder configuration
structure names an HEVC mode, but this build always selects AVC (H.264).
The [PC simulation](#test-hevc-recovery-on-the-pc) recognizes both HEVC frame
boundaries and keyframes without changing the sender or bundled receiver.
The [0600 HEVC analysis](N3_RECEIVER.md#what-can-0600-decode-and-display-with-hevc)
traces the stock decoder and shows which parts of playback passed on the PC.

The [Omarchy integration assessment](N3_RECEIVER.md#omarchy-integration-decision-after-the-liftoff-tests)
separates the real flight results from the simulated receiver tests. It covers
the 0600 and 0900 library evidence, startup timing and what remains to verify on the N3.

### How to interpret the community reports

- A [tester saw a picture on 0600](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7393582627)
  using modified goggles and a different receiver. The [demo log](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412006100)
  and [maintainer's interpretation](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412233332)
  point to H.265 on the Windows sender. The [archived report](../docs/research/n3/plisek98/REPORT.md)
  lists both sender codecs, describes an OMX VC8000D AVC decoder and mentions two display
  paths. It leaves the active decoder and display path unconfirmed. The listed bitrate
  ceiling of 40 Mbit/s is a setting, with no sustained throughput measurement.
  [PR #80](https://github.com/AndriiShramko/shramko-goggles-link/pull/80#issuecomment-7458091109)
  included the report only. [Reviewers raised concerns about leftover files](https://github.com/AndriiShramko/shramko-goggles-link/pull/206#issuecomment-7499007728).
- The [0600 player study](../docs/research/n3/N3_0600_DECODING_PLAYER.md) found AVC and HEVC
  references in archived player files. The supported live input format and restoration
  of the shared player after use remain unknown. The [Bazzite report](https://github.com/AndriiShramko/shramko-goggles-link/pull/367)
  tested setup and teardown on `0900` without a running video receiver. Neither established
  a live picture on this combination of hardware, firmware and software.
- The [0400 picture report](https://github.com/AndriiShramko/shramko-goggles-link/issues/293)
  covers a Windows test build. The four open PRs returned by an N3 search on 2026-12-21
  ([#316](https://github.com/AndriiShramko/shramko-goggles-link/pull/316),
  [#371](https://github.com/AndriiShramko/shramko-goggles-link/pull/371),
  [#427](https://github.com/AndriiShramko/shramko-goggles-link/pull/427) and
  [#429](https://github.com/AndriiShramko/shramko-goggles-link/pull/429)) covered translations,
  Goggles 3 color adjustment and documentation. None reported a picture on `0600`.

### What would justify revisiting support?

Look for a reproducible report naming the N3 firmware, Linux environment, project revision
and receiver build. It should confirm that the current H.264 path displays a moving picture
inside the goggles, measure frame delivery and latency, and verify the normal DJI display
returns after a clean stop, loss of the PC connection and restart. A Linux integration would
also have to coordinate capture, the headset session and cleanup. Until then, keep the
firmware restrictions in place and use the host tests below.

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

When Linux exposes both fields, the check reports how many USB configurations
the goggles advertise and the value of the active configuration. The value
is an identifier. On the [tested 0600 headset](N3_RECEIVER.md#can-0600-present-usb-networking-without-storage),
all eight interfaces belonged to the only advertised configuration.
Unmounting the card left both networking and USB storage present. The
diagnostic never switches configurations.

If the N3 exposes USB storage, the check compares its disk and partition
numbers with `/proc/self/mountinfo`. It reports direct mounts visible to
the current process without opening files on the card or printing mount
paths. A missing mount in this view cannot rule out other mount namespaces,
indirect mounts or a later automount. Check your file manager and unmount
any N3 volumes before disconnecting or powering off.

On [one 0600 headset](N3_RECEIVER.md#stock-playback-on-the-owners-n3),
the RNDIS link came up without manually enabling OTG. Album stayed greyed
out over USB even after unmounting the card, both with and without the
red OTG text. The adapter had no IPv4 address in either test.
Unplugging restored Album without a restart. The [0600 firmware checks](N3_RECEIVER.md#why-did-album-stay-grey-after-unmounting-on-linux)
show that the goggles unmount the card locally before sharing it with the PC.

If the driver is `rndis_host` and carrier is up, allow automatic addressing to finish and rerun
the check. On our Omarchy setup with reported firmware `01.00.0600`, the link came up without an
IPv4 address. If automatic assignment repeatedly fails or leaves only a link-local address,
use the [temporary address test](#temporary-n3-network-test-on-omarchy) before changing
any settings manually. An existing IPv4 address beyond link-local causes the temporary
tests to skip the adapter. The `--hardware` check never assigns addresses.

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

Before requesting authorization, all four temporary network tests check whether a
NetworkManager checkpoint already covers the N3 adapter. If so, the launcher stops
and shows the estimated wait in seconds when a deadline is available. It ignores
checkpoints on other adapters. Leave the existing checkpoint in place and retry
manually after it clears. A running session can extend the deadline.

The test creates a temporary profile for `192.168.60.1/24`, checks the connected route and
default routes, then immediately rolls back. No profile is saved to disk. NetworkManager drops
the temporary profile when the helper disconnects and has a 90-second checkpoint rollback timer
if the helper is killed. If an initially disconnected adapter starts trying DHCP
after rollback, leave it connected. The helper can wait up to 210 seconds for
NetworkManager to return it to the disconnected state. It never forces a disconnect.
Even when NetworkManager reports a successful rollback, the helper checks the
adapter identity, original connection and routes, repeats the address conflict
check and verifies that its own checkpoint disappeared. A leftover address or
checkpoint, or failure to read that state, leaves restoration unconfirmed.
If restoration is unconfirmed, check the adapter in NetworkManager and run
`--hardware` again before retrying. The test never starts ADB or streams to the N3.

### Check whether the N3 replies

Menu option **9** adds a connectivity check to the temporary network test. It needs `ping`
from Arch's `iputils`. You can also run it directly from the repository root.

```bash
python linux/n3_linux.py --ping-test
```

This explicitly requests three ICMP echoes to `192.168.60.2` through the identified N3
adapter. The test checks for a direct route from `192.168.60.1` and binds ping to the
adapter. It skips the test if an IPv4 address beyond link-local already exists. Rollback
runs even on timeout. Look for both a reply and confirmation that the original connection
and routes were restored. A reply verifies IP connectivity only. No reply is inconclusive
because the device may ignore ICMP. The host-only `--network-test` remains available.

On [one N3 running 0600](N3_RECEIVER.md#what-does-a-reboot-establish-about-usb-networking),
all three pings succeeded with USB connected before the owner powered it on.
For a normal boot test, start the goggles with USB disconnected and check
the DJI screen and menu controls before connecting the cable.

### Five minutes with the N3 adapter and local video

After automatic addressing fails, connect only the powered-on N3 and leave it at its
normal screen. Run the [temporary network test](#temporary-n3-network-test-on-omarchy)
first to check rollback. The longer test also needs FFmpeg with NVENC and FFprobe.

```bash
python linux/n3_linux.py --network-endurance
```

Approve the NetworkManager prompt if shown. Leave the cable connected until the
helper confirms the original connection and routes. No simulator or screen share
is needed. The PC generates and decodes 18,000 frames of 1080p60 H.264 over
`127.0.0.1`. The test sends neither video nor pings to the N3.

During frame delivery the helper rechecks the adapter, active profile and routes
every 30 seconds before renewing the same 90-second checkpoint. If video stalls,
renewals stop. Ctrl+C requests early cleanup. A pass requires successful local
decoding, checkpoint renewal and verified rollback. If restoration is unconfirmed,
check NetworkManager and rerun `--hardware` before another test.

### Check N3 connectivity during a simulator flight

After `--ping-test` and `--network-endurance` pass, leave only the powered-on N3
connected among DJI devices and load a Liftoff flight. Use the same temporary
IPv4 setup and the [desktop endurance benchmark](#five-minute-endurance-benchmark)
together with this explicit command.

```bash
python linux/n3_linux.py --flight-test
```

Approve NetworkManager if prompted, choose the game monitor and fly normally
for about five minutes. The entire selected monitor, including notifications,
is captured in memory. Video stays on localhost. Leave the N3 connected until
the helper confirms restoration. Ctrl+C ends the test early.

Keep the desktop visible while waiting for authorization. A late approval can
create a checkpoint even after the command times out. If NetworkManager reports
that the adapter already belongs to a checkpoint, let it expire. After a crash,
allow about 90 seconds from the last renewal even if the temporary address has
already disappeared. The [isolated crash tests](#test-the-installed-networkmanager-in-isolation)
reproduced this delay. Avoid deleting other checkpoints. A DHCP retry
during authorization can also change the starting profile. The helper then
stops before assigning an address. Wait for the adapter to settle and retry.

The helper verifies the direct route and sends one ICMP echo to `192.168.60.2`
bound to the N3 adapter before sharing, at each checkpoint renewal (about
every 30 seconds) and after sharing stops. A failed check ends the test and
triggers rollback. These checks run on the sender thread and can delay a frame.
They sample reachability only. They cannot rule out short outages between
samples or measure USB video throughput or headset latency.

The first Omarchy run with Liftoff received and decoded all 18,000 frames
locally. First to last arrival took 299.7 seconds. The N3 answered 12 of 12
echo requests (0.193–0.372 ms, mean 0.255 ms) across 10 checkpoint renewals.
The command exited with a rollback verification error. NetworkManager had removed
the temporary address, profile, route and checkpoint but began trying DHCP
on the previously disconnected adapter. After the retries ended, a separate
check matched the initial state, active and saved profile IDs and default routes.

The original 12-second check ended before the detailed frame report printed.
Repeat counts and the largest frame gap are unknown for this run. The helper
now prints timing before rollback and reserves the final pass for verified
restoration.

The Liftoff retest at `9660165e` began with the physical N3 adapter disconnected
in NetworkManager, USB carrier up and no host IPv4 address. All 18,000 frames
decoded on localhost over one connection. The N3 answered 12 of 12 pings
(0.180–0.405 ms, mean 0.246 ms) across 10 checkpoint renewals.

| Liftoff retest | Result |
|---|---:|
| First to last frame received on localhost | 299.737 s at 60.05 fps |
| Receiver gap median / p95 / maximum | 16.58 / 18.73 / 69.36 ms |
| GStreamer input / output | 17,977 / 18,000 frames |
| GStreamer repeated / dropped | 403 / 379 frames |
| FFmpeg input complete to send median / p95 | 3.68 / 4.51 ms |
| Packet send to localhost read median / p95 | 0.11 / 0.18 ms |

The only receiver gap above 50 ms ended at frame 25, alongside a 69.62 ms
PipeWire source gap. The repeated and dropped frames reflect local frame
rate conversion. The N3 received no video.

NetworkManager retried DHCP after rollback. The revised helper confirmed
restoration about 207 seconds after the final connectivity report, including
168 seconds after the DHCP wait message. It exited successfully. A separate
check matched the pre-flight device state, active and saved profile IDs and
default routes. No temporary address, overlapping route, test profile or
checkpoint remained.

### N3 addressing observations

On 2026-12-21 we repeated the read-only check after reconnecting the N3 on Omarchy
with launcher revision `fac964ec` and owner-reported firmware `01.00.0600`. Menu option **1**
passed the PC video checks and identified the N3 at 480 Mbit/s with `rndis_host` and carrier
up. Over 60 seconds, five samples showed NetworkManager waiting for IP configuration.
Carrier stayed up, the adapter's transmit counter rose from 25 to 72 packets and its receive
counter stayed at zero. A final `--report` returned 1 with no host IPv4 address.

The counters alone cannot identify the traffic or explain why no reply arrived. We left
network settings unchanged during this check.

In a separate test, temporarily assigning `192.168.60.1/24` to the PC side gave Linux a connected route
to `192.168.60.0/24` and the host check passed. We checked for conflicting addresses and routes
first and kept the adapter out of the default routes. After reapplying the saved profile, the
active IPv4 method was automatic again, with no static address or temporary route left. The test
did not probe the headset or verify video.

On 2026-12-21 the explicit `--ping-test` received **3 of 3** replies over the N3 USB link.
Round trips ranged from 0.174 to 0.429 ms and averaged 0.277 ms. Default routes stayed
unchanged. After rollback the adapter was disconnected in NetworkManager with carrier up,
the saved profile still used automatic IPv4, and the temporary address, route and profile
were gone. ICMP round trips do not measure video latency.

On 2026-12-21 the five-minute `--network-endurance` test on Omarchy with
NetworkManager 1.58.1-3 and the physical N3 USB adapter completed 10 renewals.
The checkpoint covered only that adapter. After six renewals NetworkManager
reported a rollback deadline 261 seconds after creation, up from 90 seconds.
All 18,000 generated frames decoded on localhost in 299.80 seconds between
first and last arrival. The longest arrival gap was 26.99 ms.

After rollback, the same automatic profile was again waiting for an address.
An independent check matched the active profile UUID, saved profile UUIDs and
default routes to the pre-test snapshot. No temporary IPv4 address, route,
profile or checkpoint remained. This run did not test video transport over USB
or playback on the N3.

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

### Automatic recovery on localhost

Run the following with the N3 unplugged. It needs FFmpeg, FFprobe and NVENC.

```bash
python linux/n3_linux.py --recovery-test
```

The local receiver requests a new H.264 keyframe after frame 12. The sender restarts
FFmpeg on the same TCP connection and checks that the new stream begins with an IDR.
The pattern starts over each time. The receiver measures the wait for that frame,
closes the connection, then checks the sender reconnects with another IDR. FFprobe
must decode both streams independently and account for all 360 frames in this test.

`--recovery-test`, `--desktop-recovery` and `--desktop-endurance` use FLV only on the pipe from
FFmpeg to Python. Each FLV video tag carries its size, so the sender can forward
a complete picture immediately. The [FLV reader](../eyepiece-pc/flvdemux.py)
reconstructs Annex-B H.264 with a delimiter and keyframe headers. The local
receiver still gets a four-byte little-endian length and one H.264 picture
(1 MiB maximum). The recovery sender checks that every IDR carries SPS
then PPS before its first slice, including after reconnect. A complete
FLV tag with an incomplete NAL stops the test. An encoder restart discards
any unfinished tag and starts with a fresh reader. The standalone `--selftest` and `--desktop` paths still
use raw H.264 from FFmpeg.

The sender allows three restarts total across connection failures, keyframe requests
and encoder failures. After detecting a disconnect midstream, it gives all remaining
attempts [three seconds together](N3_RECEIVER.md#receiver-deadlines-on-localhost)
to reconnect and receive the greeting. Requests received while the first
IDR is pending share that keyframe. The three-second encoder deadline
advances only after a complete picture is sent. Additional requests and
partial encoder output cannot extend it.
An invalid greeting or request stops the test. Ctrl+C ends the test and closes the
encoder and local sockets. This mode uses only 127.0.0.1 and generated frames.
It leaves the desktop capture, network settings and firmware checks unchanged.

### Simulate a complete N3 session

Keep the goggles disconnected. Use the [simulated display build tools](#run-the-n3-stream-through-a-simulated-display).
The first command runs the CPU session and failure cases. The second runs one minute
of generated 1080p60 video on the NVIDIA encoder.

```bash
.venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k 'offline_session or (automatic_recovery and x264)'
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k 'automatic_recovery and nvenc'
```

The [session test](../tests/test_linux_n3_video.py) uses a fake USB adapter,
NetworkManager and DJI command replies. It verifies the temporary address and
route, simulates receiver startup, then runs FFmpeg and the bundled C receiver
on localhost. It forces an encoder exit, a TCP disconnect and a decoder rejection.
The sender reconnects and answers the receiver's request for a fresh keyframe.
The host checks the simulated DJI screen service before rolling back the address
and verifying the original connection and routes.

On each of two RTX 3060 runs, 3,598 of 3,600 pictures reached the simulated display.
The decoder deliberately refused one and the receiver withheld one while waiting
for the keyframe. No further pictures were lost in transit. Counts can vary with
the number of frames in flight when TCP closes.

Separate cases cover a route conflict, failed startup, stream loss, Ctrl+C,
failed display restoration, failed network rollback and an unplugged adapter.
Unplugging leaves both restorations unconfirmed. The simulation changes no real
network settings and cannot confirm a picture on firmware `01.00.0600`.

#### Rehearse recovery with a saved Liftoff flight

If the [six-second recording](#record-a-simulator-clip-for-album) is still
in its original local folder, run these checks from the checkout.

```bash
N3_TEST_LIFTOFF=1 N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k 'automatic_recovery and liftoff or recovery_packaging'
```

The first check decodes the recording into the same NV12 pipe used for
desktop capture. It sends 300 pictures through NVENC and the C receiver on
localhost, leaving one second of source material for encoder restarts.
The second [compares all 360 pictures](N3_RECEIVER.md#does-the-recovery-sender-preserve-the-encoded-flight)
after repackaging the original stream. Neither test opens a screen picker,
changes network settings or writes to the recording.

#### Check capture startup and cleanup together

The offline controller waits for the capture helper's size header and then allows
three seconds to read one complete NV12 picture. It discards that picture before
starting the simulated network and receiver. Cancelling the picker or receiving
an incomplete picture stops capture before either starts. If capture exits during
receiver startup, the controller skips streaming and starts cleanup. At shutdown the host
checks display restoration, stops capture and rolls back the temporary address.
An unconfirmed restoration fails the test even if the other cleanup steps succeed.

The first command tests startup and cleanup failures. The second needs the
[private PipeWire test dependencies](#measuring-the-sender-with-generated-video).
It runs the same three recovery faults with generated video and NVENC, without
opening the screen picker or contacting the goggles.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k 'offline_session_controller or late_receiver'
N3_TEST_PIPEWIRE=1 N3_TEST_ENDURANCE=1 .venv/bin/python -m pytest -q -s 'tests/test_linux_n3_video.py::test_automatic_recovery[pipewire]'
```

In two minutes on Omarchy, the simulated display received 7,197 of 7,200 pictures.
The decoder refused one, one waited for a keyframe and one was in flight at
disconnect. The simulated checkpoint renewed four times.

#### Test the watchdog across a complete session

Use the [private PipeWire setup](#measuring-the-sender-with-generated-video),
NVENC, the [simulated display build tools](#run-the-n3-stream-through-a-simulated-display)
and the [isolated NetworkManager setup](#test-the-installed-networkmanager-in-isolation).
Run from the checkout without connecting the N3 or opening a simulator.

```bash
N3_TEST_WATCHDOG_SESSION=1 N3_TEST_ENDURANCE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_watchdog.py -k watchdog_session
```

The first run sends 105 seconds of generated 1080p60 video over localhost.
The second freezes the receiver after the first checkpoint renewal. Both
inject capture pauses, an encoder exit, a disconnect and a decoder refusal.
The next two runs [kill the sender process](N3_RECEIVER.md#sender-process-failure)
after renewal with a responsive or suspended receiver. Two more
[kill both the watchdog and sender](N3_RECEIVER.md#simultaneous-watchdog-and-sender-failure).
The surviving parent must restore the simulated display, the capture and encoder
processes must exit and the isolated network must return to its original state.
The final seven [kill the supervisor](N3_RECEIVER.md#recovery-after-supervisor-death)
and require an independent process to hold the session lock through network rollback.
After rollback a fresh local receiver decodes two generated H.264 pictures
and reports the brightness on each side. The first two runs swap the dark
and light halves. The third keeps both halves fixed. The remaining four
simulate a stalled decoder, a crash, a truncated frame and a short pixel
report. Only the first two runs should allow another session.

Use `-k watchdog_session_sender_crash` for the four sender crashes or
`-k watchdog_session_supervisor_loss` for the seven supervisor crashes.
Use `-k 'watchdog_session_supervisor_loss and probe'` to isolate failures
in the recovery video check.
Omit `N3_TEST_ENDURANCE=1` for short runs that finish before renewal.
The crash tests use Linux `/proc` and `os.pidfd_open` to track the video
processes. They send signals only to their own test processes.

#### Simulate a flight beyond the network timeout

The live `--network-test` and `--ping-test` commands still use a single 90-second
checkpoint. The simulation, `--network-endurance` and `--flight-test` connect frame progress to renewal.
[NetworkManager's checkpoint API](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html)
sets the new deadline relative to the time of each adjustment. The simulation
checks the adapter, active connection and routes every 30 seconds during video
and requests another 90 seconds on the same checkpoint. Stalled video stops
renewals. A failed renewal ends streaming before the pending frame is sent.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_network.py tests/test_linux_n3_video.py -k 'checkpoint or offline_session'
N3_TEST_ENDURANCE=1 N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s 'tests/test_linux_n3_video.py::test_automatic_recovery[nvenc]'
```

The first command advances a simulated clock through two hours and 240 renewals.
It also checks expiry without progress, a changed adapter, a changed profile,
conflicting routes and a renewal timeout. The second runs two minutes of
generated video in real time with the simulated network. Neither test measures
real D-Bus authorization or latency on the video thread.

On the Omarchy RTX 3060 run, the simulated checkpoint renewed at 30.01, 60.03,
90.03 and 120.05 seconds. The simulated display received 7,198 of 7,200 pictures.
One was deliberately rejected and one waited for a keyframe. After streaming,
the host checked the display service and verified network rollback.

#### Test the installed NetworkManager in isolation

Run these opt-in tests as your regular user from the checkout. They need Linux
with unprivileged user namespaces, virtual Ethernet support, Bubblewrap, util-linux,
NetworkManager, iproute2, D-Bus, system Python with python-dbus and FFmpeg with
libx264 and FFprobe. The `session` test also needs the
[simulated display build tools](#run-the-n3-stream-through-a-simulated-display).
Leave the goggles disconnected.

```bash
bash tests/n3_network_namespace.sh expire
bash tests/n3_network_namespace.sh renew
bash tests/n3_network_namespace.sh session
bash tests/n3_network_namespace.sh crash
bash tests/n3_network_namespace.sh crash-renewed
bash tests/n3_network_namespace.sh profile
```

The [launcher](../tests/n3_network_namespace.sh) starts a private D-Bus and a
separate NetworkManager in an isolated filesystem and network. The only interfaces
are loopback and a virtual Ethernet pair. The [test](../tests/n3_network_namespace.py)
substitutes the N3 USB identity and uses the real network helper to set
`192.168.60.1/24` on `n3lab0`. The desktop NetworkManager and its profiles are
outside the test. No desktop authorization prompt should appear.

- `expire` leaves the checkpoint idle for 90 seconds. NetworkManager rolls back
  automatically and removes the checkpoint. The later explicit rollback is expected
  to fail. The session still reports a failure and separately checks the original
  adapter, connection, addresses and routes.
- `renew` sends 105 seconds of generated 1080p60 H.264 on localhost and verifies
  decoding with FFprobe. It reads the checkpoint timeout back after each renewal,
  then requests an explicit rollback. Video never goes to the virtual adapter.
- `session` runs the [offline controller](#check-capture-startup-and-cleanup-together)
  twice. First it revokes capture during receiver startup and verifies rollback.
  Then it streams 6,300 generated pictures to the C receiver over localhost while
  [forcing an encoder exit, TCP disconnect and decoder refusal](../tests/n3_loopback.py).
  In both cases the simulated display service must report running and the capture
  process must exit while the temporary route is still active. The test builds the
  receiver inside the private filesystem. It uses FFmpeg for the capture source,
  software encoding and decoding. It never opens a screen picker.
- `crash` kills only the generated-video sender after 60 frames. `crash-renewed`
  kills it just after the first checkpoint renewal. Both use SIGKILL so the sender
  cannot run cleanup. A separate observer checks that the temporary profile and
  address disappear. If the checkpoint remains, it checks the launcher's retry
  estimate twice, five seconds apart, and verifies that the checkpoint and
  network state stay unchanged. After expiry it activates the address again
  and verifies rollback.
- `profile` starts with a saved automatic Ethernet profile waiting for a DHCP
  lease on the private link. It checks normal shutdown, Ctrl+C and a sender
  crash after the first renewal. The same profile UUID must return on the
  adapter, DHCP must resume and the saved settings must match byte for byte.
  The virtual peer provides no lease. The launcher still leaves an existing
  usable IPv4 address alone.

All six tests compare saved profiles, active device state, IPv4 addresses and routes
against the starting state and require an empty checkpoint list. The private
environment disappears at exit. These tests do not cover desktop authorization,
USB driver behavior or physical N3 playback.

On Omarchy with NetworkManager 1.58.1-3, idle expiry took 90.08 seconds. Both
streaming modes extended the deadline from 90 seconds after creation to 120,
150 and 180 seconds. The uninterrupted run decoded all 6,300 frames. Its longest
maintenance call took 4.4 ms and the largest frame arrival gap was 23.3 ms.

Two recovery runs displayed 6,296 and 6,299 of 6,300 pictures respectively.
Each deliberately rejected one picture. Three more were in flight at disconnect
on the first run. Every run restored the starting network state.

In the first two crash runs the observer saw the original adapter state 0.03 s
after the sender died. The checkpoint disappeared after 88.82 s before renewal
and 90.03 s after renewal. These timings are for the isolated virtual adapter.
The crash tests cannot verify that a physical headset would restore its display.

With the saved DHCP profile, all three exits restored the same profile and
preserved its settings. After SIGKILL the observer saw the original profile
at 0.03 s and checkpoint expiry at 90.12 s. A new temporary address test
then succeeded and restored the profile again.

### Prepare an N3 Album test clip on the PC

```bash
python linux/n3_linux.py --album-clip
```

This creates `work/n3-album/DCIM/100MEDIA/DJI_0001.MP4` in the checkout.
It uses six seconds of moving test patterns and the N3 sender's 1080p60
H.264 NVENC settings. It needs FFmpeg with NVENC and FFprobe. It never
captures the desktop, connects to goggles or copies anything to a card.
It refuses an existing `work/n3-album`. Move that folder aside to repeat
the test, or remove just the generated folder to undo it.

The [0600 Album test](N3_RECEIVER.md#can-album-index-a-pc-generated-mp4)
confirmed playback on one N3 with USB disconnected. For a repeat test use
an empty spare card. The filename can collide with a real recording and
the firmware can run file recovery during scanning.

### Prepare an Album clip from a local reconnect

```bash
python linux/n3_linux.py --recovery-clip
```

This uses the same synthetic pattern and NVENC settings. A localhost
receiver requests a keyframe after 90 pictures, then disconnects after
180. The sender restarts the pattern each time. The tool checks both
sessions and decodes each group independently, from its keyframe up to
the next keyframe or the end. It packages the H.264 without re-encoding and
verifies the six-second MP4 at `work/n3-recovery-clip/DCIM/100MEDIA/DJI_0003.MP4`.
It refuses to replace the existing folder. To undo local staging, remove
only the generated clip and its empty directories.

On the [tested 0600 N3](N3_RECEIVER.md#replaying-a-recovered-h264-stream-in-album),
Album played both pattern restarts. Early exit and immediate replay worked.
To repeat, use a backed-up spare card, avoid conflicting names and verify
the copy before unmounting and unplugging USB. Decline any format or repair
prompt. Look for motion restarting near 1.5 and 3 seconds, then continuing
to the end. The MP4 omits connection delays. It cannot test live USB
transport or display teardown.

### Record a simulator clip for Album

Load a flight and hide notifications or anything private on the game
monitor. Keep the N3 disconnected. Run this command, select that monitor
in the screen picker and fly as soon as sharing starts.

```bash
python linux/n3_linux.py --desktop-clip
```

**Everything visible on the selected monitor is saved to disk.** The
command takes 360 frames through the [local sender](#desktop-and-simulator-tests),
closes the share, checks H.264 decoding from every keyframe and packages
the video without re-encoding. The silent MP4 plays for six seconds at
60 fps. The recording can include repeated frames.

After FFprobe verifies the clip, the command leaves it in
`work/n3-desktop-clip/DCIM/100MEDIA/DJI_0002.MP4`. It stops before sharing
if `work/n3-desktop-clip` already exists. Move that folder aside to record
another clip, or delete just that generated folder to discard the recording.
Review the clip before copying it anywhere. The command never writes to a
card or starts a receiver on the goggles. For a [playback test](N3_RECEIVER.md#can-album-index-a-pc-generated-mp4),
use a spare card, avoid replacing any existing recording, unmount the card
and unplug USB before opening Album.

### Offline codec comparison and recovery

```bash
python linux/n3_linux.py --compare-codecs
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py
```

The comparison runs three unpaced trials per codec with the same generated 360-frame NV12
pattern, 1080p60 timestamps, NVENC settings and 12 Mbit/s target. It keeps video in memory.
The median measures frames per second including process startup, pattern generation, encoding
and reading the bitstream. FFprobe checks every trial separately for codec, dimensions, decoded
frame count and absence of B-frames. The reported bitrate uses the six seconds of video time.

The [bundled receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c) selects H.264 and
accepts up to 1 MiB per frame. H.265 (HEVC) is a PC comparison only. The first H.264 trial also
starts a fresh decoder at every keyframe. With a keyframe every 120 frames,
losing a reference frame just after a keyframe can mean waiting nearly two seconds at 60 fps.
The current sender relies on periodic keyframes.

The tests simulate an absent encoder, a receiver disconnect and a stalled reader. Each case
checks socket cleanup and a fresh session. With a C compiler (`cc`), the suite also runs the
[receiver's portable frame handling code](../goggles-mods/dist-n3-video0/src/v0_link.h)
through loss, decoder error and reconnection. A missing compiler skips that test.
Headset decoding, actual display recovery, latency and restoration of the DJI screen after
USB loss still require physical verification. These checks leave the firmware gate unchanged.

### Test the bundled receiver's frame reader

On Linux with `cc`, run the following from the checkout. Both codec cases use NVENC,
FFmpeg and FFprobe. Omit `N3_TEST_NVENC=1` to run only the small synthetic keyframe case.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k bundled_receiver_input
```

The [test program](../tests/n3_receiver_input.c) compiles the checked-in C reader for
the PC. It runs `serve_client` over a local socket pair, checks the receiver's greeting
and captures the bytes submitted for decoding. It skips device startup and uses no USB,
network interface or screen capture. The short case verifies that the receiver discards
a dependent frame before the first keyframe.

On 2026-12-21 the Omarchy RTX 3060 generated 360 frames per codec at 1080p60
with a 12 Mbit/s target, 8-bit 4:2:0 and no B-frames.

| Stage | H.264 High | H.265 Main |
|---|---|---|
| Frames decoded by FFprobe on the PC | 360 | 360 |
| Fresh decoder restarts, counting from zero | 120 and 240 | 120 and 240 |
| Largest encoded frame | 51,457 bytes | 55,676 bytes |
| Frame boundaries found by the Linux sender | 360 | 0 |
| Frames submitted by the C reader with boundaries supplied | 360 | 0 |

The [sender](../orchestrator/n3_video0.py) looks for an H.264 access unit delimiter
ending in `09`. The generated HEVC stream used a different header. To test the reader
independently, the HEVC case takes packet boundaries from FFprobe, verifies that they
reconstruct the complete stream and adds the same four-byte length prefix to each packet.
The [reader](../goggles-mods/dist-n3-video0/src/v0_link.h) interprets the headers as
H.264 and waits for an H.264 keyframe. It withheld the entire HEVC sample
(`gated=360`). Passing this test means the expected incompatibility was reproduced.
The hardware decoder and display are outside this test for both codecs.

### Test HEVC recovery on the PC

Run with FFmpeg, FFprobe and libx265. Set `N3_TEST_NVENC=1` to include the NVIDIA case.
The test generates video in memory and needs no goggles, desktop capture or network.

```bash
.venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k test_hevc
```

The [test receiver](../tests/n3_hevc.py) accepts the generated single-layer
Annex B profile with an access unit delimiter before each picture. It checks the
1 MiB limit and waits for an IDR picture (type 19 or 20) carrying VPS, SPS and PPS
in order. After a simulated decoder refusal or reconnect, it drops dependent
pictures until the next such IDR. The four-byte length prefix detects interrupted
frames. Raw Annex B alone cannot establish that the final picture is complete,
so the splitter assumes a successful encoder exit at EOF.

| Generated 1080p60 stream | Pictures | Restart after refusal | Restart after reconnect |
|---|---:|---:|---:|
| libx265, short test interval | 36 | 12 | 24 |
| RTX 3060 HEVC NVENC, default interval | 360 | 120 | 240 |

Frame numbers start at zero. All boundaries and keyframe flags agreed with
FFprobe. Every recovered NV12 picture matched the SHA-256 hash from an
uninterrupted FFmpeg decode. At 60 fps the NVIDIA keyframe interval spans two
seconds. This test measures picture correctness only. It cannot establish N3
playback, recovery time or restoration of the DJI screen.

### Run the N3 stream through a simulated display

Use 64-bit Linux, a C compiler, pkg-config, FFmpeg with libx264 and libx265,
FFprobe and development files for libavcodec, libavutil and libswscale.
The first command runs short CPU checks. The second adds two 30-second NVIDIA runs.

```bash
.venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k n3_stream_loopback
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k n3_stream_loopback
```

Each case uses generated 1080p video and two TCP connections on 127.0.0.1.
The [test build](../tests/n3_receiver_pipeline.c) uses the pinned C receiver's
frame reader and queue. For HEVC only, the test substitutes a Python sender
splitter, a C keyframe classifier and FFmpeg's HEVC decoder. Both decoders run
on the CPU. The mock device startup still checks the original AVC configuration.
The bundled receiver and Linux launcher have no HEVC option.

The test compares the first five NV12 pictures against a separate FFmpeg decode, excluding row padding.
It checks every clean frame reaches the display callback and every buffer returns.
The timer starts just before the sender writes a framed packet and ends at that
callback. It excludes capture, encoding, USB and physical display time.

The second connection starts with a dependent picture. The test then replays
a keyframe and refuses its first dependent picture at the decoder. It verifies
the receiver's keyframe request. The short cases supply a replacement IDR after
one more dependent picture (`gated=2`). The NVIDIA tests replay the first 120
pictures at 60 fps before repeating the IDR. The receiver withholds the initial
picture and 118 more after the refusal (`gated=119`). The test checks the five
replayed pictures against their original checksums, fills the display queue
and disconnects partway through a packet. The single error is intentional.

No desktop, goggles or network configuration changes are involved. Pytest builds
the executable in a temporary directory. See the [OpenN3Display review](N3_RECEIVER.md#what-can-move-from-windows-to-linux)
for the remaining firmware checks.

#### Compare H.264 and HEVC display timing

On 2026-12-22 the Omarchy PC encoded the same 1080p60 pattern at a 12 Mbit/s
target on the RTX 3060. The second pair reversed the order. Every clean run
delivered all 1,800 pictures with zero drops and all buffers returned.

| Run | Codec | Display fps | Median (ms) | p95 (ms) | Max (ms) | Refusal to recovered IDR (ms) |
|---|---|---:|---:|---:|---:|---:|
| 1 | H.264 | 60.20 | 3.69 | 4.35 | 31.31 | 1,989.91 |
| 2 | HEVC | 60.11 | 5.60 | 7.36 | 48.56 | 1,993.03 |
| 3 | HEVC | 60.16 | 5.46 | 7.22 | 45.36 | 1,994.61 |
| 4 | H.264 | 60.14 | 3.71 | 4.98 | 29.24 | 1,990.70 |

The rate uses the time between the first and last display callbacks. Median,
p95 and maximum measure packet write to callback. Each run had one interval
between callbacks over 50 ms. Runs 3 and 4 recorded its location. Both gaps
preceded the last picture, which the sender holds until FFmpeg closes its
output. The HEVC gap was 111.40 ms (110.22 ms between sends) and the H.264
gap was 106.14 ms (106.19 ms between sends).

H.264 had lower latency in these PC tests. Both codecs waited nearly two
seconds after a refused reference because the replay deliberately waited for
the next scheduled IDR. This measures the periodic fallback. It does not
predict the N3 hardware decoder's speed or a sender that responds immediately
to a keyframe request.

#### Request an H.264 or HEVC keyframe during playback

Use the same build tools as the simulated display. The first command tests
libx264 and libx265. The second adds matched NVIDIA tests with and without
feedback. The third runs the longer comparison on localhost.

```bash
.venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k requested_idr
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k requested_idr
N3_TEST_ENDURANCE=1 N3_TEST_NVENC=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k 'requested_idr and nvenc and True'
```

The [test encoder](../tests/n3_idr_encoder.c) keeps one libavcodec session
open across two TCP connections. It takes a generated 1080p YUV420P picture
and a flag for each frame. A request sets the next input picture to I with
`forced-idr` enabled. Each encoded packet has its own length, so forwarding
can start without waiting for another picture or restarting the encoder.

The receiver closes the first connection after 12 pictures. The sender starts
the second with a fresh IDR. The receiver refuses the following picture and
requests another IDR. The control reads the requests and waits for the scheduled
keyframe. The tests check frame counts, independently decode each recovered
segment and compare its first NV12 picture's checksum with the display callback.
The short CPU tests now refuse three pictures at 20-picture intervals.

In the sustained comparison on Omarchy, the RTX 3060 encoded the same 1080p60
pattern at a 12 Mbit/s target. After the 12-picture warmup and reconnect, the
receiver refused picture 2 and every 300th picture thereafter. It counted
packets withheld while waiting for an IDR when scheduling the next refusal.
This kept the interruptions at the same source positions for both codecs.

| Codec | Pictures displayed after reconnect | Refusals | Extra pictures withheld | Median recovery | Slowest recovery |
|---|---:|---:|---:|---:|---:|
| H.264 | 3,588/3,600 | 12 | 0 | 22.83 ms | 24.68 ms |
| HEVC | 3,588/3,600 | 12 | 0 | 25.34 ms | 27.57 ms |

Both streams took 59.99 seconds after reconnect. Each request produced an
independently decodable picture on the next encoder input. All 24 checksums
matched. In separate single-refusal controls, waiting for the next scheduled
IDR took 1,991.11 ms for H.264 and 1,991.09 ms for HEVC. Both controls withheld
118 dependent pictures. These times measure decoder refusal to the simulated
display callback and exclude USB and the physical display.

The original HEVC tests on 2026-12-22 measured one refusal per run, from
decoder refusal to the first recovered display callback. The second connection
starts a fresh pacing clock at 60 fps. CPU tests check correctness and may
run slower than real time.

| Encoder and response | Recovery times (ms) | Dependent pictures withheld per run | Displayed per run |
|---|---|---:|---:|
| RTX 3060 HEVC, request honored | 25.05, 25.77, 26.17 | 0 | 149/150 |
| RTX 3060 HEVC, periodic only | 1,992.14, 1,992.35, 1,994.73 | 118 | 31/150 |
| libx265, request honored | 89.14, 90.94, 91.65 | 0 | 59/60 |

Each of those runs included one deliberate refusal. A picture already in flight when
the request arrives can also be withheld. These results cover the PC test
build only. The H.264 recovery launcher and the bundled receiver are unchanged.

#### Simulate Liftoff resets through the C receiver

This 30-second test uses the [private PipeWire server](#measuring-the-sender-with-generated-video)
and the same desktop sender as the endurance test. It needs the C receiver build
tools above, PipeWire, GStreamer and NVENC. It opens no screen picker and sends no game input.

```bash
N3_TEST_PIPEWIRE=1 .venv/bin/python -m pytest -q -s 'tests/test_linux_n3_video.py::test_n3_stream_loopback[pipewire]'
```

The generator suppresses frames at the PipeWire source in four clusters of
two, three, two and two pauses. The durations approximate the [observed resets](#liftoff-reset-comparison).
The clusters are closer together to fit the test. The sender reads FFmpeg's FLV
output and sends length-prefixed Annex B pictures to the C receiver on localhost.

On Omarchy with the RTX 3060, the simulated display recorded gaps of
321 and 185 ms, then 299, 103 and 115 ms, then 317 and 185 ms, then 284 and 168 ms.
Packet send to display callback took 3.75 ms at the median and 5.20 ms at p95.
All 1,800 encoded pictures decoded and returned their buffers on one connection
with no encoder restart, receiver drop or keyframe request. Rate conversion can
repeat frames. The pauses remain visible in the callback timings even when every
encoded picture arrives. The second connection runs the separate fault test above.

#### Test immediate H.264 recovery and the watchdog during resets

This test uses the same private 1080p60 monitor and nine pauses. It gives
the [test encoder](../tests/n3_idr_encoder.c) the monitor's NV12 pictures
directly. No game, screen picker, goggles or network configuration is involved.

```bash
N3_TEST_PIPEWIRE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_watchdog.py -k pipewire_requested_idr
```

The first case keeps one encoder running across a reconnect after 12 pictures.
The simulated decoder refuses six reference pictures at five-second intervals.
The test checks each requested IDR against an independent decode and matches
gaps in returned buffers to timestamps at the PipeWire source. Only returned
buffers count as watchdog progress. Timing reports go to a separate log.

On Omarchy with the RTX 3060, both runs returned 1,794 of 1,800 buffers and
matched all nine pauses. Only the six deliberate refusals were missing.
The rate converter repeated 130 and 134 pictures respectively, so the buffer
counts include repeats. Median refusal-to-display times were 21.31 and 21.15 ms.
The slowest recovery across both runs took 22.06 ms. Source pauses remained
visible even with immediate keyframes.

The second case suspends the test receiver after 240 frame returns. After
four seconds without progress the watchdog killed the suspended child.
Both cases verified that the simulated display restarted once, the session
lock was released and the capture helper exited. This does not establish
how the actual DJI display behaves on firmware 01.00.0600.

#### Check immediate H.264 recovery during a Liftoff flight

This opt-in test opens the monitor picker. Choose the 1920×1080 game monitor
and fly normally until capture stops, about 30 seconds. The whole monitor,
including notifications, is captured in memory on this PC. No video is saved.
The receiver runs on localhost. Leave the goggles disconnected.

```bash
N3_TEST_SHARED_MONITOR=1 .venv/bin/python -m pytest -q -s --tb=short tests/test_linux_n3_watchdog.py::test_shared_monitor_requested_idr
```

The watchdog and encoder start after monitor selection. The test uses the same
reconnect and six decoder refusals as the generated run. It sends no game input,
inserts no capture pauses and leaves the receiver running through the flight.

On Omarchy with the RTX 3060, the simulated display returned 1,793 of 1,800
pictures. The receiver refused six deliberately and withheld one dependent
picture while waiting for a keyframe. All six recovered pictures matched the
independent decode. Median refusal-to-display time was 27.51 ms and the slowest
was 28.71 ms. The only gap over 50 ms between buffer returns was 53 ms and
overlapped a PipeWire source pause. Separately, GStreamer reported 23 repeats
and four drops during rate conversion. The watchdog confirmed one simulated
display restart, and the capture helper exited and released the share.

### Desktop and simulator tests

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

### Five-minute endurance benchmark

Load a flight before selecting **12** in the menu or running

```bash
python linux/n3_linux.py --desktop-endurance
```

Select the game monitor once and fly until capture stops. The entire monitor,
including notifications, is visible to the test. Video stays on this PC. The
test uses 127.0.0.1 and needs no goggles or network configuration. Stop sharing
or press Ctrl+C to end early.

The target is 18,000 output frames at 60 fps, about five minutes after sharing.
The sender keeps one encoder and one connection open without forcing keyframes
or disconnects. A failure ends the test instead of retrying. Progress appears
every 3,600 frames. FFprobe decodes the stream as it arrives, so the program
keeps timing samples and bounded video buffers without saving a recording.
The decoder adds CPU load and can slow the receiver on a busy PC.

A pass verifies the frame count, 1080p H.264 format, absence of B-frames and
completion without restarts. Check repeats, elapsed time and the
[frame gap report](#reading-the-frame-gap-report) separately for smoothness.
If the receiver pauses while the sender keeps pace, compare the gap with
the longest write to FFprobe. A slow write after frame 54, for example,
can delay the receiver's read of frame 55.
The [30-second recovery test](#recovery-during-a-simulator-flight) still
checks the two deliberate interruptions and verifies decoding after capture.

To run the full benchmark on a private generated 1080p monitor, use the
[private PipeWire test dependencies](#measuring-the-sender-with-generated-video).
This test bypasses the screen picker.

```bash
N3_TEST_PIPEWIRE=1 N3_TEST_ENDURANCE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_pipewire.py -k endurance
```

The first generated run had a 138.57 ms receiver gap at frame 55 while the
sender gap was 16.61 ms. A shorter reproduction measured a 136.98 ms write to
FFprobe after frame 54. The live decoder now limits initial probing because
the sender supplies H.264 headers and a keyframe at startup. The same
30-second comparison then had a maximum receiver gap of 21.21 ms. Offline
verification keeps the original probe settings.

The five-minute retest with the shorter probing time used the Omarchy RTX 3060
and the private 1920×1080 pattern. It decoded all 18,000 frames on one connection
with no encoder restart.

| Measurement | Generated video | Liftoff |
|---|---:|---:|
| Live test including setup and decoder completion | 300.061 s | 300.150 s |
| First to last received frame | 299.693 s at 60.06 fps | 299.643 s at 60.07 fps |
| Receiver gap median / p95 / maximum | 16.67 / 17.09 / 26.95 ms | 16.70 / 22.25 / 268.08 ms |
| Receiver gaps over 50 ms | 0 | 5 |
| Longest write to FFprobe | 14.89 ms | 20.92 ms |
| GStreamer repeats / drops | 17 / 0 | 564 / 576 |

The sum of resident memory across the private test processes was 608.7 MiB
at 10 seconds and 609.4 MiB at 280 seconds. The peak sampled once per second
was 616.2 MiB. This includes pytest, the generator, PipeWire, capture, encoding
and decoding. Shared pages can be counted more than once. Memory usage during
a simulator flight can differ.

#### Liftoff endurance results

At `b1ad2fa6`, Liftoff delivered 18,000 decodable 1920×1080 frames on one
localhost connection without an encoder restart. GStreamer repeated 3.13% of
output frames. Its drops occurred before transmission. Once-per-second memory
sampling began after capture started. The benchmark and its children peaked at
452.9 MiB of summed resident memory during sampling, excluding the game.

Four long pauses appeared in two pairs. Within each pair, the pauses were
16 output frames apart.
Each pause was already visible at the output of `pipewiresrc`. The table shows
gaps between successive buffers in milliseconds.

| Frame | Source | Before rate | After rate | Receiver |
|---:|---:|---:|---:|---:|
| 4,834 | 268.34 | 268.09 | 268.10 | 268.08 |
| 4,850 | 191.56 | 191.73 | 165.36 | 156.89 |
| 16,676 | 264.23 | 263.07 | 263.07 | 263.33 |
| 16,692 | 154.12 | 154.36 | 161.99 | 152.69 |

The fifth receiver gap was 50.07 ms at frame 4,818. The input wait was
46.65 ms, below the threshold for reporting capture checkpoints.

The pairs occurred roughly 80 and 278 seconds into the flight, estimated from
the output frame numbers. The pilot recalled a crash or reset. The test did
not timestamp game events in that run.

#### Liftoff reset comparison

A second five-minute flight at `75fff5b4` used the same 1080p endurance test.
All 18,000 frames decoded over one connection with no encoder restart. Delivery
averaged 60.06 fps with a median receiver gap of 16.69 ms and a 95th percentile
of 21.02 ms. GStreamer repeated 680 frames (3.78% of output) and dropped 552.

During the final two minutes, a one-time Hyprland command sent four R taps
about 25 seconds apart, each guarded by a check for the focused Liftoff window.
The pilot confirmed all four resets. The launcher sends no game input.
Each reset was followed by a cluster of two or three gaps over 50 ms.

| Reset | Tap time relative to first tap | First receiver gap ended at | Receiver gaps in order |
|---|---:|---:|---|
| 1 | 0.000 s | 192.120 s | 316.13, 175.96 ms |
| 2 | 25.006 s | 217.147 s | 297.64, 59.20, 103.62 ms |
| 3 | 50.012 s | 242.132 s | 315.23, 180.02 ms |
| 4 | 75.018 s | 267.097 s | 274.41, 155.27 ms |

Receiver times start at the first received frame. The two clocks used different
origins, so compare the spacing between events. The nine long gaps in these
clusters were already visible at `pipewiresrc`, before rate conversion and
encoding. No other receiver gap exceeded 50 ms during the automated portion.

Seven earlier gaps clustered around 71, 90 and 144 seconds. The pilot reported
crashing or resetting during that portion, so it cannot serve as a clean
control. The reset pattern is reproducible, but these measurements cannot
distinguish rendering pauses in Liftoff from compositor or capture delays.

### Recovery during a simulator flight

Load a flight in Liftoff or Uncrashed. Choose **11** in the N3 menu or run

```bash
python linux/n3_linux.py --desktop-recovery
```

Share the monitor showing the simulator and fly until capture stops. Allow at least 30 seconds. The entire
monitor, including notifications, is captured. Video stays in memory on this PC.
The test connects only to 127.0.0.1. It needs no goggles or network setup.

- After 300 frames, the receiver asks for a new keyframe. FFmpeg restarts on
  the same share. If a raw NV12 frame was partly transferred, the sender discards
  its remaining bytes so the next encoder starts at a frame boundary.
- After 900 frames, the receiver closes the TCP connection. The sender reconnects
  and starts with another keyframe. Both recovery times include the encoder restart.
- After 1,800 frames, capture stops and FFprobe checks both streams separately.
  The test requires all 1,800 frames to decode. This checks recovery on the PC.
  It cannot measure headset latency or verify firmware support.

Press Ctrl+C or stop sharing to end the test. A revoked share ends the run without
opening another picker. If the monitor resolution changes, start a new test.
The recovery path uses Linux pipe splicing and requires a monitor width divisible
by four for the NV12 row layout.

The following Omarchy runs used `--desktop-recovery` at revision `e5a8f768`.
Elapsed time starts after monitor selection and includes both interruptions and
offline decoding. It cannot establish sustained frame rate.

| Simulator | Shared resolution | Frames decoded | Requested IDR | First IDR after disconnect | Elapsed |
|---|---|---|---|---|---|
| Liftoff | 1920×1080 | 1,800 / 1,800 | 445.9 ms | 530.1 ms | 41.32 s |
| Liftoff | 1920×1080 | 1,800 / 1,800 | 399.3 ms | 552.8 ms | 41.40 s |

Two more Liftoff flights on the same Omarchy PC (Hyprland, 1920×1080, RTX 3060)
measured live delivery and offline verification separately before the FLV change
(results recorded in `32ee2e6a`). Both decoded all 1,800
frames, with a keyframe at frame 301 and another on reconnect.

| Measurement | Flight A | Flight B |
|---|---:|---:|
| Live test after monitor selection, including setup and recovery | 30.150 s | 30.150 s |
| Share cleanup | 0.007 s | 0.007 s |
| Offline decode and verification | 9.799 s | 9.805 s |
| First to last received frame, including recovery | 29.906 s | 29.921 s |
| Average delivery rate across all 1,799 intervals | 60.15 fps | 60.13 fps |
| Requested keyframe delay | 415.4 ms | 388.4 ms |
| First keyframe after disconnect | 550.9 ms | 545.9 ms |
| GStreamer input / output frames | 1,748 / 1,800 | 1,727 / 1,800 |
| GStreamer repeats / drops | 95 / 42 | 102 / 29 |
| Receiver gaps over 50 ms excluding restarts | 1 | 1 |
| Receiver gap p95 / maximum excluding restarts | 24.36 / 142.31 ms | 22.98 / 148.01 ms |

GStreamer's `videorate` adjusts capture to 60 fps. Its counters are sampled at output
frame 1,800, upstream of encoder restarts. Repeats accounted for 5.3% and 5.7% of
that output. These counts cannot establish how many distinct pictures the game
rendered. Drops here occur before transmission. The receiver gap statistics include
the final frame, which used to wait for FFmpeg to exit.

| Median host timing per frame | Flight A | Flight B |
|---|---:|---:|
| Raw frame transfer into FFmpeg | 1.19 ms | 1.33 ms |
| End of transfer to first H.264 delimiter read | 3.75 ms | 3.12 ms |
| Delimiter read to packet send | 16.67 ms | 16.83 ms |
| Packet send to localhost read | 0.10 ms | 0.10 ms |

The FFmpeg interval includes scaling, encoding and pipe delivery. The old sender waited
for the next delimiter or end of stream to identify a complete picture, which took
about one frame interval in both flights.

#### Liftoff with the FLV reader

At `8a7778f4`, a 1920×1080 Liftoff flight on the same PC delivered all 1,800 frames
in a 30.081 s live test. The requested keyframe arrived at frame 301 after 361.1 ms.
The first keyframe after the forced disconnect at frame 900 arrived after 533.6 ms.
Both streams decoded independently in 9.178 s of offline verification.

| Host measurement | Median | 95th percentile | Maximum |
|---|---:|---:|---:|
| FFmpeg input complete to packet send | 3.86 ms | 10.31 ms | 217.01 ms |
| First FLV tag read to packet send | 0.05 ms | 0.11 ms | 1.19 ms |
| Packet send to localhost read | 0.11 ms | 0.18 ms | 0.86 ms |
| PipeWire input gap excluding restarts | 16.75 ms | 19.72 ms | 306.59 ms |
| Receiver gap excluding restarts | 16.70 ms | 19.81 ms | 306.01 ms |

The median wait after reading encoded data fell from 16.67–16.83 ms to 0.05 ms.
Delivery averaged 60.50 fps over 29.734 s from first to last frame, including recovery.
GStreamer counted 1,716 inputs, 150 repeats (8.3% of output) and 66 drops.
Outside restarts, ten input gaps and four receiver gaps exceeded 50 ms.
That run recorded only summary statistics, so the cause of those pauses remains open.

#### Reading the frame gap report

The recovery and endurance tests list frames where any checkpoint had a gap over 50 ms.
The report skips comparisons across encoder restarts. If more than 20 frames qualify, it
shows the 20 with the largest receiver gaps in frame order.

- `Frame` counts from one for the whole test. `In run` starts over at one each time
  FFmpeg starts.
- `Wait ms` measures time in `select` watching the capture pipe before the first
  bytes of that frame move. Scheduling delays can contribute to this time.
- The remaining columns show milliseconds since the previous picture reached
  the same checkpoint. `Start` and `Filled` mark the first and last raw transfers
  into FFmpeg. `Tag` marks the first read of encoded data, `Send` the start of the
  socket write and `Receive` the completed read on localhost.

A long `Start` gap with little `Wait ms` can follow a slow transfer of the previous
frame. Check whether the gap persists through `Receive` before treating it as a
playback interruption. A long wait that also appears at the receiver points to
delayed input. These measurements alone cannot distinguish game rendering,
compositor scheduling and capture delays.

For listed frames with `Wait ms` over 50, a second table shows the longest
buffer gaps over 50 ms at three points in the capture helper. It uses the
same monotonic clock as the sender. A gap matches if it ended after the
previous raw frame finished transferring and by the time this transfer began.
A dash means no matching gap was recorded.

| First column showing a gap | Where to look next |
|---|---|
| `Source` | Buffers were already late leaving `pipewiresrc`. Check source delivery, scheduling and whether downstream work blocked the capture thread. |
| `Before rate` | Check video conversion and delivery to the input of `videorate`. |
| `After rate` | Check frame timestamps and how `videorate` adjusts the stream to 60 fps. |

These probes record times only during recovery and endurance diagnostics. A source gap
alone cannot identify a game, compositor or PipeWire fault.

#### Liftoff frame gap results

At `125c0bca`, the 1920×1080 flight took 30.079 s including recovery. All 1,800
frames decoded in a separate 9.870 s verification. Delivery averaged 60.48 fps
over 29.743 s. GStreamer counted 1,709 inputs, 139 repeats (7.7% of output)
and 48 drops. The requested keyframe arrived at frame 301 after 440.9 ms.
The first keyframe after the forced disconnect arrived at frame 901 after 553.0 ms.

Outside those restarts, only two receiver gaps exceeded 50 ms. Both came after
the reconnect. The table shows the input wait and consecutive frame gaps in ms.

| Frame | In run | Wait | Start | Filled | Tag | Send | Receive |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,005 | 105 | 304.27 | 305.72 | 305.55 | 303.45 | 303.47 | 303.54 |
| 1,023 | 123 | 191.72 | 194.08 | 193.75 | 183.54 | 183.56 | 183.64 |

Both pauses were visible before the sender began transferring the frame to
FFmpeg. The other six long input gaps occurred at frames two and four of each
encoder run. Their receiver gaps stayed under 10 ms.

#### Liftoff with capture probes

Two 1920×1080 Liftoff flights at `7f387fc3` used the new capture checkpoints
and the unchanged 1,000 ms keepalive. Both delivered a requested keyframe at
frame 301 and reconnected with a keyframe at frame 901.

| Measurement | Run 1 | Run 2 |
|---|---:|---:|
| Frames decoded on the PC | 1,800 / 1,800 | 1,800 / 1,800 |
| Live time including setup and recovery | 30.128 s | 30.092 s |
| Average delivery from first to last frame including recovery | 60.47 fps | 60.47 fps |
| GStreamer repeats / drops | 117 / 52 | 76 / 69 |
| Requested keyframe delay | 429.6 ms | 337.0 ms |
| First keyframe after disconnect | 515.2 ms | 431.6 ms |
| Receiver gap p95 / maximum excluding restarts | 22.50 / 33.08 ms | 18.45 / 34.30 ms |
| Receiver gaps over 50 ms excluding restarts | 0 | 0 |

Each run had six input gaps over 50 ms at frames two and four of each encoder
run. None caused a receiver gap over 10 ms. Neither flight triggered the
capture gap table. The earlier long input waits remain unexplained, so these
runs cannot locate the delay within the capture pipeline or confirm a fix.

### Measuring the sender with generated video

To test without sharing a screen, the following opt-in check starts a private PipeWire
server and runs two generated GStreamer sources. It needs NVENC, `pipewire`,
`pw-dump`, `pw-link`, `gst-launch-1.0` and the portal helper's GStreamer dependencies.
It substitutes the private video node for the desktop picker and adds a one-frame
queue before `videorate` to keep the generator moving during encoder restarts.
It rejects runs where at least half the generated output consists of repeats.

```bash
N3_TEST_PIPEWIRE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_pipewire.py
```

Use `-k scaled` for just the 2560×1600 scaling test or `-k pauses` for the
1920×1080 test with four input pauses. The first two suppress frames at the
PipeWire source pad and should register at all three checkpoints. The last
two suppress frames at the input to `videorate` and should register only in
the two rate columns.

On the Omarchy PC, a continuous 1080p control run showed six input gaps over
50 ms, all at frames two and four of the three encoder runs. No receiver gap
exceeded 50 ms. In the original test, suppressing input just before `videorate`
at 2, 9, 18 and 24 seconds produced ten input
gaps and four receiver gaps over 50 ms. All 1,800 frames decoded in each run.

| Input suppressed for | Frame | Wait ms | Receiver gap |
|---|---:|---:|---:|
| 80 ms | 124 | 81.97 | 83.71 ms |
| 125 ms | 544 | 131.94 | 133.98 ms |
| 180 ms | 1,084 | 181.93 | 182.88 ms |
| 290 ms | 1,444 | 298.63 | 301.10 ms |

This reproduced the earlier Liftoff gap counts with a known cause in the test.
The [instrumented flight](#liftoff-frame-gap-results) showed the same pattern
of input waits reaching the receiver, with two pauses instead of four.

#### Keepalive experiment

In a separate private test, the generated 1080p source paused upstream of
PipeWire for the same four intervals. Both runs decoded 1,800 frames. To check
for stale content, the test compared checksums of 12 rows of the generated
pattern's luma plane after rate conversion. The desktop diagnostic does not
read pixels for this comparison.

| PipeWire keepalive | Receiver gaps over 50 ms outside restarts | Longest gap | Longest run of repeated samples |
|---|---:|---:|---:|
| 1,000 ms (default in this project) | 4 | 333.46 ms | 15 |
| 33 ms (test only) | 0 | 41.59 ms | 19 |

The shorter interval resends the last buffer when input stops. It kept packets
moving while the sampled content stayed unchanged. The default remains 1,000 ms
so the next flight can expose pauses at the source.

#### Sender timing with scaling

The scaling comparison below uses one baseline and two FLV runs on the same RTX 3060.
All three runs decoded 1,800 frames at 1080p, recovered at frame
301 and reconnected after frame 900.

| Host measurement | Raw H.264 (`32ee2e6a`) | FLV run 1 | FLV run 2 |
|---|---:|---:|---:|
| Median from complete FFmpeg input to packet send | 21.63 ms | 5.32 ms | 5.02 ms |
| 95th percentile for the same interval | 25.92 ms | 9.24 ms | 9.31 ms |
| Median from first delimiter or tag read to packet send | 17.08 ms | 0.06 ms | 0.06 ms |
| Requested keyframe delay | 457.9 ms | 434.5 ms | 452.2 ms |
| First keyframe after disconnect | 547.4 ms | 539.2 ms | 545.7 ms |

The first two rows use the same start and end points for each picture in both
versions. This includes time spent inside FFmpeg. For the original sender, the
two recorded intervals were added per frame before calculating percentiles.
The roughly 16 ms improvement applies to this generated source. The
[Liftoff retest](#liftoff-with-the-flv-reader) measured the shorter wait in flight.
Neither test measures headset latency.

In a separate 360-frame NVENC pattern test, every decoded NV12 frame matched
both the original FLV decode and a raw H.264 run. Fresh decoders also succeeded
at zero-based frames 120 and 240. The largest reconstructed frame was 51,457 bytes.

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
