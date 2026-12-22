# Can the bundled N3 receiver run on firmware 01.00.0600?

**Keep the H.264 sender. Leave live video disabled on 0600.** The [firmware inventories](#library-comparison-on-2026-12-22)
report identical decoder library hashes on 0600 and 0900. The hardware abstraction
library (HAL) has different file hashes, yet the [function indexes](#function-comparison-for-0600-and-0900)
match for all 12 HAL functions required at startup. Whether the Android loader
can resolve them and the display can recover on 0600 remains unverified.

This offline review covers the [OpenN3Display v0.4.2 receiver](../goggles-mods/dist-n3-video0/README.md)
in Linux branch revision `ee9cc617` on 2026-12-21. The owner reported `01.00.0600`.
The [archive study](../docs/research/n3/N3_FIRMWARE_0600.md) describes a matching version
label. It did not authenticate the archive or compare its files with this headset.

## Omarchy integration decision after the Liftoff tests

**The PC can sustain the local flight test. Headset playback remains blocked.**
This follow-up covers the checkout at `9c5ad58f`. The pinned receiver sources and
Android binary are unchanged since the original review. The source and binary
checksums match the [build pins](../tests/test_n3_receiver_separation.py).
The PC tests compile the C source against host libraries. They do not run
the Android binary.

| Question | Evidence | Decision |
|---|---|---|
| Can Omarchy capture Liftoff while maintaining the N3 connection? | The [physical adapter retest](README.md#check-n3-connectivity-during-a-simulator-flight) decoded 18,000 1080p frames locally, received 12 of 12 ICMP replies and verified host network restoration. | Keep PipeWire, NVENC H.264 and temporary addressing. ICMP samples do not measure video throughput. |
| Did that flight exercise the goggles receiver? | [Flight mode](n3_network.py) uses the [Python localhost receiver](n3_linux.py) and FFprobe. The [C receiver test](../tests/n3_receiver_stream.h) uses a generated source, FFmpeg decoding and simulated display callbacks. | No flight has joined Liftoff, the pinned receiver and the physical display on this firmware. |
| Is the firmware ready? | The [firmware table](../orchestrator/n3_firmware.py) records an incomplete test. The [launcher test](../tests/test_n3_video0.py) checks three spellings of 0600 and refuses each before device access. | Retain the restriction. Check the [HAL interface](#next-decision) and seek independent playback and recovery results for this build. |
| Can cleanup be trusted on the headset? | Host rollback succeeded after DHCP retries. Tests simulate restoration of the DJI service. | Require separate confirmation of a visible, responsive DJI screen after stop, startup failure, interrupted USB and restart. A service status or restored network profile alone cannot confirm this. |

### Capture and reconnect timing

The [screen picker](n3_linux.py) allows 65 seconds for the first frame.
The [receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c) waits
60 seconds for its first client once it starts listening. Starting the receiver
before monitor selection could exhaust that window. The [offline controller](README.md#check-capture-startup-and-cleanup-together)
requires a complete picture before simulated network setup or display changes.

The receiver allows three seconds for reconnection after it detects client
loss. The Linux sender starts its own three-second deadline when it detects
the loss. Encoder shutdown, retry delays, connection attempts and the complete
receiver greeting share this time. The retry limit may end recovery sooner.
The two sides can detect loss at different times, and a timely greeting does
not guarantee a decoded picture within three seconds. The [deadline tests](#receiver-deadlines-on-localhost)
check both sides on localhost.

## What can move from Windows to Linux

Both the [pinned OpenN3Display manifest](https://github.com/nitinbngowda/OpenN3Display/blob/38f6c0dcd09d975707f760bfec55e35827adbafa/device/compatibility.json)
and the [newer snapshot at 9d6d3bab](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/compatibility.json)
list only `01.00.0900`. The [0.5.0 results](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/CHANGELOG.md#L72-L85)
separate a live 0900 run from a Linux socket test using a decoder stub.
On 2026-12-22 the project still listed only 0900. [Linux PR #56](https://github.com/nitinbngowda/OpenN3Display/pull/56)
reports Wayland control of an analog receiver on 0900 and excludes digital PC
streaming. I found no OpenN3Display demonstration of PC video on 0600.

| Component | Omarchy decision |
|---|---|
| Capture and encoding | Keep PipeWire and FFmpeg NVENC. The [native sender](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/host/dxgi-nvenc-sender/n3_dxgi_nvenc.cpp#L3-L49) uses Windows DXGI and D3D11. Its timing measurements do not apply to PipeWire. |
| TCP and feedback | The [generated](README.md#automatic-recovery-on-localhost) and [desktop](README.md#recovery-during-a-simulator-flight) recovery tests handle [four-byte replies](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/video0-rx/v0_link.h#L32-L57) by restarting FFmpeg for an early IDR and reconnecting after TCP loss. The standard desktop benchmark still relies on periodic keyframes. |
| Error recovery | Reuse [upstream test scenarios](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/video0-rx/test_video0_rx_framing.c#L323-L550). The [newer receiver](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/video0-rx/v0_rx_serve.h#L203-L350) tolerates zero-length heartbeats and can discard some oversized frames. Our pinned reader closes on either. Send only 1 through 1,048,576 bytes per frame. |
| Hardware and cleanup | Keep live use disabled. The [upstream safety notes](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/docs/SAFETY.md#L33-L64) describe files that can remain until uninstall. A returning picture alone cannot verify rollback. |

The [local streaming test](README.md#run-the-n3-stream-through-a-simulated-display)
uses the pinned source with a PC decoder and simulated display. No newer upstream
code or binaries were installed. The test adds no persistent runtime settings.
To undo this milestone, revert its test and documentation commit on a clean branch.
The local reference `rollback/n3-before-loopback-a8cd91b0` records the starting tree.

## What matches and what remains open

### Library comparison on 2026-12-22

[PR #70](https://github.com/AndriiShramko/shramko-goggles-link/pull/70#issuecomment-7374628298)
links to [LAP87's per-file SHA-256 inventories, revision 31f5d8ec](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674).
The CSV paths are relative to `/system`. The following entries come from
`n3-0600.csv` lines 1075 and 1085 and `n3-0900.csv` lines 1078 and 1088.

| Firmware | Library in `lib64/` | Bytes | SHA-256 |
|---|---|---:|---|
| 0600 | `libduml_hal.so` | 944,976 | `0e3e489bbb69cc24662c6ff7b27914985b89f82672f4b093082ed74cfb02c9f4` |
| 0900 | `libduml_hal.so` | 944,976 | `3df35f7d26cfa6db2a18d8db5291bfecd341833c7eb001819ede14aa33b6ef41` |
| 0600 and 0900 | `libduml_vcodec.so` | 302,080 | `1ea128023f42ea8d738a6f19ff16b8a45f62258c22a236e68b9374be1c5a0cd6` |

**Cross-check.** All 50 selected records matched by path, byte count and full SHA-256,
including `build.prop` on each release. For [0600 build 24631](../docs/research/n3/N3_FIRMWARE_0600.md)
the comparison used 20 [stock files](../docs/research/n3/n3-firmware-0600-evidence.json),
11 additional files and the [codec screening record](../docs/research/n3/n3-stage4-gate-evidence.json#L143-L146).
The [stock follow-up](../docs/research/n3/n3-stock-followup-evidence.json) contains the
11 additional records and 18 selected files for 0900 build 29024. The CSVs supply
the two 0900 library hashes. Neither local inventory contains those two 0900 values.
This checks consistency between records. We did not authenticate the firmware
images or read the installed files on the owner's goggles.

Of 322 shared `.so` filenames directly under `lib64/`, 242 hashes match, 47 differ
at the same size and 33 files differ in size. The HAL is one of the 47.
The matching codec hash makes a change in that library less likely as an explanation
for any future playback failure. The receiver still relies on the HAL to open the
decoder, allocate and map buffers, acquire a display plane and return frames.

### Runtime evidence

The [OpenN3Display hardware notes for 0900](https://github.com/nitinbngowda/OpenN3Display/blob/38f6c0dcd09d975707f760bfec55e35827adbafa/docs/HARDWARE_AND_HEADTRACKING.md#L19-L28)
report **exactly the same byte counts** as the archived 0600 records for both DJI
libraries below. They also list all 14 names checked at startup, an 80-byte decoder
configuration and 256-byte stride alignment. This establishes a useful 0900 baseline.
The notes provide no library hashes. Equal sizes do not establish identical contents.

In a [separate upstream test on 0900](https://github.com/nitinbngowda/OpenN3Display/blob/38f6c0dcd09d975707f760bfec55e35827adbafa/docs/RESEARCH.md#L75-L81),
the direct `n3_video0_rx` receiver displayed 1,141 of 1,141 frames at a reported
60.26 fps. This was a Windows setup. We have no corresponding display measurement
for Omarchy or 0600.

| Dependency | Receiver targeting 0900 | Evidence for 0600 | What still needs verification |
|---|---|---|---|
| Android runtime | AArch64 ELF, `/system/bin/linker64`, `libc.so` and `libdl.so`. | [All three file hashes match](#android-loader-and-direct-dependencies) across builds. | The loader can resolve the receiver's imports and load both DJI libraries. |
| DJI hardware abstraction library | `libduml_hal.so` provides initialization, memory allocation, mapping and display functions. | [Archive inventory](../docs/research/n3/n3-stock-followup-evidence.json) records 944,976 bytes, SHA-256 prefix `0e3e489bbb69`. | Exported functions, argument layouts and callback behavior. |
| DJI decoder library | `libduml_vcodec.so` attaches the decoder and submits buffers. | [Library inventory](../docs/research/n3/n3-stage4-gate-evidence.json) records 302,080 bytes, SHA-256 prefix `1ea128023f42`. | Decoder initialization, H.264 output and buffer return. |
| Shared memory | The receiver opens `/dev/ion0` and maps stream and NV12 frame pools. | The retained indexes contain no device or buffer layout confirmation. | Availability, allocation limits, alignment and descriptor compatibility. |
| Presentation | It requests VIDEO0 plane 4 on display controller 0 through `/dev/dji_display`, then registers a frame return callback. | The [player study](../docs/research/n3/N3_0600_DECODING_PLAYER.md) records a 1920×1080 LCD configuration. | Plane availability, blending, frame ownership and return timing. Resolution alone settles none of these. |
| H.264 decoding | The receiver opens `/dev/vdec0` with reordering disabled. | The player study records AVC and HEVC declarations. The separate [0600 community report](README.md#how-to-interpret-the-community-reports) describes a different player. | A moving picture through this specific H.264 receiver. |
| Stop and recovery | The [host controller](../orchestrator/n3_video0.py) coordinates the stock display and receiver. The receiver also handles loss of its client. | The archived stock player may share a backend with the DJI interface. No end-to-end recovery result exists here. | Return to the normal DJI display after stop, USB loss and restart. |

The [stock comparison](../docs/research/n3/N3_STOCK_FOLLOWUP.md) found simulator mode
disabled on both releases. Remote playback was enabled on 0900 only. Neither finding
establishes a stock USB input for a live PC simulator. A [community comparison](https://github.com/AndriiShramko/shramko-goggles-link/pull/70#issuecomment-7371273186)
reported different hashes for the UI and two other decoder components. It did not compare
the two DJI libraries above, so those differences cannot establish a change in their interfaces.

### What matching sizes tell us

Three 0600 player libraries [list `libduml_hal.so` as a dependency](../docs/research/n3/n3-0600-decoding-player-evidence.json).
Comparing their full SHA-256 values with the [0900 inventory and section hashes](../docs/research/n3/n3-stock-followup-evidence.json)
shows why the two matching sizes in the hardware notes are insufficient.

| Player library | Bytes on 0600 / 0900 | Whole file | Executable section (`.text`) |
|---|---:|---|---|
| `libDjiMediaPlayerServer.so` | 110,064 / 110,064 | Different | Identical |
| `libOmxFFNetDemuxer.so` | 119,112 / 119,112 | Different | Different despite both sections being 69,280 bytes |
| `libOmxPlayer.so` | 605,432 / 605,200 | Different | Different |

These comparisons concern programs that use the HAL. The HAL's own executable
section could be unchanged even though its whole-file hash differs.

### Function comparison for 0600 and 0900

The [OpenDJI firmware matrix](https://github.com/LAP87/OpenDJI/blob/971e737642731bb64bf52b5ad774a8abe1b562b9/findings/firmware/zv300-firmware-matrix.md#L9-L17)
agrees with the archived package sizes and SHA-256 values for 0600 (build 24631)
and 0900 (build 29024). Its [function indexes](https://github.com/LAP87/OpenDJI/blob/971e737642731bb64bf52b5ad774a8abe1b562b9/findings/reversing/FUNCTION_INDEX.md#L3-L33)
identify each library by filename within a firmware release. They omit its path,
architecture and file hash, so the link to the exact `lib64` files is indirect.

All 2,119 HAL rows and 643 codec rows matched by name, indexed size and hash of
normalized decompiler output. The comparison counts each occurrence separately.
Seven required HAL names also have a short entry. Selecting just the first row
could compare two 16-byte stubs while overlooking a larger function.

| Required HAL name without `duss_hal_` | Indexed sizes in bytes on both releases |
|---|---:|
| `initialize` | 748, 16 |
| `device_open` | 972, 16 |
| `device_start` | 132 |
| `attach_ion_mem` | 420 |
| `mem_alloc` | 44, 16 |
| `mem_map` | 60, 16 |
| `attach_disp` | 348, 16 |
| `display_open` | 44 |
| `display_aquire_plane` | 48, 16 |
| `display_plane_blending_set` | 48, 16 |
| `display_register_frame_cycle_callback` | 48 |
| `display_push_frame` | 48 |

Both required codec entries matched (`attach_vdec` at 208 bytes and
`vdec_decstrm` at 132). The three detach functions each matched at four bytes.
These results cover all 17 names in the [receiver loader](#what-the-receiver-actually-checks).

As a control, the same comparison matched all 532 rows in `libDjiMediaPlayerServer.so`,
370 of 373 in `libOmxFFNetDemuxer.so` and 388 of 1,122 in `libOmxPlayer.so`.
It detected differences in both players with differing executable sections above.
Normalization can hide changes, and matching entries cannot establish ELF export
visibility, buffer layouts or driver behavior.

To reproduce, save `fw-0600.csv.gz` and `zv300-0900.csv.gz` from the
[pinned index directory](https://github.com/LAP87/OpenDJI/tree/971e737642731bb64bf52b5ad774a8abe1b562b9/findings/reversing/index)
in one directory. The [offline test](../tests/test_linux_n3_hal.py) verifies both
archive hashes and derives the requested names from the bundled C source.

```bash
N3_FUNCTION_INDEX_DIR=/path/to/index .venv/bin/python -m pytest -q -s tests/test_linux_n3_hal.py
```

### Android loader and direct dependencies

The [bundled receiver](../goggles-mods/dist-n3-video0/README.md) targets Android
API 28. GNU `readelf` found one interpreter and two direct dependencies. All three
have matching whole-file SHA-256 values in the [two inventories](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674).

| Path under `/system` | CSV line on 0600 / 0900 | Bytes | SHA-256 on both |
|---|---:|---:|---|
| `bin/linker64` | 159 / 159 | 1,593,536 | `72a1d9b82b539534327945bef3244a6b855970012fc90a692292418df1b752db` |
| `lib64/libc.so` | 1031 / 1034 | 1,137,624 | `a9b8ea8502c77577a449404d5d1849554a6eb5d7082615ef28972076f1f39e45` |
| `lib64/libdl.so` | 1061 / 1064 | 9,944 | `51077902e744c1de57e6baf5d672b8da15a08e2451ff324356aebe5c934e06cd` |

All 56 imports request the `LIBC` symbol version. Android 9's public AArch64
[libc map](https://github.com/aosp-mirror/platform_bionic/blob/android-9.0.0_r1/libc/libc.map.txt#L3-L1219)
lists the 52 functions and the variable `stderr`. Its
[libdl map](https://github.com/aosp-mirror/platform_bionic/blob/android-9.0.0_r1/libdl/libdl.map.txt#L19-L26)
lists `dlopen`, `dlsym` and `dlerror`. Both OpenDJI libc indexes omit the exact
names `_exit`, `fopen` and `ftell` even though all three appear in the Android
map. The actual firmware export tables would settle those lookups.

On both releases, the stock `test_disp` index contains all 14 HAL names and
`test_vdec` contains all three codec names used by the receiver. Their short
entries could be import stubs. Neither program was run.

### Check an archived DJI library offline

The [ELF test](../tests/test_linux_n3_hal.py) uses GNU `readelf` on Linux.
The first command needs only this checkout. The second accepts one existing
HAL or codec library at a time and checks its SHA-256 against the
[inventory](#library-comparison-on-2026-12-22) before inspection.
Neither command loads a library or contacts the headset.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_hal.py::test_n3_receiver_elf
N3_ELF_FILE=/path/to/libduml_hal.so .venv/bin/python -m pytest -q -s tests/test_linux_n3_hal.py::test_n3_library_elf
```

For each HAL and the shared codec, record the file hash, `.text` SHA-256,
ordered `DT_NEEDED` list and matching dynamic function exports. The check
counts directly defined, visible functions, including default symbol versions.
An absent direct export warrants checking the library's dependencies. A
successful static check still leaves loader search paths, calling conventions
and hardware behavior untested. No pinned DJI library files were available
for this review.

### Check a complete update without installing it

The [0600 archive study](../docs/research/n3/N3_FIRMWARE_0600.md#method-and-verification-limits)
and [0900 follow-up](../docs/research/n3/N3_STOCK_FOLLOWUP.md) describe plaintext
Android update packages. The [offline archive test](../tests/test_linux_n3_archive.py)
accepts either of those exact files. Start with 0600. Only the second HAL
comparison requires 0900, since the two codec hashes match.

| Update | Build | Expected archive bytes |
|---|---:|---:|
| `V01.00.0600_zv300_dji_system.bin` | 24631 | 212,264,960 |
| `V01.00.0900_zv300_dji_system.bin` | 29024 | 222,156,800 |

Use Python 3.11 or later with pytest, `brotli`, `debugfs` and GNU `readelf`.
Keep the input outside the checkout. No device, elevated privileges, network
connection or firmware update is needed.

```bash
N3_FIRMWARE_ARCHIVE=/path/to/V01.00.0600_zv300_dji_system.bin \
  .venv/bin/python -m pytest -q -s tests/test_linux_n3_archive.py::test_n3_archive
```

The test checks archive size and SHA-256 before parsing. It verifies the embedded
ZIP digest, reconstructs only the system image in a private temporary directory
and checks its hash before reading the two libraries with `debugfs`. Each library
must match its recorded firmware hash before ELF inspection. Nothing is mounted
or executed from the archive. The temporary directory is removed on normal
completion and test failure. Matching the research hashes establishes consistency
with those records, without authenticating DJI signatures or this headset.

On 2026-12-22 both historical download links returned HTTP 403. A synthetic
update exercised both record formats, including rejection of altered archive,
ZIP, image and library hashes. The original packages remain untested here.

## What the receiver actually checks

The [receiver source](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c) loads the DJI
libraries at runtime in `load_hal`. Looking at the ELF's linked libraries alone misses
both. The bundled binary passed its checksum check and contains all 17 function names
looked up in the source. The startup condition checks 14 for non-null addresses.

The following names omit the common `duss_hal_` prefix and preserve the spelling
`aquire` used in the source. OpenN3Display lists every name in the middle column for
0900. The last column shows the subset also present in a separate
[0900 community string search](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7531728774).
A string match cannot prove a function is exported or that its arguments match.

| Library and role | Startup checks listed by OpenN3Display | Names in the community string search |
|---|---|---|
| HAL initialization | `initialize`, `device_open`, `device_start` | `initialize` |
| HAL memory | `attach_ion_mem`, `mem_alloc`, `mem_map` | `attach_ion_mem` |
| HAL display | `attach_disp`, `display_open`, `display_aquire_plane`, `display_plane_blending_set`, `display_register_frame_cycle_callback`, `display_push_frame` | `attach_disp`, `display_open`, `display_aquire_plane`, `display_push_frame` |
| Video codec | `attach_vdec`, `vdec_decstrm` | Both |

The receiver also looks up `detach_ion_mem`, `detach_disp` and `detach_vdec` and passes
them to the hardware library. Its initial check omits those three. Their absence could
still affect later behavior. None of the 17 exact names appears in the 20 checked-in
N3 research JSON files. Those files contain selected observations, not full export lists.

Even a match on every name leaves the binary interface to check. For the
[default 1080p configuration](../orchestrator/n3_video0.py), `init_pipeline` assumes
80-byte decoder-open and 48-byte decoder-start structures, 456-byte stream descriptors
and 816-byte frame descriptors. It aligns each NV12 row to 2,048 bytes at this width.
Eight 1 MiB input buffers and eight 3,346,432-byte output buffers total about 33.5 MiB
before driver overhead. These are requirements calculated from the pinned source.
The [PC frame-reader test](README.md#test-the-bundled-receivers-frame-reader) replaces
the decoder and skips memory and display initialization.

### Would updating the receiver help on 0600?

The [v0.6.3 snapshot](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/CHANGELOG.md)
keeps the [same five structure declarations](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/video0-rx/n3_video0_rx.c#L40-L90)
and [library loader](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/video0-rx/n3_video0_rx.c#L498-L670)
as our pinned v0.4.2 source. The only change found in `init_pipeline` concerns
logging the buffer size. Upgrading would leave the same decoder and display requirements.

**Startup failure is a separate recovery case.** The [bundled receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1341-L1358)
exits with code 2 on a loader failure or 3 on a pipeline failure, before it can
request automatic display restoration. The [host](../orchestrator/n3_video0.py#L431-L456)
attempts restoration even if the receiver never listens. If the host link also
fails during startup, display recovery is unconfirmed. A successful reconnect test
after startup cannot settle this case. The [startup simulations](#display-recovery-during-startup)
also cover the built-in hardware check and a failed recovery helper.

### Display recovery during startup

The [0600 UI trace](../docs/research/n3/N3_UI_IPC.md#the-resolved-playback-chain)
links normal boot to the DJI display service. Five [archived file records](../docs/research/n3/n3-ui-ipc-evidence.json#L137-L203)
match the 0600 inventory by path, size and SHA-256. Comparing the
[0600 and 0900 inventories](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674)
shows identical hashes for `bin/product_config.sh` and `etc/init/dji_glasses.rc`.
The application `bin/dji_glasses` and libraries `lib64/libapp_util.so` and
`lib64/libew_gls.so` differ. Normal boot evidence cannot confirm a working
display after control passes back from the receiver.

The [PC test](../tests/test_linux_n3_video.py) runs the pinned C entry point
in separate processes with simulated hardware. It intercepts socket creation
and attempts to start the recovery helper. No Android shell runs.

| Simulated outcome | Receiver exit | Request to start recovery helper |
|---|---:|---|
| Each of 66 pipeline steps fails in turn | 3 | None. In 59 cases VIDEO0 was already enabled and its callback registered. |
| Hardware check completes and primes eight frames | 0 | None. The check exits before the session loop. |
| Socket creation fails, then helper creation fails | 0 | One attempt. No helper starts. |
| Socket creation fails with automatic recovery disabled | 0 | None, as expected for this control. |

**A successful exit cannot confirm restoration.** The [helper](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1227-L1242)
returns immediately in the parent even if `fork` fails. If the PC loses contact
after stopping the stock screen, the host's cleanup request may never reach
the goggles. Before a physical test, demonstrate a recovery path that covers
the interval from the first screen change through receiver startup, including
loss of the PC. The hardware check alone cannot provide that assurance.

### Independent display watchdog simulation

The [offline watchdog](../tests/n3_display_watchdog.py) runs in the Linux test
process, independently of the simulated PC sender and receiver. It owns the
simulated display before asking the stock service to stop. It requires an
initial `running` reply and a subsequent `stopped` reply before launch.
A private pipe carries host control for each session. A second pipe carries
simulated frame progress from the receiver. Only progress renews the timer.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py
```

The [tests](../tests/test_linux_n3_watchdog.py) use the pinned C entry point
with fake hardware for all 66 pipeline failures, a missing library, a successful
hardware check and a failed recovery helper. The watchdog requested and
confirmed a simulated restart in all 69 cases. Separate Linux child processes
exercise PC termination, link closure with the PC still alive, receiver death,
startup hangs, stalled progress and normal stop.

The watchdog waits for its own receiver to exit before requesting the display.
It checks the service after each request, retries up to three requests total
and reports unconfirmed recovery if it cannot verify `running`. A lock on the
simulated display excludes another session during recovery. The next session
must pass the initial status check again and cannot read old control messages.

### Watchdog with decoded H.264 on localhost

The [C loopback harness](../tests/n3_receiver_stream.h) can report each
decoded frame returned by the simulated display. It writes one byte after
`on_disp_pop` advances the receiver's counter. TCP traffic, decoder input,
queued pictures and buffers reclaimed without a display callback do not
renew the watchdog. This mode is confined to the PC tests.

Run the eight scenarios with x264, or repeat them using the Linux NVENC
encoder. They use generated 1080p pictures, FFmpeg software decoding, and
TCP sockets bound to localhost. No monitor sharing or goggles are needed.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'watchdog_h264 and x264'
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'watchdog_h264 and nvenc'
```

All eight cases passed with each encoder on Omarchy, including NVENC on
the RTX 3060. Every case checked that the receiver exited before the single
simulated display restart and that the listener closed.

| Scenario | Observed result |
|---|---|
| Delta frames before the first keyframe | The receiver requested a keyframe. Startup timed out without a display return. |
| Steady playback | Five returned frames kept the session alive beyond its initial idle deadline. |
| Partial next frame | The idle timer expired despite the open TCP connection. |
| Suspended receiver | The watchdog escalated to forced termination and waited for exit. |
| Host control pipe closed | The watchdog detected link loss while the video socket was still open. |
| Display held three buffers | The receiver decoded 10 pictures, submitted 9 for display and received 6 returns. The watchdog detected a stall. |
| Reconnect after 2.5 seconds | A rejected frame triggered a keyframe request. The next keyframe sequence restored display returns and the session stopped normally. |
| No reconnect | The same four-second idle deadline expired and recovery ran. |

The tests use a 1.5-second startup deadline and 0.8-second idle deadline
except for the two reconnect cases. These are test timings. This harness
uses two scripted connections through `serve_client`. The real receiver's
three-second reconnect timer is [tested separately](#receiver-deadlines-on-localhost).

**Limits.** The tests assume that simulated service calls and process creation
return promptly. The watchdog has no Android integration and cannot recover from its own death.
Before hardware use, verify an independent lifetime across USB loss, bounded
service calls, hardware display callbacks, and coordination with both existing
recovery paths. A service reply cannot establish that the display is visible
and responsive. Live video on 0600 remains blocked.

### Watchdog across a complete session

The [integrated test](README.md#test-the-watchdog-across-a-complete-session)
uses a generated PipeWire monitor, FFmpeg with NVENC, the C receiver with
software decoding and a simulated display. The sender and watchdog run in
the same Python process on separate threads. A private Unix socket carries
address checks and renewal requests to an isolated NetworkManager. Video
stays on localhost. Only frame returns advance the watchdog's idle deadline.

Both runs on Omarchy with an RTX 3060 and NetworkManager 1.58.1 included
pauses modeled on Liftoff resets, an encoder exit, a TCP disconnect and a
rejected frame. The watchdog allowed ten seconds for startup and four
seconds between returns.

| Run | Simulated display | NetworkManager checkpoint timeout readbacks |
|---|---|---|
| 105 seconds at 1080p60 | 6,294 of 6,300 frames returned. Three were in flight, two waited for a keyframe and one was rejected. | 120, 150 and 180 seconds |
| Receiver suspended after renewal | 1,860 frames returned. The idle deadline expired and the watchdog killed the suspended receiver and waited for exit. | 120 seconds |

In each run the simulated service restarted once after receiver exit.
The test verified capture had stopped while the temporary route was still
active. It then verified the original profiles, device state, addresses,
routes and absence of checkpoints. These runs cannot establish recovery
after the entire Python process dies or confirm a visible picture on the N3.

## Offline startup and recovery checks

On 64-bit Linux with a C compiler, run these checks from the checkout without connecting the N3.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k 'bundled_receiver_session or bundled_receiver_pipeline'
.venv/bin/python -m pytest -q tests/test_n3_video0.py tests/test_n3_adb.py tests/test_n3_screen_restore.py
```

The [host simulation](../tests/test_n3_video0.py) interrupts six steps from the first
display change through reading the receiver's failure log. Each interruption returns
failure and triggers a restore attempt. Only a service reply of `running` confirms
the service restarted. A lost restore command, empty status or lost status check
leaves recovery unconfirmed. Even a running service cannot prove a visible picture.

The launcher test also simulates early receiver exit with an empty, erroneous,
wrong-port or non-listening reply. It checks that streaming never starts and that
the launcher still attempts final cleanup if display restoration loses contact.
The tests use fake device replies and leave the 0600 firmware restriction in place.

The [session test](../tests/n3_receiver_session.c) compiles the bundled receiver source
with a simulated library loader, clock inputs and display callbacks. It checks that

- Missing either library or any one of the 14 required functions prevents initialization.
  Each missing detach function passes the initial check. A failed initialization stops startup.
- Running the receiver entry point with a missing HAL library or a failed first memory
  device open produces the expected exits 2 and 3. The test fails if either case
  tries to open a socket or start the display recovery helper.
- The receiver requests display restoration after 60 seconds without a first connection
  or three seconds after disconnect. Reconnecting resets the grace period for the next loss.
- With three frames in flight, the newest waiting frame replaces the older one. After a
  duplicate callback and a rejected display submission, all six test buffers reach the
  return queue exactly once.

The [decoder initialization test](../tests/n3_receiver_pipeline.c) checks the sizes
of all five structures and key field offsets on the 64-bit PC. Swapping two pointers
can preserve the structure size and fool a simulated library compiled from the same
declarations. In five temporary copies, each with a pair of fields swapped in a
different structure, the old assertions compiled and the new ones failed. This verifies the
layout expected by the receiver. The 0600 library layouts are still unknown.

The test runs `init_pipeline` with simulated display, memory and decoder functions. It checks the H.264
configuration, callbacks, NV12 layout and all eight initial output submissions. It writes
to all 35,160,064 bytes of host buffer memory, fills the input pool and checks that the
released slot becomes available again. The receiver's own worker returns an empty
output buffer to the simulated decoder.

The test then fails each of 66 startup operations individually and checks that startup
stops at that operation. These cover seven memory and display setup calls, 16 allocations,
16 mappings, 16 descriptor allocations, decoder open and start, worker creation and eight
output submissions. The test harness joins the worker and frees host memory after each
run. The bundled executable exits the process on startup failure.

Neither check loads DJI libraries. Actual device memory availability, hardware decoding,
display output and recovery on 0600 remain unverified.

The [PipeWire integration test](README.md#simulate-liftoff-resets-through-the-c-receiver)
also exercises the pinned C receiver with the Linux desktop sender and simulated
Liftoff resets. Its CPU decoder and display callbacks run on the PC. To undo this
test, revert its commit on a clean branch. The local branch
`rollback/n3-before-receiver-integration-fa9ae916` preserves the starting tree.

### Receiver deadlines on localhost

The [Linux tests](../tests/test_linux_n3_video.py) run the pinned receiver's
`serve_tcp` loop with its original clock and timeout values. The [PC test
program](../tests/n3_receiver_input.c) accepts only a socket that pytest has
already bound to `127.0.0.1`. It records the bytes submitted for decoding and
the receiver's decision about restoring the display. It never calls the
hardware initialization or display restoration routines.

Run all eight cases from the checkout on Linux with a C compiler. Allow
about two and a half minutes. The three interruption cases also run in the
default suite.

```bash
N3_TEST_DEADLINES=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k receiver_server
```

| Scenario | Omarchy observation |
|---|---|
| No first client | The receiver closed the listener and requested restoration after 60.001 s. |
| First connection after 58 s | The client received the greeting. It disconnected immediately. The receiver requested restoration at 61.003 s, after a fresh three-second wait. |
| Connected but silent client | The connection closed after 10.001 s. The receiver requested restoration after 13.003 s total. |
| Sender reconnect delayed 2.5 s | The sender was ready to send a fresh keyframe at 2.508 s. Both connections delivered the expected keyframe bytes. |
| Sender reconnect delayed 3.5 s | The sender stopped at its reconnect deadline and the simulated host reported failure. Only the first keyframe arrived. |
| Interrupted during startup, a partial frame or the reconnect wait | The receiver closed without requesting restoration. After startup cancellation, the simulated host attempted restoration and checked the service before network rollback. |

The reconnect cases use the Linux recovery sender with synthetic H.264 framing.
They interrupt the connection just before the second frame. Both outcomes
exercise the host's simulated restore, service check and network rollback.
The receiver's restore decision and host actions are observed separately.
These measurements exclude hardware decoding, physical USB loss detection and
the time for the DJI screen to return. They cannot establish how two real
restoration attempts would interact.

### Reconnection with decoder state preserved

The [receiver loop](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1118-L1190)
keeps a single decoder and timestamp origin while each client starts with
a new keyframe requirement. The earlier PC harness flushed the decoder and
reset the time origin between clients. The [revised harness](../tests/n3_receiver_stream.h)
keeps both and checks that submission timestamps never go backwards.

In the scripted reconnect, the simulated decoder refuses one reference frame.
The sender replays the original five pictures starting at a fresh keyframe.
All five decoded NV12 checksums matched their first-connection values with
x264, NVENC and private PipeWire input. The test checks pixels before display
queuing because the simulated busy display deliberately skips a picture.
In separate temporary builds, restarting the timestamp origin and changing one
decoded pixel each triggered the expected assertion.

The NVENC and private PipeWire tests each delivered 1,800 frames to the
simulated display before the scripted reconnect. In the separate automatic
NVENC recovery test, 3,598 of 3,600 frames reached the simulated display.
One was deliberately refused and one waited for a keyframe. The harness
waits for all output buffers to return between clients. It does not cover
late hardware callbacks across reconnects.

```bash
N3_TEST_NVENC=1 N3_TEST_PIPEWIRE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k 'automatic_recovery or n3_stream_loopback or bundled_receiver_input'
```

## Evidence from the earlier N3 branches

The [import manifest](../docs/research/n3/IMPORT_MANIFEST.json) points to
[`explore-goggles-n3-video-port` at `28df4753`](https://github.com/Zethrus/shramko-goggles-link/tree/28df4753e1e0a771385e2c4a7077c837ecce08ed).
All 40 source hashes matched that revision. All 40 published hashes matched
`docs/n3-knowledge-pack` at `d4288911`, an ancestor of the Linux branch. The current
research folder retains 35 byte-identical copies. The remaining five include two
reports and three JSON indexes. Changes to the indexes since publication concern
download locations only. Comparing the original and current reports found no omitted
decoder or display results.

Across the 19 commits unique to the exploration branch, the 129 changed file versions
include the same two library references and no matching function inventories or DJI
library files. The extra Python tools concern device identification and networking.
The branch supplies provenance for the current evidence, not an independent video test.

## Next decision

The [metadata request in issue 7](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7929644700)
still had no reply on 2026-12-22. The inventory above answers the checksum question.
The [function comparison](#function-comparison-for-0600-and-0900) found all 17
names. Next, inspect the [0600 update](#check-a-complete-update-without-installing-it)
or [individual libraries](#check-an-archived-dji-library-offline) and compare
the results with the 0900 HAL. Verify that the loader
can resolve all 17 names and compare the buffer and callback definitions.

Keep the firmware restriction until there is evidence for actual H.264 playback
and return of the normal DJI display after a clean stop, failed startup, USB
interruption and restart on 0600.

| Work | Rough estimate for one developer | Starting assumption |
|---|---|---|
| Compare the two releases' exports and linked dependencies | Half a day to one day | Versioned library files or complete export and dependency lists are available. |
| Connect the existing Linux capture, temporary addressing, session and stop logic | 3–5 days | A supported receiver and session interface already work on the target firmware. |
| Verify playback and recovery on the N3 with Liftoff and Uncrashed | 2–4 days | A working integration and safe recovery procedure are available. |

These are planning estimates. The time to obtain or adapt a compatible 0600 receiver
is still unknown. A new decoder or display implementation would require a fresh estimate.
