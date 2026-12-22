# Can the bundled N3 receiver run on firmware 01.00.0600?

**Keep the H.264 sender. Leave live video disabled on 0600.** The archived firmware
contains records for both DJI libraries the receiver loads. The records do not tell us
whether those libraries implement the functions, memory layouts and display behavior
the receiver expects. There is no confirmed incompatibility at that boundary either.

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
| Is the firmware ready? | The [firmware table](../orchestrator/n3_firmware.py) records an incomplete test. The [launcher test](../tests/test_n3_video0.py) checks three spellings of 0600 and refuses each before device access. | Retain the restriction. Seek the [missing library evidence](#next-decision) and independent playback and recovery results for this build. |
| Can cleanup be trusted on the headset? | Host rollback succeeded after DHCP retries. Tests simulate restoration of the DJI service. | Require separate confirmation of a visible, responsive DJI screen after stop, startup failure, interrupted USB and restart. A service status or restored network profile alone cannot confirm this. |

### Timing constraints for a future integration

The [screen picker](n3_linux.py) allows 65 seconds for the first frame.
The [receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c) waits
60 seconds for its first client once it starts listening. Starting the receiver
before monitor selection could exhaust that window. Confirm capture and the
first frame before any future display change. Cancellation should leave the
headset untouched.

The receiver allows three seconds for reconnection after it detects client
loss. The Linux sender's four attempts and two-second socket timeout can
outlast that window. The [deadline tests](#receiver-deadlines-on-localhost)
confirm that a late attempt can fail even with retries left. Once the receiver
exits, verify display restoration before considering another session.

## What can move from Windows to Linux

Both the [pinned OpenN3Display manifest](https://github.com/nitinbngowda/OpenN3Display/blob/38f6c0dcd09d975707f760bfec55e35827adbafa/device/compatibility.json)
and the [newer snapshot at 9d6d3bab](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/device/compatibility.json)
list only `01.00.0900`. The [0.5.0 results](https://github.com/nitinbngowda/OpenN3Display/blob/9d6d3bab559fba1118f607877ee56fcafb686256/CHANGELOG.md#L72-L85)
separate a live 0900 run from a Linux socket test using a decoder stub.
I found no OpenN3Display demonstration of PC video on 0600.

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
| Android runtime | AArch64 ELF, `/system/bin/linker64`, `libc.so` and `libdl.so`. The [0900 readiness report](../docs/research/n3/N3_0900_READINESS_REPORT.md) found the loader. | [64-bit player components](../docs/research/n3/n3-0600-decoding-player-evidence.json) reference both runtime libraries. | The loader can resolve the receiver's imports and load both DJI libraries. |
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

These comparisons concern programs that use the HAL. They leave the contents of
`libduml_hal.so` and `libduml_vcodec.so` on 0900 unresolved.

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
after startup cannot settle this case.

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
| Sender reconnect delayed 2.5 s | The sender was ready to send a fresh keyframe at 2.509 s. Both connections delivered the expected keyframe bytes. |
| Sender reconnect delayed 3.5 s | The listener had closed. The sender exhausted its retries and the simulated host reported failure. Only the first keyframe arrived. |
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
had no reply at the 2026-12-21 review. The next comparison needs **two existing
SHA-256 values from a documented 0900 build**. Compare them with the full 0600
values below. The original archive is unnecessary for this step.

| Library | Archived 0600 SHA-256 |
|---|---|
| `libduml_hal.so` | `0e3e489bbb69cc24662c6ff7b27914985b89f82672f4b093082ed74cfb02c9f4` |
| `libduml_vcodec.so` | `1ea128023f42ea8d738a6f19ff16b8a45f62258c22a236e68b9374be1c5a0cd6` |

A match for a file would give strong evidence of identical library contents across
the two recorded builds. A different hash would establish a file change, leaving
its effect on the interface open. For a changed file or an unavailable hash, compare
versioned export lists and structure definitions. Even two matches leave kernel drivers,
display ownership and recovery unverified. Keep the firmware restriction in place.

| Work | Rough estimate for one developer | Starting assumption |
|---|---|---|
| Compare the two releases' exports and linked dependencies | Half a day to one day | Versioned library files or complete export and dependency lists are available. |
| Connect the existing Linux capture, temporary addressing, session and stop logic | 3–5 days | A supported receiver and session interface already work on the target firmware. |
| Verify playback and recovery on the N3 with Liftoff and Uncrashed | 2–4 days | A working integration and safe recovery procedure are available. |

These are planning estimates. The time to obtain or adapt a compatible 0600 receiver
is still unknown. A new decoder or display implementation would require a fresh estimate.
