# Status

N3/0600 decoding and player-client study, 2026-12-01: the
[two offline follow-ups](N3_0600_DECODING_PLAYER.md) are complete. All six
published TBIE candidates failed plaintext validation on both retained inputs.
The stock player has a local client interface and selected normal-policy IPC
permissions, but its singleton branch shares the existing backend and cleanup
is not an isolated inverse. No qualified access path, client implementation,
or video result emerged. No live test follows; the goggles can remain off.
The [evidence index](n3-0600-decoding-player-evidence.json) records the checks,
41 new native-analysis records, input hashes and remaining limits.

N3/0600 authorization and policy follow-up, 2026-12-01: the
[bounded feasibility review](N3_0600_AUTHORIZATION_POLICY.md) found no applicable
local decoding path for the encrypted verifier and did not recover native init.
It decoded both retained policy candidates: the debug policy broadens ADB,
shell, and `su` permissions, including `su` permission to change enforcement;
neither policy marks domains permissive. Actual reload and restoration remain
unresolved. Upstream 0500/1100 reports corroborate unsuccessful Goggles 3
service-mode enablement. No live test qualifies; the goggles can remain off.
Public research notes now use generic host descriptions.

Bounded N3/0600 secure-debug follow-up, 2026-12-01: the
[native access investigation](N3_0600_SECURE_DEBUG.md) resolved the success
callback to USB ADB enablement and a SELinux policy-reload request. The exact
UUID-matched authorization component was found, but its payload is encrypted;
authorization and state removal remain unresolved. The archived ADB daemon also
has conditional root/authentication behavior and an IPv6 wildcard TCP path.
No live test is justified, and no root or video result is claimed. The goggles
can remain off. The [evidence index](n3-0600-secure-debug-evidence.json) records
the static findings, provenance limits, and removal ledger.

Offline N3/0600 access review, 2026-12-01: the
[temporary-access gate](N3_0600_TEMPORARY_ACCESS.md) found no candidate meeting
the approved compatibility and cleanup requirements. The Goggles 3 enable
packet lacks a verified N3 handler. The archived N3 security service requires
TEE authorization and has unresolved state rollback; its ADB hook changes USB
composition. Stages 2–3 of the experimental client plan were not started, and
no device test or video result followed. The N3 can remain off.

Fork update, 2026-11-30: **Goggles N3 answers heartbeat/identity over USB as `E3T ZV300`;
video input remains unproven.** One approved probe sent two packets, received valid matching
replies, released the interface cleanly, and preserved the cached USB state. The owner confirmed
that the normal goggles interface was still visible. No simulator/video or privileged command was sent.
Offline analysis of a public 0600 archive found a retained simulator stream parser, but disabled
simulator support and a stub media implementation. The media-player investigation did not establish
another stock USB input. A [second offline pass](N3_STOCK_FOLLOWUP.md) traced real network-player
code and a disabled DLNA mode, and compared 0900/1000 archives; neither lead established a usable
stock receiver. The [root-risk review](N3_ROOT_RISKS.md) also found the published loader's fixed
addresses outside the 0600 UI library's loadable segments. No simulator/video experiment,
firmware change, or N3 streaming backend is justified by these findings.
A later [passive USB network check](N3_USB_NETWORK.md) found a link but no traffic or
Ubuntu-side IP configuration. Offline code tracing recovered `192.168.60.2` as the stock
RNDIS address. The approved address-resolution check received a matching reply to its first
request and stopped, with the socket closed and cached USB/host network configuration
unchanged. No IP application traffic, network video service, or playback is established.
The approved [stock service investigation](N3_STOCK_SERVICES.md) is also complete: FTP has
a listener implementation but no identified playback operation; the native player exposes
local Binder source selection, with no traced stock PC command to reach it. The inspected
streaming handlers target an uncreated Wi-Fi broadcast mode or change media state. No new
diagnostic or live experiment is justified; the goggles can remain off. This phase used
offline artifacts only, and all 64 unit tests plus the offline DUML self-check passed.
The later [focused UI/IPC investigation](N3_UI_IPC.md) resolved the local UI-to-player
chain and its network-source acceptance. The inspected stock UI command dispatcher
offers navigation/status/input operations, with no established PC source-selection
command. Stages 4–6 have not advanced to hardware testing or Windows integration.
This follow-up changed documentation only and sent no device packets.
A subsequent [stage-4 prerequisite check](N3_STAGE4_GATE.md) found the optional
liveview command controller disabled by the inspected configuration. Remaining
data-share and local-player candidates did not establish PC input; stages 4–6
remain technically blocked despite permission to continue within the existing scope.
The approved [continuation plan](N3_CONTINUATION_PLAN.md) is now closed by a
[bounded host-control report](N3_HOST_CONTROL.md): two official packages screened,
three firmware candidates examined, and all 213 command-registry rows classified.
Fly's protected code and Assistant's installer leave host-command tracing
incomplete; 84 registry rows remain unresolved and most newly examined rows have
dispatcher coverage only. No qualifying PC input operation was established.
No device operation or streaming result followed; the goggles can remain off.
The subsequent [Assistant unpacking and control trace](N3_ASSISTANT_CONTROL.md)
resolved that package's installer barrier. Its N3 UI profile and selected native
paths were recovered: the goggles plugin registers maintenance routes, while
the simulator command launches the PC's simulator executable. No stock PC-to-N3
video operation was established; no hardware session, settings change, or streaming
backend followed. The later [shared-controller trace](N3_SHARED_CONTROLLER.md)
resolved the parameter handler and base text/binary dispatcher: numeric writes,
named table commands, and a registered-command-list response for unknown commands.
It found no generic video/source forwarding path. N3 table contents and downstream
firmware effects remain unverified; hardware testing stays paused and the goggles
can remain off.
The [table-definition follow-up](N3_TABLE_DEFINITIONS.md) then decoded all four
shared templates and the 1,038-entry alias map. The compiled ZV300 profile enables
the table manager, but the files only label existing device table items. No
qualifying media operation emerged from the bounded screen or selected 0600
literal comparison. This closes the Assistant-table lead; no live test or Windows
streaming implementation follows. The N3 can stay off. Root is not proved necessary.
The approved [Fly recovery and media-control pass](N3_FLY_RECOVERY.md) subsequently
recovered 22 protected DEX files with all original checksums intact. Its three
screened groups establish latency/source controls and a Goggles 3-only entry
in the inspected Wi-Fi screen-mirror map; none establishes N3 PC input.
At that boundary native SDK tracing was incomplete after analysis/tool limits.
The subsequent [targeted native pass](N3_NATIVE_SOURCE_SELECTION.md) resolved
that obstacle. It matched the one-byte latency command to a 0600 media-server
handler, found a false default start predicate in MasterScreen logic, and traced
N3 receiver selection to an 11-byte live-view control packet. None establishes
PC video input. The subsequent [source-management trace](N3_SOURCE_MANAGEMENT.md)
resolved `MasterScreenSource` / `ManageSDRSource` to shared value-converter
registrations and followed their Java/JNI boundary. Generic device capability
dispatch is separate; no N3 source-ID-to-receiver mapping was established.
The bounded lead is closed pending new concrete evidence. No hardware test or
Windows backend qualifies, the N3 can stay off, and root is not proved necessary.
The fork adds descriptor-only Linux diagnostics and explicit Goggles 3 gates before service mode,
driver binding, and receiver deployment. Unknown models and ambiguous selections stop instead of
falling through. See [GOGGLES_N3.md](GOGGLES_N3.md) for evidence, checks, and the completed identity probe.
The active probe is Linux-only and requires explicit `--execute`; its default prints the packet
plan without device access. The historical upstream release results below have not been repeated
on this branch's hardware.

Updated: 2026-11-29, version 1.2.0.

## In short

**Works today on DJI Goggles 3:** the PC screen shows inside the goggles over the USB cable, 1080p, about 100 frames per second on a graphics-card encoder (60 on the processor), with head tracking forwarded to opentrack. One file, `ShramkoGogglesLink-Setup-1.2.0.exe`, does everything and needs nothing else installed.

- Download (e-mail gate): https://drony-bydgoszcz.flyreelstudio.eu/en/dji-goggles/
- 35 s demo: https://youtu.be/kaMC9F0RkKg

**DJI Goggles Integra / Goggles 2:** the path is designed (see [ARCHITECTURE.md](ARCHITECTURE.md)) but not built or tested yet.

## Why 1.2.0 exists

1.1.0 passed every PC state we could think of and still showed its owner one line, `Waiting for the goggles...`, and nothing else - on two computers. The program was right: Windows did not see the goggles at all. It was useless anyway, because it did not say so and did not say why.

The cause was read out of the goggles' own logs (kernel log and boot log of each start, `/blackbox/system/kmsg.log*`, `lk_log_*`), not guessed:

| Time that night | What the goggles did | What the PC saw |
|---|---|---|
| 02:41 | switched on with no cable in (`vbus: 0`); 13 s later their USB-C port went into host role - the mode for a phone | nothing |
| 02:45, 02:52 | cable plugged into a PC; the port stayed in host role | nothing |
| 02:53 - 03:03 | nobody wore them: deep sleep for exactly 10 minutes | nothing |
| 03:03 | woke up by timer, switched themselves off and, having USB power, restarted into charging mode | all USB interfaces, but no answer to any command |
| 03:05 | switched on by the power button with the cable in: port in device role | goggles; 1.1.0 went on to the picture by itself |

Checked afterwards on purpose: with the port forced into host role while the cable to the PC was connected, the goggles did not return to device role by themselves in 75 seconds.

What 1.2.0 does about it:

- After 12 seconds without goggles it says what the PC sees right now (no DJI device at all; a DJI device that is not goggles, by name; a USB device Windows could not identify, which means cable or port; whether these goggles worked on this PC before) and what to do, in the order of likelihood. Then one line every minute. Everything goes to the log too.
- A USB device that appears while it waits and is not the goggles is named at once.
- Goggles that are on USB but silent (switched off, charging) no longer end the program after a while: it explains and keeps waiting.
- It no longer mistakes a DJI drone on another port for the goggles: DJI gives the same USB id (2CA3:0020) to several products, so the device is picked by the name it reports (`Goggles3-...`).
- Right after plugging in it waits for Windows to finish attaching the interfaces before it decides that a driver is missing.
- The version is in the file name, in the file properties, in the window title and in the first line. The file has its own icon.

1.1.0 (same day) fixed three other-PC failures of 1.0, each reproduced first: an open DJI Assistant 2 that keeps the goggles to itself; DJI's renamed USB driver (`libusb0_device.dll` since August 2023); no NVIDIA card. It also removed the need for any DJI software (Windows' own WinUSB driver is bound on the first run, one Windows confirmation).

## Tested 2026-11-29, version 1.2.0

The file that is published: `ShramkoGogglesLink-Setup-1.2.0.exe`. Every row ended with the goggles' own report of frames on their display (the `READY` line is printed only then). PC: Windows 10 22H2, RTX 4090; goggles: DJI Goggles 3, firmware 01.00.1400.

| What | Result |
|---|---|
| Goggles in stock mode (freshly restarted), new DJI driver 5.0.0.7 (`libusb0_device`) | READY in 23 s, 942 frames shown in the next 10 s |
| Goggles taken off USB for 40 s while streaming (their port switched off from inside the goggles) | "connection ended", the explanation after 12 s, picture back by itself 56 s after the port went off |
| Goggles restarted while streaming (as switched off and on with the window open) | picture back by itself in 34 s |
| Program started first, goggles invisible for 60 s (port in host role, as when they are switched on before the cable) | explanation after 12 s, picture as soon as the goggles appeared |
| Encoder forced to the processor (`--encoder=libx264`) | READY, 60 fps, 0 frames dropped by the goggles |
| Picture itself: `scripts/roundtrip_frame.py` sends test frames and reads the decoded picture back from the goggles | NVIDIA (1 slice) and x264 (17 slices) both come back complete and correct |

Tested on 1.1.0 the same day and **not repeated on 1.2.0** (they need administrator rights on the test PC to swap drivers): old DJI driver 4.8.13 (`libusb0_dji`); no DJI driver at all, WinUSB bound by the program; WinUSB already on the interface; DJI Assistant 2 open; `--restore-usb`; a temp folder with non-English letters; the SELinux address search. In 1.2.0 these branches are the same code, with one addition: before deciding that a driver is missing the program now waits about 6 seconds for Windows to finish attaching the goggles (that wait is checked in the simulation, not on hardware).

The messages for states that cannot be produced on a desk are checked with made-up USB pictures: `python scripts/simulate_waiting.py` (nothing on USB, a device Windows cannot identify, a drone instead of goggles, goggles charging and silent, goggles appearing late, no driver, interfaces not attached yet).

## Not tested, said plainly

- The cable was not pulled by hand and the power button was not pressed by hand in the 1.2.0 runs: the goggles were taken off USB, put into host role and restarted from inside (root shell). What a hand does was seen once, by accident, in the night described above.
- Goggles in charging mode (switched off, on USB power) with 1.2.0: the new message is checked only in the simulation. 1.1.0 met this state live and went on when the goggles were switched on; that code path is the same.
- AMD (`h264_amf`) and Intel (`h264_qsv`) encoders: built in, never run on real AMD or Intel hardware. If one fails to start or the goggles show nothing with it, the program moves on to the next encoder by itself.
- A second physical PC. The other-PC states were produced on one machine by installing and removing the real driver packages.
- Other goggles firmware than 01.00.1400. For unknown firmware the SELinux address is searched for; the search finds the right address on 01.00.1400.
- Windows 11 and Windows 10 older than 2004.

## What changes on the PC and on the goggles

PC: nothing is installed. On a PC where the goggles' control interface has no driver, Windows' in-box WinUSB driver is assigned to that one interface. `ShramkoGogglesLink-Setup-1.2.0.exe --restore-usb` undoes it; installing DJI Assistant 2 later also takes the interface back.

Goggles: service mode (ADB, root) and SELinux permissive last until the goggles are switched off. The receiver files are copied to `/vendor/natartos/` (the `/system` partition is never written); they stay there after a reboot but are only started by this program.

## Not yet

1. Integra / Goggles 2 path (goggles-bridge).
2. Latency measured end to end (not measured; do not quote a number).
3. macOS, Linux.
4. Code signing of the installer (Windows SmartScreen shows "unknown publisher": More info, Run anyway).

## Build

- Goggles side: `bash goggles-mods/build.sh` (unmodified natartos PR #5 sources, pinned in `scripts/fetch_upstreams.ps1`).
- Installer: `powershell -ExecutionPolicy Bypass -File scripts\build_onefile.ps1` (PyInstaller, spec in `packaging/`). The version is written once, as `__version__` in `shramko_goggles_link.py`; the build puts it into the file name and the file properties.
- Icon: `python packaging/icon/make_icon.py` draws `packaging/icon/shramko-goggles-link.ico` (16 to 256 px) and the 1024 px PNG.
- From source: `python shramko_goggles_link.py`.
