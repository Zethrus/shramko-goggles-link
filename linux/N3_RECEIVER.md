# Can the bundled N3 receiver run on firmware 01.00.0600?

**Keep the H.264 sender. Leave live video disabled on 0600.** The
[Assistant 2 cache](#verified-0600-assistant-cache) supplied the 0600 system
image. Its libraries export all 17 DJI functions requested by the receiver
and match all 56 versioned Android imports. The codec wrapper declares
`lib_vc_decoder.so` as a dependency. The [0600 decoder and display review](#0600-decoder-and-display-interfaces)
supports the current layout. A delayed display callback after buffer reuse
can release a newer picture in simulation. [Stock Album playback](#can-album-index-a-pc-generated-mp4)
worked for both the test pattern and a Liftoff recording on the owner's N3.
The [three-buffer PC test](#can-three-display-buffers-sustain-a-local-replay)
also passed. On 0600 the owner saw both pattern restarts in the
[reconnect clip](#replaying-a-recovered-h264-stream-in-album) and could
exit early and replay it in Album.
The [archived HTTP reader](#can-the-0600-library-decode-http-before-the-sender-finishes)
decoded the same Liftoff recording under emulation. No stock control for
opening a PC stream was found.
The bundled receiver's callback ordering, runtime
loading, live playback and display recovery remain unverified.

This offline review covers the [OpenN3Display v0.4.2 receiver](../goggles-mods/dist-n3-video0/README.md)
in Linux branch revision `ee9cc617` on 2026-12-21. The owner reported `01.00.0600`.
The [archive study](../docs/research/n3/N3_FIRMWARE_0600.md) describes a matching version
label. It did not authenticate the archive or compare its files with this headset.

## Omarchy integration decision after the Liftoff tests

**The PC can sustain the local flight test. Live streaming to the headset remains blocked.**
This follow-up covers the checkout at `9c5ad58f`. The pinned receiver sources and
Android binary are unchanged since the original review. The source and binary
checksums match the [build pins](../tests/test_n3_receiver_separation.py).
The PC tests compile the C source against host libraries. They do not run
the Android binary.

| Question | Evidence | Decision |
|---|---|---|
| Can Omarchy capture Liftoff while maintaining the N3 connection? | The [physical adapter retest](README.md#check-n3-connectivity-during-a-simulator-flight) decoded 18,000 1080p frames locally, received 12 of 12 ICMP replies and verified host network restoration. | Keep PipeWire, NVENC H.264 and temporary addressing. ICMP samples do not measure video throughput. |
| Did that flight exercise the goggles receiver? | [Flight mode](n3_network.py) uses the [Python localhost receiver](n3_linux.py) and FFprobe. A [separate Liftoff flight](README.md#check-immediate-h264-recovery-during-a-liftoff-flight) exercised the C receiver on the PC with simulated display callbacks. | No flight has joined Liftoff, the pinned receiver and the physical display on this firmware. |
| Is the firmware ready? | The [offline checks](#verified-0600-assistant-cache) found the required exports. The [launcher test](../tests/test_n3_video0.py) checks three spellings of 0600 and refuses each before device access. | Retain the restriction. Check the [HAL interface](#next-decision) and seek independent playback and recovery results for this build. |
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

[Sandor-dev's December 22 reply in issue 7](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7942085600)
reports playing a game over USB at 1080p60 with OpenN3Display on Windows and N3
firmware `01.00.0900`. The references to 0600 and v0.4.2 appear in the quoted
question. The reply gives no receiver revision, measured frame count, decoder
metadata or result for stock display recovery. The Windows USB troubleshooting
does not establish a need to change Linux networking or headset firmware.

| Dependency | Receiver targeting 0900 | Evidence for 0600 | What still needs verification |
|---|---|---|---|
| Android runtime | AArch64 ELF, `/system/bin/linker64`, `libc.so` and `libdl.so`. | [All 56 imports match](#android-loader-and-direct-dependencies) by name, type and version. | Runtime loading of the receiver and both DJI libraries. |
| DJI hardware abstraction library | `libduml_hal.so` provides initialization, memory allocation, mapping and display functions. | [All 14 HAL names are direct exports](#verified-0600-assistant-cache). | Argument layouts and callback behavior. |
| DJI decoder library | `libduml_vcodec.so` attaches the decoder and submits buffers. | [Library inventory](../docs/research/n3/n3-stage4-gate-evidence.json) records 302,080 bytes, SHA-256 prefix `1ea128023f42`. | Decoder initialization, H.264 output and buffer return. |
| Shared memory | The receiver opens `/dev/ion0` and maps stream and NV12 frame pools. | The [stock test and codec](#0600-decoder-and-display-interfaces) agree with the descriptor sizes, plane offsets and alignment request. | Available memory, internal allocations and minimum pool sizes under load. |
| Presentation | It requests VIDEO0 plane 4 on display controller 0 through `/dev/dji_display`, then registers a frame return callback. | The [player study](../docs/research/n3/N3_0600_DECODING_PLAYER.md) records a 1920×1080 LCD configuration. | Plane availability, blending, frame ownership and return timing. Resolution alone settles none of these. |
| H.264 decoding | The receiver opens `/dev/vdec0` with reordering disabled. | The player study records AVC and HEVC declarations. The separate [0600 community report](README.md#how-to-interpret-the-community-reports) describes a different player. | A moving picture through this specific H.264 receiver. |
| Stop and recovery | The [host controller](../orchestrator/n3_video0.py) coordinates the stock display and receiver. The receiver also handles loss of its client. | The archived stock player may share a backend with the DJI interface. No end-to-end recovery result exists here. | Return to the normal DJI display after stop, USB loss and restart. |

The [stock comparison](../docs/research/n3/N3_STOCK_FOLLOWUP.md) found simulator mode
disabled on both releases. Remote playback was enabled on 0900 only. Neither finding
establishes a stock USB input for a live PC simulator. A [community comparison](https://github.com/AndriiShramko/shramko-goggles-link/pull/70#issuecomment-7371273186)
reported different hashes for the UI and two other decoder components. It did not compare
the two DJI libraries above, so those differences cannot establish a change in their interfaces.

### Which stock media configurations did we check?

The [offline archive test](#verified-0600-assistant-cache) walks the system
and vendor filesystems by inode without mounting either image or following
symlinks. It parsed 339 regular JSON files on system and found none on vendor.
Ten files use the top-level media definitions below. The test checks that
the stock player tests read every file discovered this way.

| JSON keys | Files | What we checked |
|---|---:|---|
| `modes`, `component` | 2 | The enabled media modes and registered component list |
| `MediaPipes` | 2 | The file player and recorder |
| Both `Nodes` and `Edges` | 6 | Live view, LCD writeback, app sharing, Wi-Fi sharing, the camera preview and the [RTP player](#can-an-enabled-0600-mode-start-the-rtp-pipeline) |

Only live view and local playback are enabled in the archived mode list.
The [live-view source](#can-stock-live-view-receive-video-from-the-pc-without-album)
expects a different USB role from the one observed on the PC. A graph in
the archive alone does not establish a selectable input. This check cannot
see graphs assembled at runtime or configurations stored outside these images.

### Can DJI's stock 0600 player take the simulator stream?

**The 0600 FFmpeg library can decode a stream. How to select it from the
goggles remains unresolved.** The [stock UI study](../docs/research/n3/N3_STOCK_FOLLOWUP.md)
traces an SD-card selection to the player. The 0600 archive has local
playback enabled and remote playback, simulator and DLNA (`dmp`) disabled.
The [player ownership study](../docs/research/n3/N3_0600_DECODING_PLAYER.md)
also found that a second client can share the UI's backend. With an existing
player, `PlayerManager::doSetSource` can reset it before the new source
is accepted. Trying a URL through a second client could disrupt the UI
even if the stream never opens.

The [archive checks](../tests/test_linux_n3_hal.py) cover the configuration,
library dependencies and selected symbols. Static inspection of the pinned
libraries gives the following additional evidence. Addresses are ELF-relative.

| Component | Evidence on 0600 |
|---|---|
| `libOmxPlayer.so` | `isNetSrc` at `0x4b710` recognizes HTTP, RTSP, RTMP, UDP and TCP strings. At `0x4c91c` the source selection code uses this check to choose `OMX.dji.net_demuxer.http`. |
| `libffmpeg4.so` | `avio_enum_protocols` at `0x91b70` uses the table at `0x1b12b0`. Its four entries have read callbacks for HTTP, RTP, TCP and UDP. RTMP is absent. |
| `libffmpeg4.so` | `av_demuxer_iterate` at `0x66c68` starts with seven entries at `0x1ad4a8`. The relocations identify AAC, FLV, H.264, HEVC, HLS, MOV and MPEG-TS. RTSP is absent from this list. |
| `libOmxFFNetDemuxer.so` | `openStream` at `0xc640` allows format detection, looks for video and audio, reports missing audio and selects an Annex B filter for AVC. `readPacket` at `0xe530` reads and filters packets. |

The [separate RTP pipeline](#can-an-enabled-0600-mode-start-the-rtp-pipeline)
uses a different source component. The FFmpeg protocol table says nothing
about whether the stock interface can select that pipeline.

The [localhost test](../tests/test_linux_n3_video.py) sends 24 generated
1080p60 pictures as H.264 or H.265 in MPEG-TS over chunked HTTP. It copies the
encoded video and adds a timed silent AAC track. In the first trial
`-shortest` advertised AAC but emitted zero audio packets. The test now
sets the silence duration explicitly and requires audio decoding.

With x264 and RTX 3060 NVENC, host FFmpeg decoded a picture before the
last transport packet was sent. All 24 NV12 hashes matched the direct
decode in each of three runs per encoder. This finite, pre-encoded sample
uses host probe settings. It measures neither live latency nor recovery.
This host-only test runs no DJI code and never contacts the headset.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_video.py::test_stock_player_http_candidate
```

REA records for source recognition, selection, FFmpeg and network demuxing
are `ev_6df7a0134a413da73e9c34b06f13fc3dc3cfddbdf2e16839da234d5cacbff5b0`,
`ev_9700874cb07a1e9ee4c43c1566906d9dc5f7c20e796635ecd8751c3c12abd450`,
`ev_88f4c81f11c52fa0d7383f955278e3021125af69fec9620cd67f0fe4ca93b90a`
and `ev_e27768c99ddbeb828dc3b9d9ac3f8c63237c5bd048fa09f8b983e267f06b8c65`.

### Can the 0600 library decode HTTP before the sender finishes?

**Yes, in isolation on the PC.** On 2026-12-23 an [ARM64 test client](../tests/n3_stock_http.c)
ran under QEMU with the original loader and `libffmpeg4.so` from the
[0600 cache](#verified-0600-assistant-cache). It uses the public FFmpeg 4.2.2
[packet](https://github.com/FFmpeg/FFmpeg/blob/n4.2.2/libavcodec/avcodec.h) and
[frame](https://github.com/FFmpeg/FFmpeg/blob/n4.2.2/libavutil/frame.h) fields.
The client opened a chunked HTTP response over private loopback with
default probing. The sender copied
1080p60 H.264 into MPEG-TS and added silent stereo AAC. We compared SHA-256
over the active YUV420P pixels of each picture with an independent PC decode.

| Input | Result |
|---|---|
| Generated video with x264 and RTX 3060 NVENC | 60/60 pictures matched per encoder. The sender withheld half the stream until the first picture matched. |
| Saved Liftoff flight | The first picture matched while FFmpeg was still sending. All 360 pictures matched the original MP4. Decoding and hashing six seconds took about 30 seconds in emulation. |
| Connection cut halfway through the x264 sample | The library returned ordinary end of stream after 31 pictures and concealed errors in a damaged frame. A fresh process matched all 60. A successful exit alone cannot verify delivery. |
| Video without audio | The test client rejected the missing track. This is a test requirement. The stock player's response remains unknown. |

The library found H.264 and AAC decoders. Its software registry returned no
HEVC decoder by name or ID. The [hardware decoder](#what-can-0600-decode-and-display-with-hevc)
is separate. We did not run the DJI player, OMX network component, display
or bundled receiver. These results establish neither real-time performance
nor a way for the [stock UI](#which-stock-clients-can-select-a-player-source)
to open a URL and restore the display after a disconnect.

The [opt-in test](../tests/test_linux_n3_android.py) checks the archive,
images and eight runtime files before building the client. It uses a
temporary read-only guest root and private loopback with no USB access.
Run as an unprivileged user on x86-64 Linux with user namespaces, Bubblewrap,
`qemu-aarch64-static`, Android NDK r26b, `debugfs`, Brotli, GNU `timeout`
and FFmpeg with libx264 and AAC. Set `ANDROID_NDK_HOME` if the NDK lives
outside `~/Android/Sdk/ndk/26.1.10909125`.

```bash
N3_FIRMWARE_ARCHIVE="$HOME/Downloads/N3-0600.cache" N3_TEST_ANDROID_0600=1 \
  .venv/bin/python -m pytest -q -s tests/test_linux_n3_android.py
```

Add `N3_TEST_NVENC=1` for NVIDIA and `N3_TEST_LIFTOFF=1` for the existing
`work/n3-desktop-clip/DCIM/100MEDIA/DJI_0002.MP4` and FFprobe.
The test never starts screen sharing. The normal archive tests and Linux
launcher do not run this client. Keep the cache and recording outside Git.

### What recovers after a broken HTTP connection?

On 2026-12-23 the [offline client](../tests/n3_stock_http.c) recovered
in the same process by opening a new H.264 decoder on each connection.
The [test](../tests/test_linux_n3_android.py) drops the first connection
after one payload byte and checks that startup fails without a picture.
The next two connections close after half the MPEG-TS packets in each
group. The client reopens the same loopback URL each time. The test resumes
at the next independent keyframe, skipping unsent video. The counts below
exclude damaged pictures and can vary with the encoder.

| Source | Start frames (zero-based) | Matching pictures before each cut | Matching final pictures |
|---|---|---|---|
| Generated x264 | 0, 60, 120 | 30, 30 | 60/60 |
| Generated NVENC | 0, 120, 240 | 57, 59 | 120/120 |
| Saved Liftoff recording | 0, 120, 240 | 58, 60 | 120/120 |

Each cut during playback left a damaged picture. The client reports and
discards pictures with [FFmpeg decode error flags](https://ffmpeg.org/doxygen/4.2/structAVFrame.html).
The test allows that marker only at the end of an interrupted response.
It checks the pixels of every accepted picture, including the first one
after each restart, against an uninterrupted decode.

**A decoder flush alone failed for x264.** After the first mid-picture cut,
all 30 unflagged pictures in the next partial response and all 60 in the
final response differed from the reference. Omitting the drain before
flushing gave the same mismatches. With whole picture groups, the same
decoder matched all 180. Recreating the decoder restored correct pixels
after both interruptions. This observation applies to the archived software
codec. The test controls the cuts and retries and does not measure automatic
fault detection or recovery time on the goggles.

**Physical display recovery remains open.** On the owner's N3, [unplugging USB
restored Album playback](#stock-playback-on-the-owners-n3) after an ordinary
storage connection. The [community 0600 report](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412006100)
used a custom receiver and described a reboot. Neither case shows the
stock display returning after loss of a live PC source. The [PC watchdog](#recovery-after-supervisor-death)
checks a simulated display. A [Gallery acknowledgement](#does-leaving-gallery-confirm-that-live-view-recovered)
can occur without a new picture.

Before a live trial, identify a supported [stock PC input](README.md#which-receiver-would-be-needed)
and its documented stop behavior. A physical recovery result needs a
normal DJI screen, responsive controls and fresh moving imagery after
disconnection while the N3 stays powered. Record reboot recovery separately.

### Can the stock file readers open a live USB or network stream?

The 0600 launcher contains names for USB, UVC and UDP readers. In the
verified system and vendor images, the only other exact match for any of
those three names is the USB reader in `omx_srctest`. The USB socket
renderer name also appears only in the launcher. These examples give us
no registered input or user control for live video.

The registered default container reader, multi-file reader and binary
reader all link to `libavformat.so`. HTTP belongs to the separate
[network player](#can-djis-stock-0600-player-take-the-simulator-stream).
In `libOmxFFDemuxer.so` and `libOmxFileSource.so`, the URI copied at
`0xbd84` and `0x74ac` reaches `avformat_open_input` at `0xdca8` and
`0x7c1c` respectively. The binary reader can also call `fopen` at `0x7aec`.

The [archive test](../tests/test_linux_n3_archive.py) checks five
protocol registrations from `0x24154` through `0x24184` in this build of
`libavformat.so`. The `file`, `djiin2` and `djidio` paths open files and
read file descriptors. The read callbacks for `muxbuffer` and `shineIO`
return −22 even though both have entries in the table.
`avformat_network_init` at `0x7d710` immediately returns zero.
Recognizing MPEG-TS as a container does not provide a network transport.
This review covers the built-in registrations and direct names only.

The [eight system inventories](../tests/test_linux_n3_hal.py) agree on the
file library digest. The 0600 and 0900 indexes agree on all 1,174 normalized
function records for it and all 313, 251 and 251 for the three readers.
REA records for the default reader, registration and two unsupported reads
are `ev_00a3b4fc15dfcf9c2d3e4b0231b0fa308ff4f7d8fd5c91ecdd41efc134eba7aa`,
`ev_b923adb9e1d78805c0b1099a614f1fcd07b1a7316affe12165fa7e2308c18800`,
`ev_f73d19ea8ec803798bcfef1343dbd9fbc747e8704b42d58e80f106a6fd7b6ac7`
and `ev_80073bc7d15574fae903f609503460e0ec20f905901471abc5e74f1b1275950c`.

### What can 0600 decode and display with HEVC?

**The firmware contains an HEVC decoder path. The codec that produced
the [community picture](README.md#how-to-interpret-the-community-reports)
is still unknown.** The report lists two sender codecs and names the AVC
decoder. Even a confirmed H.265 sender setting would leave the actual
decoder and display output unverified.

| Stage in the 0600 libraries | Static evidence, with ELF-relative addresses |
|---|---|
| Player | In `libOmxPlayer.so`, `initVideoDecoderAndSplitter` at `0x5f1e0` selects separate AVC and HEVC roles. The VC8000D branch appends `vc8000d` to the component name. |
| Decoder component | `libOmxVC8000DCodec.so` registers `OMX.dji.video_decoder.avc.vc8000d` and `OMX.dji.video_decoder.hevc.vc8000d` in its factory table. Its `init` at `0x10b00` checks the input format and can fall back to the role name. It selects 0 for AVC and 1 for HEVC. |
| Decoder implementation | In `libduml_vcodec.so`, `vsi_dec_init` at `0x41a50` maps those values to 2 and 1 respectively. In `lib_vc_decoder.so`, `DecInit` at `0x2c730` selects the H.264 or HEVC function table. The HEVC initialization path calls `HevcDecInit` at the call site `0x2e04c`. |
| Display | The default `lcdc0_dsi` channel in `player_cfg.json` specifies 1920×1080. `initVideoOutChannels` at `0x73350` has branches that append `.overlay`. The installed YUV components include `.overlay`, `.liveview` and [`.panoramic`](#do-other-stock-display-clients-confirm-release). Neither reconstructed image contains the literal `extra_blending`. There is no evidence that this label in the report refers to the stock overlay. |

All three sinks import display submission, frame callbacks and plane release.
Changing the codec leaves [buffer lifetime](#descriptor-identity-through-the-0600-display-library)
and recovery unresolved. Across the eight inventories the player configuration
is identical, but only 194 of 495 indexed VC8000D component rows match
between 0600 and 0900. The [decoder comparison](#initialization-and-memory-allocation-on-0600)
also finds changes inside the HEVC implementation.

The PC test above passed with libx265 and RTX 3060 HEVC NVENC at a
12 Mbit/s target. FFprobe confirmed 24 HEVC pictures at 1920×1080 with
no B-frames. Each decoded frame hash matched its own encoder's direct
decode, including the first picture before the HTTP response finished.
The [separate receiver test](README.md#test-the-bundled-receivers-frame-reader)
withheld all 360 HEVC pictures. The bundled receiver still selects AVC.
No headset playback, live source selection or display restoration was tested.

REA records for the player, component, wrapper and decoder are
`ev_0723d11cb1dd195ec0b7dde30361969bd1a1285b8659b895ea81d02d8dba1f06`,
`ev_28383ac663fe8aece164b8ad39053fb975bcc126cb022fb9a4c6b3732a6217fe`,
`ev_760af2fa5407054b522f61efdb8967a1ee12fc489bcb5fe85a17ec38f7f818cf`
and `ev_5de95f62f84b3444f3d3936ef2f568fa67cac7eba98ce4b2e845be222b769817`.

### Can OpenDJI's PC display fallback use the 0600 renderer?

**The reviewed client requires two renderer inputs. The 0600 live-view
renderer reports one.** OpenDJI [tries liveview](https://github.com/LAP87/OpenDJI/blob/6e478bba895f58742d75649fe4bc1340d71eab39/mods/mods/pc-display/pc_omx.c#L341-L365)
if it cannot obtain its preferred renderer. Its [port discovery](https://github.com/LAP87/OpenDJI/blob/6e478bba895f58742d75649fe4bc1340d71eab39/mods/mods/pc-display/pc_omx.c#L176-L188)
rejects fewer than two inputs before it connects the decoder. Disabling the
secondary picture in the metadata leaves that requirement in place.

The [0600 archive check](#verified-0600-assistant-cache) reads three independent
pieces of evidence without loading the libraries.

| Source | What the archived code or configuration shows |
|---|---|
| `libOmxLiveDispSink.so` | The constructor creates input 0 at `0x10b40`. The video port query returns count 1 and first index 0 from `0x89d8` at `0x11c48`. The core looks up each port by index and rejects missing entries. |
| `latency_first_lvpipe.json` | The YUV splitter feeds input 0 at 1920×1080 YUV420SP. It supplies the only edge into the live-view renderer. |
| `libOmxVC8000DCodec.so` | The decoder constructs output 1 at `0xe41c`. Its initial buffer count is four and the renderer's is three. Both minima are three. The negotiated count, stride and frame metadata for a direct connection remain unknown. |

The [0600 and 0900 function indexes](../tests/test_linux_n3_hal.py) agree
on the core tunnel compatibility check, port flush and transition checks for
Idle and Loaded. The live renderer constructor, parameter queries, command
handler and last-frame handling differ. These signatures cannot tell us the
0900 port count or which renderer produced a reported picture.

**A failed probe can still start the display.** OpenDJI's [failure path](https://github.com/LAP87/OpenDJI/blob/6e478bba895f58742d75649fe4bc1340d71eab39/mods/mods/pc-display/pc_omx.c#L424-L437)
calls [close](https://github.com/LAP87/OpenDJI/blob/6e478bba895f58742d75649fe4bc1340d71eab39/mods/mods/pc-display/pc_omx.c#L494-L511),
which requests Idle on both handles. On 0600 the transition from Loaded to
Idle calls decoder initialization at `0x16a80` and renderer initialization at
`0x176c0` before the base handler checks buffer population. The latter can
open the display and request a plane. Do not use this as a hardware probe.

**A completed Idle transition cannot confirm release.** From Executing or
Pause the renderer tries to [return its last picture](#what-happens-to-the-last-frame-in-djis-0600-software).
Ten failed attempts sleep 100 ms each, consuming the entire one-second
renderer wait in the reviewed client before processing overhead. The handler
discards the result at `0x177b4`. Returning from Idle to Loaded and destroying
the renderer both call `deinit`. Neither proves the stock picture came back.

The [frame comparison](#can-the-0600-decoder-feed-live-view-directly)
below examines the single input. The launcher continues to refuse 0600.

REA records for the renderer constructor, command handler, destructor,
decoder, core state transitions and port lookup are
`ev_77cf438c1f7a9566ed12cd4a3582f559c27c4b0f7ec5ecd7ededc5071c98f624`,
`ev_75a870c6e9059d8aa690a75d44cdceb4573bfeb39b1a074a29bfd2a1c07a8b30`,
`ev_f8665442aaad2688ac64923835b0065b3489c4b85f30e6b417387c7472d60a86`,
`ev_911638a58b7c25b34e5b1d1ecb5df54e81c6897fd3bedffac6bb82be2512488e`,
`ev_5027cb800f504f02ce8fbd7bce915060f0528605bd8f6b4821c9d39c4fe055f4`
and `ev_5a41500a580bb0aae83e115baee795bf12dd15cc99511ae15a05ae4bbb0701ba`.

### Can the 0600 decoder feed live view directly?

**The plain frame layout is consistent with a direct connection. Safe reuse
after a failed return remains unresolved.** These are static observations
from the [verified cache](#verified-0600-assistant-cache). The PC replay
below checks pixel layout only. No DJI component ran on the PC or headset.

**Picture layout.** For OpenMAX format 21 and 1920×1080, the decoder's
output change handler calls `getStride` with alignment 256 at `0x12530`.
The live renderer rounds the incoming stride up to the same boundary at
`0x11dcc`. With 1080 storage rows, the resulting NV12 picture occupies
2,048 × (1,080 + 540) = 3,317,760 bytes. This excludes any extra allocation
for metadata or alignment. The actual storage height needs readback.

| 0600 component | What crosses the connection |
|---|---|
| `libOmxDuss.so` | `FrameAllocator::initFrameBuffer` at `0x11220` sets up a two-plane descriptor. Format 21 selects DJI format 2 and half-height chroma. |
| `libOmxWlVdecSource.so` | The stock wireless producer looks up a header by descriptor, clears the timestamp and, when available, attaches aircraft metadata. |
| `libOmxSplitter.so` | At `0x5934–0x596c` the splitter copies flags, filled length, offset, timestamp, descriptor pointer and data pointer to another header. Both branches can share the same pixels. |
| `libOmxVC8000DCodec.so` | The plain output path looks up a header by descriptor at `0xf634`, takes its timestamp from the frame and accumulates the plane sizes. Optional metadata modes introduce another pointer lookup. |
| `libOmxLiveDispSink.so` | The plain path reads the descriptor from header offset `0x28`. Container mode dereferences it once more. The two ends must agree on the representation. |

**Aircraft metadata.** The wireless producer calls `fillWlMetaData` at
`0xe284`. The helper marks extra data with flag `0x40`. With that bit clear
and container mode off, the renderer can skip the aircraft frame ID update
and proceed to the display push at `0x1a248`. A separate vsync callback
handles an empty metadata queue. This leaves actual timing, visible output
and the selected operating mode unverified.

**A return can fail after the display callback.** The stock splitter sets a
bit for each successful delivery and waits for those bits to clear before
returning the input. A direct connection would omit that tracking. On the
ordinary frame callback the renderer calls `returnBuffer` with zero retries
at `0x198ac`, increments its count and returns success without checking the
peer's result. The core can attempt to requeue the header locally at
`0x2df00` when the peer refuses it. That attempt can also fail. The count
alone cannot establish that the decoder owns the picture again. Keep this
separate from [display plane release](#what-happens-to-the-last-frame-in-djis-0600-software).

**PC replay.** FFmpeg decoded the saved six-second Liftoff clip twice,
once to packed NV12 and once with right padding to 2,048 pixels. Removing
128 padding bytes from each luma and chroma row reproduced all 360 distinct
pictures byte for byte. Treating the padded data as packed failed on all
360. The [archive checks](../tests/test_linux_n3_archive.py) cover header
copies, alignment, metadata and failed returns without requiring the clip.
The [function indexes](../tests/test_linux_n3_hal.py) match the splitter
and core return method across 0600 and 0900. They differ for the allocator,
both frame producers and the renderer.

REA records for splitter, wireless source, decoder, allocator, core return
and stride are
`ev_8e6847eafc7ebbad53a3397addad748f1042ecb4114611eb281ef8a8705f1349`,
`ev_fa0f32dd77e857ee290641c326e37d21423252ab94fdc3c4644ed049eb2e206b`,
`ev_1ba42865f684b8dea0d15f1f5ad5d856a6f99296cd795369786e6eb65dad1ea3`,
`ev_927e63eb8996342ab1ccd92775faa9fe3fb2ca8fd7dafcba939a131a13da7415`,
`ev_ecef60a63f73554ed380db750b8ae599623e6c430abed3ad0eb460e8c73b46bb`
and `ev_df59ff92218156b13dd6618d39500ea1fb05d2acdf07910ab15e96dcbeb5f404`.
The sink records are
`ev_d23e23e8dfa4422337dd4d0b45e5649ad0c784f573d5c658a886e2a95ed8de3e`
and `ev_77cf438c1f7a9566ed12cd4a3582f559c27c4b0f7ec5ecd7ededc5071c98f624`.

### Can the 0600 decoder confirm a returned frame is safe to reuse?

**No reliable per-use confirmation was found on the direct OpenMAX tunnel.**
The closest evidence is an optional decoder log that identifies the buffer
header after a successful submission. Headers are reused. The log cannot
distinguish successive uses of the same header or establish when the
display has finished reading its pixels.

| Observation in the 0600 archive | What it establishes |
|---|---|
| `libOmxCore.so` returns success from `FillThisBuffer` | It queued a message at `0x28af0`. The worker discards the handler result at `0x28e50`. The tunnel branch at `0x2dd68` bypasses the client's buffer-done callbacks. |
| `dumpPortInfo` reports the port owns a header | `pushBuffer` sets the owner byte at `0x30080` before the capacity check at `0x300e4`. Even the full-queue error path calls the diagnostic. It reads ownership and queue depth separately. |
| `libOmxVC8000DCodec.so` logs a frame submission at `0x18354` | The output call to `duss_hal_vdec_decstrm` at `0x18270` returned zero. The decoder increments its held and submitted counts, logs the header only at log levels below 2, then removes the queue head. |

On a nonzero result the decoder increments a shared error counter. If its
previous value was at most 10, the branch at `0x182c8` leaves the header
queued without an immediate event. Above 10 it calls `popAndReturnBuffer`
and reports an error for port 1 with a null event pointer at `0x188bc`.
Frame completion also updates the counter. Silence gives neither a reliable
retry deadline nor permission to reuse a frame. These are static branches.
Their frequency and the availability of the log on a running N3 are unknown.

The [archive checks](../tests/test_linux_n3_archive.py) pin these decisions.
The [0600 and 0900 indexes](../tests/test_linux_n3_hal.py) match for the
reviewed core queue and callback methods. The decoder's `processBuffer`
and `getConfig` signatures differ. Keep reuse blocked on missing confirmation.
The [client callback review](#what-can-a-non-tunneled-0600-client-track)
below covers the alternative to a tunnel.

REA records for core dispatch, queue, port diagnostics and decoder are
`ev_bbc8e666602d726c9434b46d590ea74162b0c82cbd8fe03073d0bc61377d06ac`,
`ev_329072ec509b1362bb6ca4110d27f5af35106cf12e5ea51a80d0c62fb7ee8c2c`,
`ev_55eb511405a02992d55b2eb1960eff6cf9334a5821eb08502ff84fd2204bcbc6`
and `ev_964121cc6e2356162024c440c3134e7d4fba35b787e5fc682bbb1105e7d36989`.

### What can a non-tunneled 0600 client track?

**A client can identify the returned header. It cannot infer that a picture
was shown or that the display plane was released.** The following paths
were checked statically in the 0600 cache. No component was started.

| Path | What the client can observe |
|---|---|
| Decoder output | `frameBufferFullProcess` calls `returnBuffer` at `0xfb28`. The core passes the original header to `FillBufferDone` at `0x2b1f0`. A diagnostic can still read its timestamp at `0xfb58` after the callback returns. Defer freeing headers until the component has stopped using them. |
| Renderer input | Normal display return, empty input and failed display push all call `returnBuffer` at `0x198ac`, `0x1a164` and `0x1a388` respectively. The core clears filled length and flags at `0x2de64–0x2de6c` before passing the header to `EmptyBufferDone` at `0x2b180`. |
| Single-port flush | The non-supplier path clears queued headers and returns them at `0x2d6e8`. It checks ownership again at `0x2da00`. An outstanding owner sets the delay flag and yields `0x80001010`. The command-complete event at `0x2b14c` requires a successful, undelayed flush with notification requested. |

Track each component and header separately, with one outstanding use per
header. A flush can produce an empty decoder return. Stop forwarding pictures
before draining, keep missing returns outstanding and check [display release](#what-happens-to-the-last-frame-in-djis-0600-software)
independently. The callbacks carry no separate submission number.

**Two ports need separate allocations for the proposed copy test.** In
`libOmxCore.so`, public `OMXUseBuffer` passes zero at `0x25508` for the private
descriptor stored at header offset 40. Supplying a data pointer or client
context fills offsets 8 or 32. The live renderer reads the descriptor at
offset 40 for nonempty plain input and immediately reads its first plane
size at `0x1a054`. A data pointer alone is insufficient. Copying the decoder's
descriptor into a second header would also risk two releases. On a
non-tunneled port, `freeBuffer` can unmap and release that descriptor at
`0x2e3b4` and `0x2e3c8`.

The renderer installs a frame allocator at `0x10b68`. The core's
`allocateBuffer` passes the allocation separately from the mapped pointer.
In `libOmxDuss.so`, `FrameAllocator::map` mode 0 maps memory, while mode 1
returns the descriptor itself. The [mapping review](#can-the-0600-client-copy-pixels-between-ports)
follows the plain allocation path.

The [archive checks](../tests/test_linux_n3_archive.py) cover the paths
above. The [function indexes](../tests/test_linux_n3_hal.py) match for
the reviewed core registration and flush entry points across 0600 and
0900. The decoder's own flush differs.

REA records for the core, registration, decoder, renderer and frame allocator are
`ev_15381a80515839174304a1eef521d473e91a1a772a5ccc81884dc3c8e839b909`,
`ev_2a30cc826eef231fb2c7a8143f9b32ffd08190e53bda53195ac12d94a30e1106`,
`ev_c226b35dcf2338eae516c296dcdd6d93af316b9b39d9305cd0605af2221d2acc`,
`ev_1251b406ba577254ada90275bfddf57009ce8215ab47dca020c5d43b9913606e`
and `ev_afc087e5884f2e9e79bba9c727e1319b1711045b7544d66e01a218477ee466d9`.

### Can the 0600 client copy pixels between ports?

**The plain defaults support a CPU copy in principle.** Both constructors
install a `FrameAllocator` (decoder output at `0xe5d4`, renderer input at
`0x10b68`). Its base initializes map type 0 at `0x2becc` and the ordinary
constructor clears allocation flags at `0x110fc`. Reconfiguration can replace
the allocator. A descriptor, imported allocation or container cannot be
assumed to follow this path.

| Stage | Evidence from the archived 0600 libraries |
|---|---|
| Map | The resource provider requests `/dev/rm_ion`. The ION backend requests read/write access at `0x77afc` and shared mapping at `0x77c30`. The ordinary `libion.so` path passes both to `mmap` at `0x2034`. |
| Initial fill | The video format 21 branch in `libOmxDuss.so` initializes Y to 0 and UV to 128, then requests sync with `0x16` at `0x11980`. This happens during mapping. It provides no confirmation for later pictures. |
| Cache handling | The flags in register w5 reach handle offset 28 at `0x7727c`. With bit 4 clear, the ordinary ION range sync reports success at `0x786c8` without a cache operation. The cached path can call `ion_custom_sync` at `0x7870c`. Neither confirms that the display finished reading. |
| Failed map | The allocator logs the map result and can enter the initial fill without checking the returned pointer first. The ION sync path checks for an absent mapping at `0x785d4` and can exit the process at `0x78804`, even with caching off. A client check after allocation cannot cover this whole interval. |

The [PC copy](../tests/n3_omx_copy.h) accepts the fixed 2,048-byte stride
and 1,620 rows only. It copies 1,920 visible bytes per row and fills the
remaining 128 bytes locally. The caller must establish distinct backing
allocations. Checking virtual address overlap alone cannot detect two
mappings of the same allocation.

The [copy test](../tests/n3_omx_copy.c) verified the saved six-second
Liftoff clip with address and undefined-behavior sanitizers. All 360
frames matched after overwriting the source before reading the copy.
It also rejects missing, overlapping, incomplete and oversized inputs.
The [burst tests](../tests/n3_receiver_stream.h) exercise the same copy
with delayed reads and simulated callbacks. No DJI code ran. Actual
cache visibility, negotiated layout and final display release remain open.

The [function indexes](../tests/test_linux_n3_hal.py) match for the
reviewed 0600 and 0900 ION entry points. They differ for the resource
lookup and frame initialization. REA records for core, allocator,
resource provider, ION backend and mapping are
`ev_5985803090d39af0b000db149819d09c2767a8ff55cd67a302de2f89cff1f185`,
`ev_c37fbdcb2534e736cf7d1fa274d079c8aed67510fbb5db82e1ebf640688f4633`,
`ev_081d2514f7b7ec442328356c4f16e4e35ba48134d6158817b0ba72ffcca79c2b`,
`ev_020a531fbc4fa4ec135cc9e66cb9cd41747ff9e542d821d3c00fc9637bb3c08c`
and `ev_267d9026f8862f9e7dcb38dbcaa00ae6ffcfee6352bf0d559566864aa96ea5d3`.

### Can three display buffers sustain a local replay?

The [PC model](../tests/n3_omx_copy.c) holds picture one until the final
drain and alternates the other two buffers. Each slot needs both a simulated
header return and a completed pixel comparison before reuse. The comparison
is possible because the PC test owns the reader. **No equivalent final-read
signal has been verified on the N3.**

The [stream test](../tests/test_linux_n3_video.py) sent the six-second
Liftoff recording through the Linux H.264 sender at source rate over localhost.
FFmpeg decoded all 360 pictures into the model. An additional unpaced
FFmpeg-to-model replay of 50 repetitions checked all 18,000 pictures without
TCP. The three display slots used 9,953,280 bytes of pixel storage, excluding
the reference images and decoder buffers.

Withholding either signal blocked submission four. Ending after three
submissions with either signal missing failed the drain. An incomplete
picture also failed. These runs verify the PC's stop rule only. A stale
callback carrying the same reused header remains indistinguishable on 0600.

Run the synthetic check first. The second command reads the existing
local `DJI_0002.MP4` and sends video only to the PC's loopback address.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k omx_copy
N3_TEST_LIFTOFF=1 .venv/bin/python -m pytest -q tests/test_linux_n3_video.py::test_omx_copy_stream
```

### Replaying a recovered H.264 stream in Album

The [local reconnect command](README.md#prepare-an-album-clip-from-a-local-reconnect)
exercises the Linux recovery sender with generated video. The archived
test run received two 180-picture sessions. The requested IDR arrived
341 ms after the request and the first IDR on the second connection
arrived 395 ms after disconnection. These times are PC measurements.

The resulting `DJI_0003.MP4` contains 360 pictures at 1920×1080, 60 fps,
with no B-frames. All decoded NV12 frame hashes matched the two sessions
in order. The first pattern picture repeats at zero-based indices 90 and
180. The separate three-buffer check also passed on the remuxed clip.
This run produced 9,368,232 bytes with SHA-256
`6c35b6be19092c881f1dd9fdafab5cfbb6f387ebc6a6375fc24e8fed65584ff3`.
Regenerating the clip can change the timing and bytes.

**PC verification.** The stored keyframes at 0, 1.5, 3 and 5 seconds each
include the H.264 sequence and picture parameter sets. The last keyframe
was scheduled and did not restart the pattern. We decoded each section
separately with a fresh FFmpeg decoder, withholding the MP4 header and
stopping before the next keyframe. All four sections (90, 90, 120 and 60
pictures) matched the corresponding frame hashes from continuous playback.
We also checked the saved pattern and Liftoff clips this way. Each of the
three files had 360 matching pictures at regular 1/60-second intervals.
In a temporary copy we removed the inline parameter sets at 1.5 seconds.
Continuous playback still matched every frame, but the restart check rejected
the copy at picture index 90.

The [regression test](../tests/test_linux_n3_video.py) uses 60 pictures with
x264 and optionally repeats the full 360 with NVENC. On the RTX 3060 the
repeat produced a byte-identical MP4 even though the reconnect took 443 ms
instead of 395 ms. Both tests use temporary folders and generated video.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k recovery_clip
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k 'recovery_clip and nvenc'
```

**N3 hardware result, 2026-12-23.** We verified the same spare card using
its size and the hashes of both earlier clips. After checking for related
filenames, we added only `DCIM/100MEDIA/DJI_0003.MP4` without overwriting
files. The readback matched the SHA-256 above. We unmounted the volume
and the owner disconnected USB before playback.

The owner saw the pattern restart twice, play through and leave the
controls responsive. On another run the owner exited during playback,
reopened the clip immediately and reported successful replay and controls.
This tests the stock player with a continuous file timeline. The pauses
between connections were absent from the file. Live USB recovery, the
last hardware read of a frame and restoration after stopping the
experimental receiver remain unverified.

### Can an enabled 0600 mode start the RTP pipeline?

**No stock activation path was found.** The archived
`rtp_player_pipe_aac.json` connects an RTP transport stream source to
an AVC decoder, a YUV filter and a display overlay. The filter and
overlay specify 1920×1080 at 30 fps. A second branch connects an AAC
decoder to PCM output. Those are configuration values, with no measured
frame rate or latency.

The [library checks](../tests/test_linux_n3_hal.py) match all six node
names to installed libraries exporting component factories. Only five
of those libraries appear in the default OMX component list. The missing
one is the source, `libOmxRtptsDemuxer.so`.

| Check on 0600 | Finding |
|---|---|
| Component discovery | In `libOmxCore.so`, `DjiOmxCore::init` at `0x1afe0` reads the component list from `/system/etc/omx_config.json`. A parse failure leads to `getOmxModules` reading `/system/etc/omx_comp.txt`, absent from this image. `getHandle` at `0x1bb70` returns an error for an unknown component. |
| Source selection | The graph supplies only port definitions for the source. `OmxRtptsDemuxer::start` at `0x4c40` rejects an empty URI before starting the underlying demuxer. No stock caller supplying the stream address was identified. |
| Enabled modes | Only live view and local playback are enabled in the archived media configuration. `libWorkModeLiveview.so` names several other graphs, including `app_liveview_pipe.json`. The local playback mode's `start` at `0x1e80` returns success without selecting a graph. The [SD-card player](../docs/research/n3/N3_STOCK_FOLLOWUP.md) has its own source selection. |

The [image check](../tests/test_linux_n3_archive.py) finds the literal
`rtp_player_pipe` only in the system `/etc` directory entry across the
reconstructed system and vendor images. Static checks cannot rule out
dynamically constructed paths or a different runtime configuration.

Across all eight [pinned inventories](../tests/test_linux_n3_hal.py)
from 0112 through 1000, the RTP graph, OMX list and underlying
`librtpts_demuxer.so` have identical hashes. None lists the fallback
text file. The OMX core and RTP wrapper have different file hashes on
0600 and 0900, yet all 772 core rows and 129 wrapper rows match by
name, size and hash in the [function indexes](#function-comparison-for-0600-and-0900).
That comparison cannot establish runtime activation on either release.
The [0900 Windows report](#runtime-evidence) does not identify this
pipeline as its receiver. No RTP traffic or configuration changes were
needed for these checks.

REA records for the core, configuration readers and source wrapper are
`ev_45ad442150218e48f0cd64332313fc832594a95acbae8a4db4707aa23f900b2f`,
`ev_0c645f9f5df348116514fcf18c0ef322f10a49d809e9f9dd614b34bc3baea0c2`
and `ev_281803e31cfc1b1f6039870edc808ec30c505115b5717fd7f6a6dbee96e721dd`.

### Can Album index a PC-generated MP4?

**Yes. The owner found the six-second [test clip](README.md#prepare-an-n3-album-test-clip-on-the-pc)
in Album on an N3 running 01.00.0600.** The pattern moved through the
end of the clip and the menu controls worked after playback.
The clip uses the sender's synthetic source and H.264 encoder settings.
FFmpeg puts the resulting stream into an MP4 without re-encoding it.

The [archive test](../tests/test_linux_n3_hal.py) checks the following
evidence from 0600 build 24631. Addresses are relative to each ELF image.

* The media file module is enabled. `media_file2.json` includes `.MP4`,
  sets `only_dji_products` to false and enables file recovery. The DCF
  rule starts at directory 100 and file 1. The DCF library scans `DCIM`
  at `0x109f0`. The relative path `DCIM/100MEDIA/DJI_0001.MP4` fits the
  mounted path pattern in `libmedia_file_server.so`.
* In that server, `scanSingleDir` at `0x1d840` consults the scan policy.
  It checks the extension through `isFileSupported` at `0x1f1d0` and
  looks for an indexed record through `getReadyFileInfo` at `0x1f620`.
  The scanner can call `doRecover`, which uses `duss_remux_recovery`.
  Matching the name alone cannot guarantee an Album entry.
* In `libmf_fnm_common.so`, `Mp4FileParser::doDetailParse` at `0x58b20`
  finds the movie and video track. It reads the movie header, track
  dimensions, media header and sample count. The generated MP4 has
  `moov` before `mdat`, version-zero headers, one video track and no audio.

On the Omarchy NVENC run, the MP4 contained 360 distinct 1920×1080
H.264 High Level 4.2 pictures at 60 fps, with no B-frames. Keyframes
were at 0, 2 and 4 seconds. The largest original access unit was 51,457
bytes. Independent FFmpeg decodes to NV12 gave matching SHA-256 hashes
for every frame before and after remuxing. The movie duration was
6,000 ticks at 1,000 Hz and the video duration was 92,160 ticks at
15,360 Hz. The timing table specifies 360 samples of 256 ticks each.

For the physical test, the owner swapped the recording card for a spare.
The spare already contained media. After the owner approved the copy,
we verified that no related name existed in `100MEDIA` and created only
`DJI_0001.MP4` with overwriting disabled. The 9,074,279-byte file read
back with the same SHA-256 as the PC original,
`a68f7d51404c88a87f4f1580622be8cf14e521a389e44b595915addec5c9bd24`.
We unmounted the exFAT volume and the owner
[disconnected USB](#why-did-album-stay-grey-after-unmounting-on-linux)
before opening Album.

For a second test we [recorded Liftoff](README.md#record-a-simulator-clip-for-album)
on Omarchy through the monitor picker and the local sender. The PC decoded
360 distinct frames from the six-second MP4 at 1920×1080 and 60 fps.
The largest H.264 access unit was 219,508 bytes. Decoding could restart
at the keyframes two and four seconds into the flight.

We verified the same spare using its size and the first clip's SHA-256,
checked for conflicting names and added only `DCIM/100MEDIA/DJI_0002.MP4`.
The 9,065,339-byte copy matched the PC recording by SHA-256. After unmount
and USB disconnection, the owner reported smooth playback of the flight
in Album and responsive menu controls after exiting.

These visual checks did not measure the displayed frame rate or count
dropped frames. Neither test exercised
the bundled receiver, live USB transport or recovery after a stream.

### Can stock live view receive video from the PC without Album?

**No PC input was identified in the enabled 0600 live-view paths.** The
default decoder expects the goggles to act as the USB host and look for a
`2ca3:1020` device. On the [PC connection](../docs/research/n3/N3_USB_NETWORK.md#completed-live-check)
the computer is the host and sees the N3 as `2ca3:0020`. The two links
have different roles and product IDs. The presence of interface 3 on the
[Omarchy connection](#can-0600-present-usb-networking-without-storage)
does not identify a video input.

The [offline checks](../tests/test_linux_n3_hal.py) use the verified 0600
Assistant cache. The addresses below are ELF virtual addresses before
relocation. These are the shipped settings and code paths. We did not
observe the running configuration or identify the physical peer.

| Source selection | What it feeds |
|---|---|
| Main live view | In `libWorkModeLiveview.so`, the constructor at `0x1df40` passes `latency_first_lvpipe.json` to `LiveviewObjectPigeon`. Node 0 reads a WL video channel configured for H.265. The graph connects it through splitter 1 to live display 3. The source's `url` field contains JSON channel settings. |
| Stream source switch | `setStreamSourceType` at `0x21100` handles choices 0 and 1. It starts or stops display writeback and updates the sharing and recording channels. The inspected switch accepts a channel choice, with no field for a PC address. |
| App live view | `dji_media_service.json` enables `app_liveview` with `implement_in_rec_module` true. `parseWorkModeConfig` at `0x1ee00` selects the recorder sink. The alternative `app_liveview_pipe.json` reads a local MDC channel, encodes AVC and sends it to another local channel. Neither provides a PC source selector. |

The USB role follows from three steps in the decoder and framework.

1. In `libOmxWlVdecSource.so`, the constructor at `0x9660` clears the
   channel settings and selects USB (`0x14`). `setChlCfg` at `0xa2b0`
   reads the USB identifiers and interface. The graph specifies interface
   3 and supplies neither a protocol override nor `usb_recv_slave`.
   `init` calls `duss_wl_create_channel` at `0xcda0`.
2. In `libduml_frwk.so`, `init_wl_ctx` dispatches USB and the alternate
   `libwlm` protocol (`0x19`) to `wl_prot_vdec_create` at `0x187420`.
   The USB branch inverts the cleared receiver flag at `0x1878a8` and
   passes the result to `usbpri2_open`. The nonzero path reaches
   `usbpri2_host_register_device` at `0xd5bac`.
3. Separately, `wlm_cfg.json` assigns the media server's SDR input to a
   USB host channel with the same product ID and interface. Its output
   endpoint is 3 while the decoder graph specifies 4. Treat these as
   separate descriptions. The shared identifiers cannot establish which
   transport ran.

The 0600, 0900 and 1000 inventories match for `wlm_cfg.json`. Both the
live-view graph and its reader library differ between 0600 and 0900.
The [0900 remote playback analysis](../docs/research/n3/N3_STOCK_FOLLOWUP.md)
therefore cannot establish the 0600 runtime path. This result also leaves
the [stock network player](#can-djis-stock-0600-player-take-the-simulator-stream)
without a known user-selectable PC source. No USB traffic or changes to
the goggles were needed.

### Can the stock USB compositor or mirror accept a PC picture?

**No selectable PC input was found.** The [working 0900 receiver](#runtime-evidence)
uses [TCP, hardware H.264 decoding and direct VIDEO0 presentation](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L3-L10).
It [tracks the submitted frame descriptors itself](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L301-L339).
Its success does not show that the stock USB compositor accepts video or that
the 0600 display has finished reading a buffer on shutdown.

The [0600 Assistant cache](#verified-0600-assistant-cache) contains three
possible sources of confusion. Addresses below are ELF-relative.

| Component | Direction and ownership on 0600 |
|---|---|
| USB engine | The display thread in `liblw_compositor.so` acquires a queued frame and calls `UsbEngine::pushFrame` at `0x13ad8`. That method calls `usbpri2_send` at `0x3044` in `libewbsp_usbeng.so`. The USB branch returns the buffer to the queue. |
| Mirror | The UI library `libewplatform_unity.so` imports only two sender functions from `libmirror_control.so`. The latter's downward entry at `0x5bf0` expects an existing frame pointer. The push routine at `0x5540` uses a local queue, rotation and the [same display engine](#does-the-stock-display-engine-confirm-frame-release). We found no USB source feeding that entry. |
| USB Video Class | `libOmxUvcSink.so` consumes queued buffers in `processBuffer` at `0x5300` and pushes AVC configuration and frame data through `duss_hal_uvc_xfer`. The default OMX list omits this sink. The [mode records](../docs/research/n3/n3-stock-followup-evidence.json) disable `uvc_only` on both releases. |

The USB engine **does** implement `receiveFrame` at `0x3720`. It calculates
the expected byte count from a caller-supplied frame, calls `usbpri2_recv`
at `0x37a8` and checks the length. It does no H.264 decoding or presentation.
The only two static references found in that library were in unwind metadata.
The [image check](../tests/test_linux_n3_archive.py) finds the exact receive
symbol once in the system image, inside the engine itself, and zero times
in vendor. The send symbol occurs in both the engine and compositor.

The [inventory and function checks](../tests/test_linux_n3_hal.py) match
the complete USB engine and mirror library hashes between 0600 and 0900.
Across 587 binaries per [index](#function-comparison-for-0600-and-0900),
each has just one `receiveFrame` row, the 232-byte implementation. All
476 compositor rows match despite different file hashes. The UVC sink
matches on 136 of 137 rows, with a difference in `getComponentFactory`.
This comparison cannot exclude indirect callers or establish runtime
activation. We sent no USB video and left the stock configuration intact.

### Can MDC carry a simulator picture to the stock display?

**No usable PC input was found on 0600 build 24631.** The configured live
view routes a splitter output toward the recorder. The only direct
MDC-to-display graph found in the top-level `/system/etc` JSON files
belongs to a disabled camera mode. These are static results from the
[Assistant cache](#verified-0600-assistant-cache). We did not start any
goggles services or change the work mode.

| Stock configuration | Direction of video |
|---|---|
| `latency_first_lvpipe.json` | The WL decoder feeds splitter 1. One branch goes to display 3. The other goes through 4 to MDC sender 5 on `zv900_liveview_pigeon_chn`. |
| `lcdcwb_pipe.json` and `recorder_cfg.json` | LCD writeback feeds a 2D processor and a YUV sender. The recorder lists `zv900_liveview_lcdc_chn` and `zv900_liveview_pigeon_chn` on `local_mdc`, then encodes H.264. Its enabled stream sink is an AVC sender. The writeback JSON alone does not name its destination. |
| `app_liveview_pipe.json` and `wifi_share_pipe.json` | Both read the local LCD channel. The app graph encodes AVC for `zv900_app_liveview_chn`. The Wi-Fi graph feeds a wireless encoder. The [live-view settings](#can-stock-live-view-receive-video-from-the-pc-without-album) select the recorder for app sharing and disable Wi-Fi sharing. |
| `vst_left_eye_pipe.json` | The camera reader uses `dev_zv902`, channel 0, and feeds 1280×720 YUV420SP directly to the live renderer. The N3 configuration disables VST. |

**A simulator sender exists.** In `libMediaSimulatorLinker.so` the constructor
at `0x8790` selects `simulator_mdc_channel` on `local_mdc`. The stream handler
at `0x8e30` passes data to `MbPipeLinker::sendBuffer`, which calls
`mdc_sender_send` at `0x8468`. The only linker functions imported by
`dji_sys` are `stop_simulator_linker` and `destory_simulator_linker`
(spelling in the binary). The [simulator work mode](../docs/research/n3/N3_STOCK_FOLLOWUP.md#the-simulator-obstacle-is-unchanged)
is disabled and its library exports no factory.

The [image checks](../tests/test_linux_n3_archive.py) and
[library checks](../tests/test_linux_n3_hal.py) account for every
null-terminated occurrence of the channel name and the create/start
function names inside the linker itself. The two matches for each
of `video_reader.avc.mdc` and `video_reader.hevc.mdc` are inside
`libOmxMdcSource.so`. The vendor image has none of these names. A
dynamically constructed name would escape this check.

**The service flag alone is inconclusive.** The media service sets
`mdc_server.loadable` to false, but the OMX resource provider can call
`mdc_service_start` at `0x1c9c` in `libOmxMdc.so`. The client and server
use Android Binder. `libmdcbuffer.so` imports and shares memory handles.
These interfaces provide local data exchange. They do not establish
a USB or network source selectable from the N3.

**Shutdown can abort the process.** On a successful channel reconfiguration,
`triggerAndWaitBufferReturn` in `libOmxMdcSenderSink.so` polls the pending
buffers up to 50 times with 20 ms sleeps. If entries remain after the
final check, it calls `__android_log_assert` at `0xdc50`.
`libOmxMdcSource.so` clears its filled queue and releases the receiver.
A failed deinitialization reaches the same assertion at `0x10028`
before service disconnect. The shipped `liblog.so` calls `abort` at
`0xaca4`. The server's `Receiver::releaseBuffer` at `0x236a0` removes
a reference by ID. It gives no evidence that the display finished
reading the frame or that the DJI screen recovered.

### Which stock clients can select a player source?

The [image check](../tests/test_linux_n3_archive.py) counts three
null-terminated symbol names in the 0600 system and vendor images.
We mapped the matching system blocks to files with read-only `debugfs`
and checked the [dynamic symbols](../tests/test_linux_n3_hal.py) with
`readelf`. The vendor image had no matches.

| Entry point | System matches | Consumers |
|---|---:|---|
| `gls_player_play_file` | 2 | Only `dji_glasses` imports this wrapper from `libapp_util.so`. The traced menu action selects an SD-card file. |
| `player_set_data_source` | 10 | Six clients import the remote C API. They are `libapp_util.so`, the disabled DMP mode, `dji_player_performance_test`, `dji_player_gtest`, `dji_plus_media_player_test` and `test_dmp`. The local and remote player libraries each contain the name twice. |
| `DjiMediaPlayer::setDataSource(char const*)` | 3 | The remote C wrapper and `dji_playerclienttest` import this C++ method from `libDjiMediaPlayer.so`. |

The additional clients are local test programs and the
[disabled DLNA path](../docs/research/n3/N3_STOCK_FOLLOWUP.md#dlna-is-implemented-but-the-stock-activation-path-is-blocked).
None establishes a way to choose a PC stream from the normal menus.
These counts cover the named interfaces only. They cannot exclude
indirect calls, alternate APIs or runtime configuration changes.

### Does leaving Gallery confirm that live view recovered?

**A stop acknowledgement and a closed Gallery page can both occur without
confirmation that the display recovered.** The 0600 UI requests live view
and has a five-second timeout for leaving the player page. That timeout
does not bound decoder cleanup, display release or the first new picture.

The [player checks](../tests/test_linux_n3_hal.py) and
[Gallery checks](../tests/test_linux_n3_archive.py) pin selected branches
in the verified Assistant cache. The following addresses are ELF virtual
addresses before relocation.

| Event | What the stock software does |
|---|---|
| Normal stop | In `dji_glasses`, `gs_player_request_stop` calls `gls_player_stop` at `0x1e6c0`. In `libapp_util.so` that wrapper calls `PlayerManager::release`, which queues message 4. The handler at `0x1cec88` either calls `onHandleRelease` directly or arranges a callback during a 3D mode switch. Message 3 uses a separate `doStop` path. |
| Source rejected | When `doSetSource` returns false, the message loop branches at `0x1ceb58` to a play-failed notification. Gallery handles notification 3 at `0x553e854` and can show a confirmation dialog. Once the source is accepted, `doSetSource` returns true even if `setupPipeline` returns false at asynchronous preparation. Source acceptance alone cannot confirm playback. |
| Card reported absent | `onSDCardStateChanged` at `0x1ca620` queues message 11 when the insertion bit is clear. If the source flag is set, the handler sends player error 12 at `0x1cec74`. This branch does not itself release the player. A card event is distinct from losing a PC stream. |
| Playback error | In `libew_gls.so`, `onPlayErrorEvent` at `0x553e970` can display a dialog. Error 13 signals `errorExit` directly when exit is not already in progress. The confirmation handler at `0x55407e0` checks player state before signalling exit. Neither a prompt nor an error notification guarantees a completed stop. |

**What the acknowledgement means.** In `onHandleRelease` at `0x1cd1a0`,
a clear source flag leads to `gls_player_stop_ack(1)` without calling
`doRelease`. With the flag set, the handler forwards the result of
`doRelease` and clears the flag. A missing player at the initial check
or a failed `player_get_parameter` call reaches the true return at
`0x1cb960` before `player_release` at `0x1cb99c`. An error returned by
`player_release` itself instead reaches the false return at `0x1cba60`.

**How the page exits.** Gallery's `onStopAck` at `0x553e6e0` logs the
acknowledgement and selects the next page state by media mode. Modes 1
and 11 go to page state 2. Other modes go to state 7, which schedules a
timeout and requests live view (mode 1). Gallery sets a 5,000 ms delay
at `0x5541638`. In `libewrte_gfx_soft.11.00.so`, `EwGetTicks` at `0x15370`
uses monotonic milliseconds. Both `onWorkMode` seeing mode 1 during exit
and `onSwitchingToLiveViewTimeout` at `0x5541990` select state 2. That
state calls the page exit method. Neither branch checks for a new frame.

**Display cleanup is separate.** In `libOmxDispSink.so`, `deinit` calls
[`stopVideo`](#what-happens-to-the-last-frame-in-djis-0600-software)
at `0xb930` with a display handle. The plane release can fail while
`stopVideo` returns zero. The later display close at `0xbcac` has its own
error path.

The overlay's command handler and frame callback both call
`returnLastHoldBuffer` at `0x105b0`. It hands the held buffer to the port
only when the port state is 4, the counters differ by one in the expected
direction and the buffer pointer is present. It returns zero even when
it skips that handoff. This result cannot establish the final hardware
read or justify recycling a frame in the experimental receiver.

The [owner's tests](#stock-playback-on-the-owners-n3) verified
normal playback and controls. No fault was induced on the headset.
Keep frame ownership, visible recovery and responsive controls as separate
checks before any live receiver trial.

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

### Decoder, memory and display beyond the wrapper

The [system inventories](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674)
and [function indexes](https://github.com/LAP87/OpenDJI/tree/971e737642731bb64bf52b5ad774a8abe1b562b9/findings/reversing/index)
give different information. A file hash covers the complete file. The
matched rows below require the same name, size and normalized decompiler
hash, counting duplicates. The indexes identify files by basename.

| System path | CSV lines 0600 / 0900 | File SHA-256 | Matched rows / total per build |
|---|---|---|---|
| `bin/test_vdec` | 373 / 373 | Same | 160 / 160 |
| `lib64/libion.so` | 1126 / 1129 | Same | 34 / 34 |
| `lib/modules/vc_decoder.ko` | 928 / 930 | Different | 118 / 118 |
| `lib64/lib_vc_decoder.so` | 1004 / 1007 | Different | 446 / 1,212 |
| `bin/test_disp` | 293 / 293 | Different | 1,382 / 1,382 |
| `lib64/libdisp_eng.so` | 1056 / 1059 | Different | 41 of 93 on 0600 and 95 on 0900 |
| `lib64/liblw_compositor.so` | 1145 / 1148 | Different | 476 / 476 |
| `lib64/libbufferque.so` | 1028 / 1031 | Same | 90 / 90 |
| `lib64/libdfb_utils.so` | 1054 / 1057 | Same | 77 / 77 |
| `lib64/libduml_fb.so` | 1071 / 1074 | Different | 85 / 85 |

**Decoder and memory.** All 54 kernel modules differ by file hash. For 52,
including `vc_decoder.ko`, all indexed rows match. The stock `test_vdec`
index contains ten receiver names, including ION attachment, allocation,
mapping and all three codec lookups. This cannot confirm available memory,
frame descriptor layout or kernel behavior on the N3.

The receiver opens `libduml_vcodec.so` directly. That wrapper has short
entries for names with larger records in `lib_vc_decoder.so`. The larger
records for `DecDecode`, `DecPictureConsumed` and `DecSetPictureBuffers`
match across releases. Those for `DecInit` and `DWLMallocLinear` differ.
The short entries could be import stubs. A name match alone cannot
establish binding or a change in behavior.

**Display.** The stock display test has matching indexed functions. The
display engine library differs, and `etc/display_frame_rate_map.json`
(lines 467 / 468) grew from 2,158 to 5,122 bytes. Neither file is directly
opened by the receiver source. The [stock timing check](#does-the-0600-live-view-rate-map-apply-to-video0)
identifies the plane selection and the limits of this comparison.

To reproduce the file comparisons, also save `n3-0600.csv` and `n3-0900.csv`
from the pinned inventory revision without changing their line endings.

```bash
N3_INVENTORY_DIR=/path/to/inventories N3_FUNCTION_INDEX_DIR=/path/to/index \
  .venv/bin/python -m pytest -q tests/test_linux_n3_hal.py -k 'inventories or function_indexes'
```

### Does the 0600 live-view rate map apply to VIDEO0?

**The stock video path and the receiver both request plane 4. Only the
stock path was seen selecting a refresh rate from the map.** The
[receiver targeting 0900](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L563-L587)
opens controller 0, requests mode 6 with plane 4, sets blending and
registers the frame callback. In the 0600 HAL, `display_aquire_plane`
at `0xc3500` uses the supplied plane for mode 6. Mode 1, used by the
stock video branch at `0x16a90` in `libOmxLiveDispSink.so`, limits the
search to plane 4. The graphics branch requests plane 5. These are
requests and do not establish availability.

On 0600, node 3 in `latency_first_lvpipe.json` selects
`/etc/display_frame_rate_map.json`. The map has 20 input rates and
11 distinct 1080p timings. The [archive checks](../tests/test_linux_n3_hal.py)
compare the parser's IDs against the first display's supported list.
The rate-change handler at `0x19310` compares aircraft metadata to the
map within 0.00002 fps, checks the display list and calls the synchronous
timing setter at `0x195fc` on a match. It also has a fallback path.

| Input rate | Matching 0600 entry | Display timing | ID |
|---|---:|---|---|
| 60 fps | 60.0 | 60.0000 Hz | `0x793` |
| 60000/1001 fps | 59.9400599 | 59.9403 Hz | `0x790` |
| 59.94 fps rounded | None within tolerance | Fallback unverified | — |

The receiver does not load the timing setters. A 60 fps PC stream alone
cannot tell us the active panel rate. The 0900 inventory gives the map's
size and digest. We did not have its entries for comparison.

The [function indexes](#function-comparison-for-0600-and-0900) match
the HAL plane acquisition and timing functions. Higher-level code differs.
These numbers are indexed function sizes in bytes, excluding short stubs.

| Stock function | 0600 | 0900 |
|---|---:|---:|
| Display engine open / close | 2,464 / 300 | 2,484 / 316 |
| Live-view sink init / deinit | 2,884 / 1,036 | 2,912 / 1,048 |
| Live-view sink parseConfig / processBuffer | 4,288 / 1,648 | 5,468 / 44 |
| Live-view sink displayVsyncCtrl / returnDisplayBuffer | Neither name indexed | 3,244 / 208 |

**Shutdown remains unverified.** The 0600 sink [releases the plane before close](#what-happens-to-the-last-frame-in-djis-0600-software).
The [receiver exits directly](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1341-L1360)
without loading either function, including on failure after acquisition.
The [recovery helper](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1227-L1244)
waits a bounded time for process exit. It cannot confirm the last display
read or successful return of the DJI screen. The timing map provides
no safe delay for reclaiming a frame.

### Does the wrapper use lib_vc_decoder.so?

**Yes, the 0600 wrapper lists it in `DT_NEEDED`.** The
[cache check](#verified-0600-assistant-cache) found 161 distinct imported
function names in the wrapper. Of those, 29 unversioned names match visible
exports in the decoder, including `DecInit`, `DWLMallocLinear`, `DecDecode`
and `DecPictureConsumed`. The index screen below missed `DecDMVConsumed`
because its decoder implementation occupies only eight indexed bytes.
This establishes a direct dependency. The actual calls on an H.264 stream
and Android's runtime symbol resolution remain unobserved.

The earlier [offline comparison](../tests/test_linux_n3_hal.py)
checks all 587 binary names in each [pinned function index](https://github.com/LAP87/OpenDJI/tree/971e737642731bb64bf52b5ad774a8abe1b562b9/findings/reversing/index).
It selects names with only 1- or 16-byte entries in `libduml_vcodec.so` and
at least one entry larger than 16 bytes in `lib_vc_decoder.so`. This is a
screen for possible imports. It excludes small implementations and cannot
identify the library chosen by Android.

Both firmware builds yielded the same 28 candidates. Only the decoder library
had larger entries for all 28. The only other matches were in two stock
test executables, `bin/vsi_h264_testdec` and `bin/vsi_jpeg_testdec`.
Three names had no other large entries anywhere in either index.
They were `DecEndOfStreamWithMode`, `DecFlush` and `VCDecDumlRegisterLogCallback`.

| Candidate | Wrapper sizes in bytes | Decoder sizes in bytes | Larger decoder record across releases |
|---|---|---|---|
| `DecInit` | 1, 16 | 1,460 | Different normalized hash |
| `DWLMallocLinear` | 1 | 16, 668 | Different normalized hash |
| `DecSetPictureBuffers` | 1, 16 | 276 | Matches |
| `DecPictureConsumed` | 1, 16 | 308 | Matches |
| `DecDecode` | 1, 16 | 228 | Matches |

**Controls.** The [0600 player manifest](../docs/research/n3/n3-0600-decoding-player-evidence.json#L843-L912)
identifies three undefined FFmpeg functions in `libOmxFFNetDemuxer.so`.
All three passed the same screen against `libffmpeg4.so`. Conversely, the
manifest lists `libduml_hal.so` as a dependency of three player libraries
and the screen found zero candidates in each pair. Missing matches therefore
cannot rule out a dependency. The indexed hashes also cannot distinguish
a rebuild from a change in decoder behavior.

The wrapper's whole-file hash also matches the 0900 and 1000 inventories.
The decoder differs on those releases, so the 29-name result applies to 0600.

### Initialization and memory allocation on 0600

There are two allocation questions. The [receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L551-L670)
calls HAL memory allocation and mapping directly for its video buffers.
It opens the decoder only after those calls succeed. The receiver never
requests `DWLMallocLinear` or `DecInit` by name. Any work they do inside
the decoder would be additional to the requests observed by the PC test.

The [index check](../tests/test_linux_n3_hal.py) compares records larger
than 16 bytes to avoid conflating short entries with longer implementations.
It orders records by position within each binary and verifies the complete
name sequence before comparing sizes and normalized hashes. The following
results hold separately in `lib_vc_decoder.so` and `vsi_h264_testdec`.
No firmware code was executed.

| Function | Bytes in each build | Normalized hash from 0600 to 0900 |
|---|---:|---|
| `DecInit` | 1,460 | Different |
| `DWLInit` | 1,644 | Different |
| `DWLMallocLinear` | 668 | Different |
| `DWLFreeLinear` | 72 | Same |
| `DWLRelease` | 820 | Different |
| `DecRelease` | 252 | Same |
| `H264DecInit` | 1,640 | Different |
| `H264DecGetBufferInfo` | 364 | Different |
| `H264DecAddBuffer` | 1,720 | Different |
| `H264DecNextPicture` | 472 | Same |
| `HevcDecInit` | 1,256 | Different |
| `HevcDecDecode` | 5,004 | Different |
| `HevcDecGetBufferInfo` | 408 | Different |
| `HevcDecAddBuffer` | 2,060 | Different |
| `HevcDecNextPicture` | 192 | Same |
| `HevcDecPictureConsumed` | 296 | Different |
| `HevcDecRelease` | 556 | Same |

Of the decoder library's 598 larger records, 348 retained both size and
hash, 249 changed hash alone and one changed both. All positions shifted
by either 80 or 160 bytes. Both groups contain matching and differing
hashes. In contrast, all 132 larger records in the JPEG test executable
matched, including its own `DWLMallocLinear`. These comparisons cannot
identify a change in argument layout, an increase in memory requirements
or a specific cause of playback failure.

**Decision.** Keep the current buffer count, stride and decoder settings.
The [startup test](#offline-startup-and-recovery-checks) verifies the
receiver's inputs. The missing evidence is what the 0600 decoder accepts
and allocates internally. A successful mock allocation cannot answer that.

### H.264 frame numbering across recovery

Of the 1,212 indexed entries in `lib_vc_decoder.so`, only one changed size.
The larger `h264bsdCheckGapsInFrameNum` record grew from 1,340 to 1,416 bytes.
Its name suggests a check we can perform on the PC. It does not explain the
change or establish that the N3 calls this function.

The [sender tests](../tests/test_linux_n3_video.py) use FFmpeg's
`trace_headers` to read every slice after transmission over localhost.
On the RTX 3060, all 360 generated pictures and all 1,800 pictures from a
private PipeWire source with simulated Liftoff resets decoded successfully.
Both streams used eight-bit `frame_num` and disallowed gaps. Every IDR began
at zero and each following picture advanced by one. The PipeWire run
produced an early IDR at picture 301 and started its second connection at
picture 901 with another IDR. Removing one picture from an in-memory copy
of each second connection triggered the expected discontinuity check.

```bash
N3_TEST_NVENC=1 N3_TEST_PIPEWIRE=1 .venv/bin/python -m pytest -q -s tests/test_linux_n3_video.py -k recovery_frame_numbers
```

This covers the generated inputs on this PC. It leaves hardware decoding,
receiver-side frame rejection and display recovery on 0600 unverified.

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
map. The 0600 firmware exports matched all 53 `libc.so` imports and all
three `libdl.so` imports, including the three omitted names. The test
compares symbol type and version as well as name.

On both releases, the stock `test_disp` index contains all 14 HAL names and
`test_vdec` contains all three codec names used by the receiver. Their short
entries could be import stubs. Neither program was run.

### Which updates can supply the missing library metadata?

[DJI's release notes](https://dl.djicdn.com/downloads/DJI_Goggles_N3/20251030/DJI_Goggles_N3_Release_Notes_EN.pdf)
date 0600 to October 30, 2025. On December 22, 2026 the
[N3 downloads page](https://www.dji.com/goggles-n3/downloads) listed apps and
documents. We found no standalone system package there or in the local
Assistant 2 data under Wine. In the owner's Windows VM, Assistant 2 listed
0600 as current and offered Refresh. The owner confirmed a successful
refresh and a responsive DJI screen. That operation did not run our receiver.

The [eight N3 inventories](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674)
give three ways to source the same codec wrapper. The table shows SHA-256
prefixes for files under `/system/lib64`. The comparison used all 64 digits.

| Inventory | `libduml_hal.so` | `libduml_vcodec.so` | `lib_vc_decoder.so` |
|---|---|---|---|
| 0112, 0200, 0300, 0400, 0500 | `cf4c2d0ee76c` | `bd1d50a5bd97` | `d495ac9524a6` |
| 0600 | `0e3e489bbb69` | `1ea128023f42` | `7145669a9366` |
| 0900, 1000 | `3df35f7d26cf` | `1ea128023f42` | `4fe91f14cc26` |

Prioritize 0600 for its unique HAL and decoder. A hash-matched wrapper from
0900 or 1000 can answer the same static dependency question. Both newer
releases also supply the same comparison HAL and decoder. All 16 selected
1000 records in the [stock follow-up](../docs/research/n3/n3-stock-followup-evidence.json)
matched by path, size and SHA-256. This comparison cannot establish what
Android actually loads, or make one firmware release interchangeable with another.

To repeat the comparison, save all eight CSVs from the pinned revision above,
including the full 126,988-byte `n3-1000.csv`. The Gist API preview truncates it.

```bash
N3_INVENTORY_DIR=/path/to/inventories .venv/bin/python -m pytest -q tests/test_linux_n3_hal.py::test_n3_library_sources
```

### Check an archived DJI library offline

The [ELF test](../tests/test_linux_n3_hal.py) uses GNU `readelf` on Linux.
The first command needs only this checkout. The second accepts an archived
HAL or codec wrapper. The third compares a wrapper and decoder. Each supplied
file must match its [inventory hash](#library-comparison-on-2026-12-22) before
inspection. No command loads a library or contacts the headset.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_hal.py::test_n3_receiver_elf
N3_ELF_FILE=/path/to/libduml_hal.so .venv/bin/python -m pytest -q -s tests/test_linux_n3_hal.py::test_n3_library_elf
N3_ELF_FILE=/path/to/libduml_vcodec.so N3_DECODER_FILE=/path/to/lib_vc_decoder.so \
  .venv/bin/python -m pytest -q -s tests/test_linux_n3_hal.py::test_n3_library_elf
```

The wrapper alone reports the exact `lib_vc_decoder.so` dependency check and
its undefined function names. Adding the decoder identifies unversioned
imports matching visible decoder exports. Inspect versioned imports separately.
A passing test means the check completed.
Read the direct dependency result and matching names before drawing conclusions.

For each HAL and the shared codec, record the file hash, `.text` SHA-256,
ordered `DT_NEEDED` list and matching dynamic function exports. The check
counts directly defined, visible functions, including default symbol versions.
An absent direct export warrants checking the library's dependencies. A
successful static check still leaves loader search paths, calling conventions
and hardware behavior untested.

### Verified 0600 Assistant cache

On 2026-12-22 we checked a copy of a Windows Assistant 2 Consumer Drones Series
2.1.43 file from `DJIEngine\DJIData\firm_cache`. The 212,161,280-byte file
was the system module (2805) for build 24631. The initial search by full
archive or ZIP size missed it. The copy's SHA-256 matched on Windows and Linux.
Keep the original and the copy outside Git. No refresh is needed to inspect
an existing copy.

| Item | Verified SHA-256 |
|---|---|
| Entire cache file | `3ebd6b272b0ae7164f394ea1fc8779501ccac01c27530b07d54c0e5848ee3ca2` |
| Payload starting at byte offset 608, including 31 padding bytes | `f0b52cce2ae766ac82db4686f0665b13a891f814fa8bb52009a29843f8a0764d` |
| First 212,160,641 bytes of that payload (ZIP) | `45a69d5ab2a9ff2310e4525452a36e8403e182c902a7a611dba421c2d910622c` |
| Reconstructed 654,311,424-byte system image | `15403d20ef91ffba0800252a92d375a6f31ae252bbdd1ebe14076d9b7f149c40` |

The payload, ZIP and image match the [prior 0600 record](../docs/research/n3/n3-firmware-0600-evidence.json).
All five library files checked against their full SHA-256 values. GNU
`readelf` found all 14 HAL and three codec names requested by the
[receiver](#what-the-receiver-actually-checks), including the three detach
functions omitted from its startup checks.

| Library | Direct dependencies | Executable section (`.text`) SHA-256 |
|---|---:|---|
| `libduml_hal.so` | 11 | `17abd21f498d142ffdc7ee0a655756bf5826ac93dd2c07aef70beae5ba6488d6` |
| `libduml_vcodec.so` | 14 | `8bfe76d114fa77b9374f5e274d945005f2f4d7893708c2dacfe8d1bdb05b5ec1` |
| `lib_vc_decoder.so` | 5 | `ca940601b9ea8fc62746257e36b5d553a61c1619e5bb7d0db686c6757dcaed43` |

To reproduce with the [offline archive test](../tests/test_linux_n3_archive.py),
use the same prerequisites as for the complete update below. The filename
is arbitrary. The test checks the entire file hash before using the offset.

```bash
N3_FIRMWARE_ARCHIVE="$HOME/Downloads/N3-0600.cache" \
  .venv/bin/python -m pytest -q -s tests/test_linux_n3_archive.py::test_n3_archive
```

The test also checks the task library and the display functions used in
the [shutdown analysis](#does-display-close-wait-for-callbacks).
It prints the dependency lists and matching names. It neither loads
firmware code nor accesses the headset. Matching the archived image does
not authenticate DJI signatures or measure the installed system.

### Check a complete update without installing it

The [0600 archive study](../docs/research/n3/N3_FIRMWARE_0600.md#method-and-verification-limits)
and [0900 follow-up](../docs/research/n3/N3_STOCK_FOLLOWUP.md) describe plaintext
Android update packages. The [offline archive test](../tests/test_linux_n3_archive.py)
accepts the three exact files below. Only the offline test accepts these inputs.

| Update | Build | Expected archive bytes |
|---|---:|---:|
| `V01.00.0600_zv300_dji_system.bin` | 24631 | 212,264,960 |
| `V01.00.0900_zv300_dji_system.bin` | 29024 | 222,156,800 |
| `V01.00.1000_zv300_dji_system.bin` | 32056 | 222,412,800 |

The same check accepts a standalone system module (2805) if its complete
digest matches the recorded member. The 0900 and 1000 members are
222,053,376 and 222,314,976 bytes respectively. Only the 0600 Assistant
copy has been tested here. Keep the N3 on 0600. The inventory and
function-index comparisons need no firmware change or newer cache.

Use Python 3.11 or later with pytest, `brotli`, `debugfs` and GNU `readelf`.
For 0600, the [display layout check](#does-0600-expose-a-display-fence)
also uses a 64-bit Linux C compiler (`cc`) and Linux development headers.
Keep the input outside the checkout. No device, elevated privileges, network
connection or firmware update is needed.

```bash
N3_FIRMWARE_ARCHIVE=/path/to/V01.00.0600_zv300_dji_system.bin \
  .venv/bin/python -m pytest -q -s tests/test_linux_n3_archive.py::test_n3_archive
```

The test checks archive size and SHA-256 before parsing. It verifies the embedded
ZIP digest and reconstructs the system image in a private temporary directory.
For 0600 it also reconstructs the vendor image for the
[session file checks](#what-could-survive-a-power-cycle-on-0600).
It verifies each image hash before using `debugfs`. Each library
must match its recorded firmware hash before ELF inspection. Nothing is mounted
or executed from the archive. The temporary directory is removed on normal
completion and test failure. Matching the research hashes establishes consistency
with those records, without authenticating DJI signatures or this headset.

On 2026-12-22 the historical 0600 and 0900 download links returned HTTP 403.
On 2026-12-23 the same mirror returned HTTP 403 for both 0900 and 1000.
The [OpenDJI firmware matrix](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/firmware/zv300-firmware-matrix.md#L17-L18)
agrees with the recorded sizes and hashes. We found no standalone archive
for either version on [DJI's N3 downloads page](https://www.dji.com/goggles-n3/downloads).

A synthetic update for each of the three records exercised both formats. Checks rejected
altered archive, ZIP, image and library hashes and a newer decoder paired with 0600. The original
full archives remain untested here. The 0600 system module passed separately.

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
before driver overhead. The [ten-picture memory budget](#memory-budget-on-0600)
also accounts for the separate display copies in the PC experiment.
The [PC frame-reader test](README.md#test-the-bundled-receivers-frame-reader) replaces
the decoder and skips memory and display initialization.

### 0600 decoder and display interfaces

**Keep the current allocation settings for offline tests.** Static analysis of
build 24631 found no requirement to increase the buffer count. The
[archive test](../tests/test_linux_n3_archive.py) checks the stock
`test_vdec` and `test_disp` file hashes and their relevant imports. Neither
stock executable was run. The field comparisons below come from inspection of
the AArch64 code, independent of the receiver's C declarations.

| Interface | Evidence on 0600 | Receiver comparison |
|---|---|---|
| Decoder open | `vdec_open` copies 80 bytes. The stock decoder test places stream-empty, frame-start, frame-full and error callbacks at byte offsets 8, 16, 24 and 32, followed by four context pointers at 40–64. | Same offsets and context arrangement. |
| Decoder start | The 48-byte start block contains a pool pointer at 16, scale dimensions at 24 and 28, alignment at 32 and a one-byte no-reorder request at 40. The wrapper accepts 256-byte alignment and format 2. | No scaling, 256-byte alignment, NV12 and no reordering match these checks. |
| Pool | Frame and stream pointer arrays at 0 and 8, then 32-bit counts at 16 and 20. `test_vdec` uses 20 of each. `vdec_bmgr_init` rejects counts above 20. | Eight of each fits the upper bounds. The minimum for continuous decoding remains unknown. |
| Stream | 456 bytes. Memory handle at 32, dimensions at 48/52, length at 64 and timestamp at 448. | Matches the receiver. The stock submission places a stream in the second pointer slot and an output frame in the first for priming. |
| Frame | 816 bytes. Memory handle at 32, format at 40, dimensions at 56/60, strides at 64/92, heights at 76/104, UV offset at 96 and plane count at 176. | Matches. The wrapper can write the plane lengths at 80 and 108 and update the UV offset. |
| Display | The stock example uses acquisition mode 6, a 24-byte blend block and a callback receiving instance, plane, frame pointer and user context in that order. | Matches the source. Plane 4 availability and actual frame timing remain open. |

For 1920×1080 with a 2,048-byte stride the initial Y and UV extents are
2,211,840 and 1,105,920 bytes. Their sum leaves 28,672 bytes in each
3,346,432-byte allocation. This calculation covers the visible rows.
The decoder can report different dimensions or padding. The PC loopback
now supplies plane lengths for its decoded pictures in place of sentinels.

**Frame ownership remains unresolved.** The HAL dispatches a batch of frame
pointers from the display driver. Its plane-release path can also deliver
callbacks. Neither path establishes a guarantee of submission order.
The [receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L390-L435)
returns older frames when a newer frame completes. It identifies completions
by descriptor address, with no submission number in the callback.

The [host test](../tests/n3_receiver_session.c) submits A and B, then completes
B first. The receiver returns both descriptors. A delayed completion for A
before reuse is ignored. After A is submitted again, that same completion
returns the new A even though the display has yet to acknowledge it.
The test reproduces this limitation of the pinned receiver. It does not
establish that the physical driver delivers late completions.

The same host test simulates a callback inside the display submission
followed by an error from that submission. The pinned callback queues
the frame once and the error path queues it again. The test stops before
the worker can return either entry to the decoder. We have no evidence
that 0600 produces this combination. A receiver that must tolerate it
needs to reconcile the callback with the submission result before recycling.
The [guarded PC model](#when-can-the-simulator-return-a-buffer) does this.

**Release and shutdown.** The stock decoder test has explicit stop, memory
release and close calls. The display example includes plane release on a
failed registration path. The wrapper's `vdec_stop` requests end of stream,
waits, withdraws both pools and tears down queues. The wait can time out
without a failing stop result. The bundled receiver exits the process on
initialization failure and at session end. It does not follow those explicit
cleanup paths. The host simulation's frees and thread join belong to the
test harness. Neither process exit nor a zero stop result proves that the
DJI display recovered.

Static evidence from the local REA/Ghidra review, using ELF virtual addresses
before Ghidra's 0x100000 rebase:

- `test_vdec` open, allocation, start and callbacks at 0x48b0, 0x5310, 0x59e0,
  0x49f0 and 0x4cd0. Evidence `ev_ff6d737d54598053ff1b252207d1f8cef4e6819738d8ad6742649f1dc30b6ae5`.
- `libduml_vcodec.so` open, start, pool setup, stop and close at 0x3f140,
  0x41060, 0x43730, 0x41c40 and 0x40de0. Evidence
  `ev_702d998b7c5c0a490181fa3cef8f7dd240e46285227ada3fcc4b94d5cc41ce65`.
- `test_disp` registration, callback, push and blend at 0x2a70c, 0x2a850,
  0x2abdc and 0x2b25c. Evidence
  `ev_8c138986159a94e47282dc05e2b91b067c8096b07ae7869e7a1aa3c3661ef7e5`.
- Additional instruction checks in `libduml_hal.so` at 0xc1c50–0xc1d9c
  and 0xc3b58–0xc3bf8 cover frame callbacks. The codec's frame extent
  writes are at 0x405ec–0x40634 and 0x40480.

### Waiting for each display completion on the PC

The [ownership simulation](../tests/n3_receiver_ownership.c) uses the
receiver's mailbox, eight frame descriptors, three display slots and return
worker. It replaces the pop handler in the model only. Completing B leaves
A unavailable until A's own callback. An inline callback, a rejected push
and a duplicate before reuse each leave at most one return per frame.

With the worker paused, three submitted frames, four superseded frames
waiting for return and one parked frame occupy all eight buffers. The
model refuses further offers. On shutdown it returns the parked frame
without displaying it and accepts outstanding completions. If any submitted
frame reaches five simulated ticks, the session fails and keeps unconfirmed
buffers out of circulation, even if other frames keep completing. A fresh
context with separate buffers can run while the old context remains alive.

The ticks give a deterministic test boundary. A real timeout still needs
measurement. The worker runs synchronously here. The [threaded loopback](#threaded-frame-ownership)
exercises the same [completion handler](../tests/n3_receiver_completion.h)
with a separate watchdog process. When the display sees the decoder's
original descriptor, a duplicate **after** a valid completion and reuse
still looks like a completion for the newer picture.

### What if a return list omits an older picture?

The [ownership test](../tests/n3_receiver_ownership.c) gives both handlers
identical descriptor addresses and submission order. For each queue limit
it fills the display slots, then enumerates every ordered list of zero
through six entries drawn from the current addresses and one stale copy
of slot 0. An entry can repeat. The stale
copy has identical descriptor bytes to the current slot 0 at a different
address. This isolates the callback policy from address reuse.

| Outstanding pictures | Lists tested | Lists missing a current address | Lists where the bundled callback queued an omitted slot |
|---:|---:|---:|---:|
| 1 | 127 | 7 | 0 |
| 2 | 1,093 | 247 | 120 |
| 3 | 5,461 | 2,905 | 1,932 |

The
[bundled callback](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L403-L422)
assumes the display dropped older pictures when it returns a newer one. The test inspects
that queue without passing it to the decoder. The PC model held every
omitted slot until its own delayed callback arrived.

These counts describe synthetic cases. They give no frequency estimate
for the N3. A real driver could guarantee that older frames are retired
in order. We have no such guarantee for 0600.

### Can we limit the display to one outstanding picture?

**One slot prevents the receiver from reclaiming an older picture on a
newer callback. It still permits a stall and a stale return after address
reuse.** Only the PC tests change the queue limit. The launcher still
uses three slots for supported firmware and refuses 0600.

In the [threaded loopback](../tests/test_linux_n3_watchdog.py), we withheld
the first callback while FFmpeg decoded four more pictures. The bundled
receiver kept picture five waiting and skipped pictures two through four.
When we returned picture one, the worker submitted picture five without
another input packet. Both checksums matched independent NV12 decodes.
With no return, only picture one reached the simulated display. The
watchdog reported a callback timeout and restarted the simulated service.
Both outcomes passed with x264 and NVENC. We also replayed the first five
pictures from each of the three keyframes in the saved Liftoff clip.
All six local replays passed.

The ownership test also models a display that holds each picture until
it accepts a replacement. With one slot the first picture stayed held
until timeout. With two or three slots all six pictures advanced, but
the last still needed a separate release at stop. We do not know whether
0600 requires a replacement or when its last hardware read finishes.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py::test_receiver_frame_ownership
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'watchdog_h264 and one-slot'
```

### Duplicate callbacks after buffer reuse

At all three queue limits, both handlers accepted a stale callback after
the decoder reused the same descriptor address. A second model keeps the eight decoder buffers and
gives each display submission its own copy of the 816-byte descriptor.
Only the descriptor is copied. The simulated display returns that copy's
address and the worker returns the original buffer to the decoder. Both
descriptors still point to the [same pixels](#can-a-late-reader-see-the-next-picture).

The [ownership test](../tests/n3_receiver_ownership.c) ran 18,000 submissions
at each limit, completing each group in reverse order. It replayed the
first and previous callbacks for each reused buffer and tried the decoder
address itself. None released the current picture. The 816-byte descriptors
use 14,688,000 bytes. Including the pending events and alignment, the PC
pool uses 14,832,000 bytes for five minutes at 60 fps. Submission 18,001
was rejected before display. The model never wraps or recycles a display
descriptor within that session.

There is also a gap between reserving a slot with the decoder address
and binding the display copy. A simulated callback carrying the decoder
address in that gap queued an early return. The PC handler now rejects
decoder addresses throughout a session that uses copied descriptors.
The ownership test injects this callback on every submission, including
the rejected one. The threaded test also delivers the old copy and the
decoder address together before binding picture nine.

In the [threaded tests](../tests/test_linux_n3_watchdog.py), picture nine
reused picture one's buffer. With x264 and NVENC the stale callback was
ignored. All ten pictures completed when the genuine callback followed.
When it was withheld, picture ten still completed and the watchdog timed
out picture nine. Both paths restored the simulated service.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_video.py tests/test_linux_n3_watchdog.py -k 'receiver_frame_ownership or stale'
```

### Can a late reader see the next picture?

**Yes in the PC simulation, even when every stale callback is ignored.**
The [reader](../tests/n3_receiver_stream.h) follows picture one's memory
handle, saves a private copy and reads the brightness plane (Y). It pauses
while the normal callback returns slot 0 and the decoder writes picture
nine there. Only then does the reader read the color plane (UV) and send
a duplicate callback. Semaphores keep the reads and writes separate.

With x264 and NVENC, an [independent FFmpeg decode](../tests/test_linux_n3_watchdog.py)
confirmed both results by Adler-32. The shared read combined picture one's
Y with picture nine's UV. The private copy preserved all of picture one.
Withholding the real callback for picture nine still caused a watchdog
timeout. The late reader could not complete it.

We repeated the comparison locally with ten consecutive pictures starting
at each keyframe of the [Liftoff clip](#can-album-index-a-pc-generated-mp4)
(0, 120 and 240). All six runs matched the expected pixels and completion
order, with and without picture nine's real callback. The recording stays
outside the test suite.

The test deliberately permits a read after a return. Whether the 0600
driver does this is unknown. Retaining one 3,317,760-byte copy protects
that picture only. Reusing a pool of such copies would still require
evidence that each reader has finished. The bundled receiver is unchanged.

### When can the simulator return a buffer?

The [PC completion handler](../tests/n3_receiver_completion.h) now tracks
three events for each copied descriptor under the same lock. The display
must accept the submission, return that exact descriptor and finish any
registered pixel read. Each event clears one bit. Duplicates cannot clear
another event's bit. Only the last event releases the slot and queues one
decoder return. The test registers at most one pixel reader per submission
and confirms its exit by joining the thread.

The [ownership test](../tests/n3_receiver_ownership.c) covers all six event
orders. If submission fails after the reader finishes, the handler removes
the slot and leaves the single return to the pinned error path. Both orders
of reader completion and an early callback passed. A separate local stress
run raced duplicate callbacks against 9,000 accepted and 9,000 rejected
submissions. Each queued exactly one return. A repeat under ThreadSanitizer
reported no races.

| Loopback test with x264 and NVENC | Result |
|---|---|
| Picture nine needs slot 0 while picture one's reader is paused | Seven other pictures completed. Slot 0 stayed unavailable until the reader finished. Its checksum matched picture one and all ten pictures completed. |
| A reader holds picture three during plane release | Slots 3 and 1 returned first. Slot 2 returned only after the reader finished with the expected picture. The session guard allowed a retry. |
| The reader stays blocked during shutdown | Slot 2 stayed held. The 80 ms test deadline expired, the receiver exited with code 4 and the guard refused a retry. |
| Submission fails after duplicate callbacks while the reader is active | The receiver exited with code 4 before returning any buffer. The guard refused a retry. |

We also replayed the four cases and both unguarded controls from all
three keyframes of the local Liftoff recording. All 18 runs matched the
expected completion order and exit behavior. Independent FFmpeg decodes
confirmed the pixels in the cases where the reader finished.

The simulator knows when its reader exits. **No equivalent signal has
been verified for the 0600 display driver.** The [library's close result](#does-display-close-wait-for-callbacks)
cannot provide that guarantee. This change is confined to PC tests.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_video.py tests/test_linux_n3_watchdog.py -k 'receiver_frame_ownership or guarded or stale'
```

### Descriptor identity through the 0600 display library

**Partially confirmed.** The user-space library passes the descriptor
address to the driver and passes each address the driver returns to the
registered callback. Whether the driver accepts a copied descriptor and
returns the original address remains open. The copy still references the
same pixel memory.

Static checks used the [verified 0600 cache](#verified-0600-assistant-cache)
and the [pinned HAL digest](../tests/test_linux_n3_hal.py). Addresses below
are ELF virtual addresses before Ghidra's 0x100000 rebase.

| Path | Observed in `libduml_hal.so` |
|---|---|
| Dispatch | The public release, push and callback registration functions at 0x64840, 0x648d0 and 0x64900 use table offsets 0xa0, 0xb8 and 0xc0. `platform_disp_hal_class_get` at 0xc8fd0 populates them with `display_release_plane`, `display_push_frame` and `display_register_frame_cycle_callback`. |
| Submission | At 0xc3cd4 the descriptor becomes the fourth argument of `ioctl_disp_vop_push_frame`. The helper reads the memory handle at descriptor offset 0x20 and stores the descriptor pointer itself at request offset 0x90 (0xcc1cc) before calling the driver at 0xcc344. |
| Normal completion | `ioctl_disp_vop_pop_frame` checks the returned count at 0xcc478 and copies the 56-byte result at 0xcc4e0. The dispatch loop loads each address into the callback's third argument at 0xc1d84 and calls at 0xc1d94. |
| Plane release | `ioctl_disp_vop_release_plane` checks the count at 0xccb60 and copies the same layout at 0xccbc4. On success, the release loop loads each address at 0xc3be4 and calls at 0xc3bf4. A failure after the copy at 0xccc84 can propagate through 0xc3a68 and skip callback delivery. |

Both paths accept up to six addresses starting eight bytes into the
result. Before dispatch, both read the memory handle at offset 0x20 of
**every** returned descriptor (0xcc53c–0xcc548 and 0xccc18–0xccc24).
Consequently even an ignored duplicate needs a valid descriptor and
handle during that read. Filtering stale callbacks alone cannot make
early deallocation safe. Callback order, uniqueness and the last possible
driver access remain unknown.

**Kernel interface cross-check.** The [archive test](../tests/test_linux_n3_archive.py)
reads the header archive embedded in the pinned 0600 `lib/modules/kheaders.ko`.
The 64-bit layout in `include/uapi/dji/display/dji_framebuffer_base.h` puts
`user_ctx` at byte 120 of `dji_frame_buffer_info`, after four plane records
and the pixel format. The union in `include/uapi/video/dji_display.h` begins
at byte 24. Their sum matches the observed pointer store at byte 144.
The same header declares `dji_display_recycle_group` with an integer count
and six pointers, matching the 56-byte layout in the PC model.

**Six is the capacity of one return list.** The [archive check](../tests/test_linux_n3_archive.py)
also found a separate integer named `plane_intout_queue_size` at byte 576
in the kernel's per-plane state, immediately after the queue pointer.
The HDMI module's debug information places the repeat, drop and delay
counters at bytes 592, 596 and 604. The declarations give no runtime
queue depth or rule for returning a dropped frame. The receiver's limit
of three outstanding frames is a separate PC setting. A full list can
still omit a held frame in the [shutdown simulation](#shutdown-with-outstanding-frames).

The headers declare a place for the pointer in each direction.
`include/video/dji_dss.h` declares the push and pop operations without
showing how the driver fills the return array. A search of the 54
hash-verified system modules found no defined function names containing
`vop`, `display`, `disp_`, `push_frame`, `pop_frame` or `release_plane`.

REA/Ghidra evidence for the public functions, table and call paths,
respectively, was recorded as
`ev_cf84eb73fe26526e580cff0b9795a41f8c1edac0963f27da8e1556d2209ef3bd`,
`ev_589e26866961ecf2bb45beb8d81784873b555c33c5e3d6ba8e732ea0a490fabf`
and `ev_41ec77eb616ec57e77d9d75e36568b8f24c7a563f0a29454bc8f4c0a2f141ad8`.
The argument and offset checks also used AArch64 disassembly. No firmware
code ran on the PC or the N3.

### Does display close wait for callbacks?

**The 0600 library attempts to join the return thread on final close.**
It can also report success without doing that work. A successful close
cannot confirm that every frame was returned.

| Path | Static observation in the verified 0600 files, using ELF addresses |
|---|---|
| Open and normal returns | `display_open` sets the worker entry to 0xc18f0, clears the stop flag at offset 0x1068 and creates a task at 0xc183c with handle slot 0x1030. The worker reads that flag at 0xc1930 and 0xc19e4. It can finish a pass over nine planes before checking again. |
| Explicit release | `display_release_plane` passes a result buffer at 0xc3a48. Its callback at 0xc3bf4 runs between locking the display mutex at 0xc3a28 and unlocking at 0xc3c68. A callback must avoid re-entering operations that take this lock. |
| Close with another reference | The reference decrement at 0xc0f8c can branch to 0xc1304, unlock and return zero without stopping the worker. |
| Close with plane 4 still acquired | The fallback passes a null result pointer at 0xc104c. The release helper rejects it at 0xcca38 and returns −1001 at 0xccb28–0xccb5c. Close proceeds without checking the result. This path supplies no release callbacks. |
| Final close with a worker | At 0xc13d4–0xc13e8 the library sets the stop flag, calls `duss_osal_task_join` and frees the task without checking the join result. The task library calls `pthread_join` at 0xfe38. Close also ignores the driver close result at 0xc13fc. |

The [archive and index checks](../tests/test_linux_n3_hal.py) cross-check
the exported display and device functions. The 0600 and 0900 indexes agree on
their addresses, sizes and normalized signatures. Both inventories give
the same full SHA-256 for `libduml_osal.so`. The internal worker is outside
that set. These comparisons cannot establish kernel behavior
or identical display timing across releases.

The [shutdown simulation](#shutdown-with-outstanding-frames) keeps explicit
plane release, frame accounting and reader completion separate. The
physical driver may still hold memory after a user-space join.

REA records for close, explicit release, the worker and the task join
respectively are `ev_e7b36f1f362ee2cf2f7223c869d49139418b6e9568ea9e8dee7c5e8f0cd663e2`,
`ev_056afede72cff18711863cbf2caaf04161727a4958d1330900fb72302ff7f623`,
`ev_e5f256440375c17ae86e24a4abf46b4b9691bcf4ed90b67a059b5568691c5da2`
and `ev_b926325f0c53d0a9f78e81ea7bcf65ac395d9f39c508c37fc67fa3efa8ded98d`.
The null argument and error path were checked in AArch64 disassembly.

### Can closing the device confirm the last frame was released?

**No independent confirmation reaches the caller through this path.**
The [0600 headers](../tests/n3_display_layout.c) distinguish plane release
(`0xc4204461`), controller close (`0xc4204411`) and device close
(`0xc4204401`). The last request takes a zeroed block. The HAL reads
the ioctl status and never inspects the returned block for frame identities.

| 0600 path in `libduml_hal.so` | What a zero result can mean |
|---|---|
| `duss_hal_display_device_close` at `0xbcf70` | Another reference can skip close at `0xbcfc8`. On the final shared reference the wrapper calls generic close and unregister without checking either result. It sets the return value to zero at `0xbcfec`. |
| `duss_hal_device_close` at `0x6a010` | The generic device has its own reference count. With more than one reference it only decrements the count. On the last open reference it can propagate the registered destructor's error. |
| `display_destroy` at `0xc0de0` | The destructor registered by `platform_disp_hal_dev_get` ignores all four controller close results. It returns the result of `ioctl_disp_close` at `0xc0e78`. That helper reports −1001 on ioctl failure and ignores descriptor close errors on success. |

The 0600 stock engine's only direct calls to generic device close are
at `0x4548` and `0x505c` during open failure cleanup. Neither checks
the result. Its [normal close](#does-the-stock-display-engine-confirm-frame-release)
changed size on 0900 despite matching HAL signatures. The
[archive checks](../tests/test_linux_n3_archive.py) found declarations
for `disp_dev_deinit` and `disp_vop_deinit` only in `dji_dss.h` and no
literal names in the system or vendor images. Whether the built-in
driver waits for the last read remains unknown. Keep
[retry blocked](#can-explicit-plane-release-and-close-confirm-shutdown)
when device close is the only evidence.

REA records for the wrapper, destructor, registration and engine call sites
are `ev_ecac06366f3ee8c4ef7f7b5a8bd48b8ea2606b89d10c6ed1073b70a21078c4aa`,
`ev_2dedd5d6ba6b0d1da4a0ac0f960175a51085ada024fa6e6e627fb7a157e81bb5`,
`ev_af322df65b041eb2ac42a0924302e2206d59216a748da64bd1b1cef0b31043ea`
and `ev_95a2044d54f777d44355c84ef0e27e39d842a68a0993294e3c699e5372f2c80f`.

### Can a display signal confirm the last hardware read?

**No such guarantee was found in the 0600 interfaces examined.** The
display worker at 0xc18f0 waits for refresh, checks which frames are
visible, then collects returned frame addresses in a separate pass.
Only the last pass supplies normal frame returns. Keep the copy and its
memory handle valid until the [reader has finished](#dedicated-last-frame-buffer)
and release is independently confirmed in the PC model.

| Signal in the 0600 HAL | What the caller can observe |
|---|---|
| `wait_sync_signal` | At 0xc421c the wait uses the display output ID. The helper calls `GET_VSYNC` at 0xcbc30 without a frame address or index. Success identifies no particular frame. |
| Vsync callback | After the wait at 0xc1a7c the worker clears an 816-byte stack buffer and calls `PEEK_DISPLAYING_FRAME` at 0xc1bc0 for an enabled plane with a callback. The callback at 0xc1b78 receives the temporary snapshot or null on failure. |
| Frame return callback | The separate `POP_FRAME` call at 0xc1c50 supplies the [recycle group](#descriptor-identity-through-the-0600-display-library). Explicit plane release has its own return path. A snapshot cannot substitute for either. |
| `set_frame_cycle` | Mode 1 sets the worker stop flag and attempts a join at 0xc1f8c. The code ignores the join result and frees the task. This controls the worker without establishing when the display stops reading pixels. |

The snapshot can match the submitted frame index. The push reads it at
descriptor offset 0xb4 (0xcc12c) and the peek writes it at the same
offset (0xcbe10). The [ownership test](../tests/n3_receiver_ownership.c)
deliberately sends that matching snapshot and a null peek result to the
return handler. Neither recycles the held buffer or extends its deadline.

**Both callbacks share a context pointer per plane.** Registration stores
different functions at offsets 0x1d0 and 0x1d8 but both write the context
at 0x1e0 (0xc3fd8 and 0xc4118). The stock live sink passes the same object
in both calls at 0x16b38 and 0x16ba0. Registering a second context for
monitoring would replace the first one.

**Six consecutive wrappers lack targets at the end of the display table.**
`duss_hal_attach_disp` clears 0x2a0 bytes, calls `platform_disp_hal_class_get`
and copies the table at 0xbccfc, 0xbcd04 and 0xbcdb0. The last populated
slot is 0x268. The public epoll wait, plane peek, plane pop, dsync init,
dsync deinit and dsync push wrappers read slots 0x270 through 0x298 and
return −1009 for a null slot. This explains why imports in `test_disp`
alone cannot establish support. The worker calls internal helpers directly.
The [plane-enable wrapper](#can-a-built-in-pattern-release-the-last-frame)
also has an empty slot earlier in the table.

The [0600 header check](../tests/test_linux_n3_archive.py) distinguishes
the refresh, peek, pop and release commands. The declared VOP events cover
port enable and disable, the start of frame submission and plane acquisition.
The internal `check_frame` declaration has no implementation in these
headers. None of these declarations specifies a final memory read.

Static AArch64 checks used the [pinned cache](#verified-0600-assistant-cache).
REA records for the table, worker and registrations are
`ev_00d794a90dd58771539c3c1a9ff7c649256fc9d12f328e7a61a7217143d83a33`,
`ev_1243a6eff35b7c837c8ca40d938ae22b03fa98070f1e51c7c07433a7c367f712`
and `ev_24d19608e2eae1948b4ab88557f4ae79a9d55ec89342c0d452884138d7d3f149`.

### Does 0600 signal a dropped or repeated frame separately?

**We found no independent per-frame release signal in these interfaces.**
The [0600 header checks](../tests/test_linux_n3_archive.py) and
[HAL checks](../tests/test_linux_n3_hal.py) distinguish the following
from the [frame-return callback](#descriptor-identity-through-the-0600-display-library).

| Candidate | Evidence from the verified 0600 cache |
|---|---|
| `DJI_DISP_TC_DROP_FRAME` | This flag belongs to timecode metadata alongside hours, minutes, seconds and frame number. The [layout check](../tests/n3_display_layout.c) puts the flags at request offset `0x2a`. The setter copies metadata there at `0xcaf3c`, calls `DISP_VOP_SET_MD` at `0xcaf44` and checks the status. It supplies no returned frame address. |
| `display_register_event_handler` | The HAL stores a handler and context at offsets `0x11b0` and `0x11b8` and creates the task at `0xc67a0`. That task reads HDMI hot-plug state and display identification data from `/proc/hdmi_tx/hpd` and `/proc/hdmi_tx/edid`. The calls at `0xc6b04` and `0xc6bf4` report HDMI disconnect and connect. The separate kernel VOP event enum lists port changes, start of submission and plane acquisition. |
| `DISP_VOP_SET_QSYNC` | Its payload has only `vfp` and `enable`. The HAL wrapper at `0x64710` checks slot `0x40` and returns −1009 when empty. The class initializer writes adjacent slots `0x38` and `0x48` and leaves `0x40` clear. |
| `check_frame` | The internal hook takes the output, plane ID and a Boolean named `clear`. Its declaration supplies no descriptor or return list. We lack the implementation and the meaning of its integer result. |

Repeat and drop counters belong to [per-plane state](#can-a-read-done-interrupt-identify-the-last-use-of-a-buffer).
The [omitted-frame comparison](#what-if-a-return-list-omits-an-older-picture)
therefore keeps each picture outstanding until its own return. No firmware
code ran. REA record `ev_3780bdd1d186e60fff5fca3915820f4128f94e3c9b09986a83e6113aed90a022`.

### Can the ION memory callback confirm frame release?

**No.** The 0600 code gives us a notification about a shared allocation.
It gives no guarantee that the display has finished reading a particular
picture. Keep the buffer and descriptor alive even if this callback fires.

The [0600 cache](#verified-0600-assistant-cache) shows three distinct
values in the display path. Addresses below are ELF addresses.

| Value | How DJI uses it |
|---|---|
| Shared file descriptor | The allocator at `0x76f90` calls `ion_share` to populate handle offset `+0x3c`. The callback worker watches this descriptor. |
| ION token | `ion_custom_export_share_handle` populates `+0x40`. The share routine at `0x78120` copies this value. Display push stores it in `ion_handle` at request offset `+0x98`. |
| Frame descriptor address | Display push stores this separately in `user_ctx` at request offset `+0x90`. The memory callback receives only its registered context. |

`duss_hal_attach_ion_mem` at `0x76b20` connects the public wrappers to
the following routines in `libduml_hal.so`.

1. Registration at `0x78950` stores one callback and context per handle
   and adds the file descriptor to epoll with mask `0x2000`. The
   [0600 kernel headers](../tests/test_linux_n3_archive.py) identify
   that bit as `EPOLLRDHUP`. The headers do not say when DJI's ION
   driver sets it. A one-second poll timeout just repeats the wait.
2. On that bit, the worker at `0x79d10` locks the handle, rechecks the
   callback and calls it at `0x79dfc` with the lock held. It still needs
   the handle to remove the watch and clear the callback and context.
   Freeing or unregistering that handle inside the callback would try
   to take the same lock.
3. Normal free at `0x77380` calls unregister at `0x78c00` before cleanup.
   It can continue to cleanup even if removing the watch fails. This path
   shows no worker join. Cache synchronization at `0x785b0` also supplies
   no evidence of a wait for display completion.

In `libduml_frwk.so`, the shared-memory receive routine
`duss_dsh_mb_recv_process` can register a caller's callback at
`0x1ee6b4` or a fallback at `0x1ee720`. The fallback at `0x1ee210`
interprets the event as the sender freeing a shared handle, marks the
entry eligible for cleanup and frees its own context. Neither stock
display sink imports the registration function directly.

The [ELF and index checks](../tests/test_linux_n3_hal.py) cover 17 memory
exports alongside the display and device exports. Of 587 binaries in each of the
0600 and 0900 indexes, only the framework has a 16-byte registration stub.
The 0600 ELF confirms that import. The indexes do not establish how the
private worker behaves on 0900 or when either kernel finishes a DMA read.

REA records for ION, HAL dispatch, memory routines and worker are
`ev_e232360000104aa01a175a492d17872b89298685994344c8ee2aa7b700b28d58`,
`ev_d908e9d09e1c0ae78e2d7a6806e4b91479db9286fd7998ab21cc56d1640fac4c`,
`ev_e938c326603802a15ed1032f9fbb88e1ee3d47f136fad2bb40dd09652b8e5822`
and `ev_f099a8e205237fdd89e0edb63b4cebeb4a0187b4f3b3ce78e9adb4424008b293`.
The framework receive path and fallback are
`ev_73c7293486d946d518b39cb9fc43a9dbb4cd7f27ac76b404038f3dd59019edd8`
and `ev_28d84ac9a99e3a7e7955e9d8059193b79927b4b9f85551593c52665e23064673`.

### Can another process hold the same allocation?

The 0600 HAL exposes two import paths. The [archive checks](../tests/test_linux_n3_archive.py)
also find DMA-BUF file reference operations in the kernel headers.
The lifetime of the display's ION token after a receiver crash remains unknown.

* `duss_hal_mem_import` dispatches through slot `0x68` to `0x781c0`.
  One branch obtains an fd from a share token before calling `ion_import`.
* `duss_hal_mem_import_fd` dispatches through slot `0x70` to `0x78400`.
  The store at `0x78444` saves the supplied fd at handle offset `0x3c`
  without duplicating it. The cleanup helper at `0x79b00` can close that
  fd when the ION handle is nonzero. An owner would need its own reference.

Only `libdcam_base.so` has a 16-byte fd-import stub in the two
[587-binary indexes](../tests/test_linux_n3_hal.py). Its file hash and
both HAL wrapper signatures match across 0600 and 0900. This does not
show that VIDEO0 imports the same way or that a second fd protects
the original descriptor address in a process that has exited.

REA import and cleanup records are
`ev_afcdd63dac931398382b3d3662135fc74d689daf00d08e1c7c26727ceb928339`
and `ev_a6df7e9a9d5d507ac4a0b4141f10aae9adf8a2b42fd09400ba95719fad37b082`.

### Does the camera library keep a second owner alive?

**No second owner was identified.** The [camera library checks](../tests/test_linux_n3_hal.py)
match the complete file hash and all 1,935 indexed function records for
`libdcam_base.so` across 0600 and 0900. The 0600 archive contains a
wrapper for importing a file descriptor. Its presence alone cannot show
that a stock process calls it or retains an independent reference.

| Path in the 0600 library | Static evidence at ELF addresses |
|---|---|
| Import | `vmem_import_fd_dbg` at `0xc0fd0` passes the supplied fd directly to `duss_hal_mem_import_fd` at `0xc1000`. A zero fd or a failed import reaches `abort` or `exit(1)` at `0xc12b4` or `0xc12bc`. |
| Copy | `frame_buffer_cp` frees the destination's previous allocation at `0x7e1cc`, allocates another at `0x7e2cc`, maps both buffers and copies pixels at `0x7e728` between two memory sync calls. This gives the copy its own storage. |
| Free | `frame_buffer_free_vmem` passes the handle at offset `0x20` to `vmem_free_dbg` at `0x7b1b4` and clears the field on success. The latter calls HAL free at `0xbfcbc` and increments a statistics counter. No display completion check was found. |
| Shutdown | `vmem_uninit` reports allocation statistics, then calls memory device stop and close at `0xc09e4` and `0xc09f8`. These calls carry no picture identity. |

The only two references REA found to the import wrapper are in unwind
metadata. No direct branch targets it in the camera code. Both literal
occurrences of its name in the [0600 system image](../tests/test_linux_n3_archive.py)
are in this library. The vendor image has none. Neither index shows a
caller stub. The library's `recvmsg` at `0x17f810` belongs to a netlink
task with no control buffer for file descriptors. Indirect calls remain
possible.

Keep the [independent owner](#keeping-a-picture-after-receiver-death) in
the PC test. The camera copy cannot protect the original pixels or
descriptor after receiver loss, and the import wrapper's failure path
can terminate its caller.

REA records for ownership, references, copy and receive respectively are
`ev_251feca20c22511ae3ed46dd6802b0309da25687b405c6fa04fb48d677f558a3`,
`ev_5199cf7a16781f167c6b041e246c558e604b8b9b39df111a5c93344de5686c25`,
`ev_95333bd4829d5a74307fea01066d65b2ec74af496b44edc88628130705381a99`
and `ev_60a861bf2340a85ad42188a3a21c63466139db33a8ea6322c2a8809eb02de904`.

### Can stock shared memory protect the last picture after a crash?

**Keep the [independent owner](#keeping-a-picture-after-receiver-death).**
Two 0600 paths can import an allocation. Neither establishes how long
VIDEO0 needs the original pixels or the submitting process's descriptor.
There is no evidence that the direct display path uses either mechanism.

**Media service (MDC).** In `libmdcbuffer.so`, the ION parcel writer and
reader at `0x21090` and `0x21160` exchange a 64-bit token. The reader
constructs an `IonBuffer` at `0x1a980` which imports a local HAL handle.
The destructor at `0x1ad10` checks ownership before unmapping and freeing.
`detach` at `0x1b9d0` transfers the handle out and clears ownership.

In `libmdcserver.so`, `Receiver::onReceived` at `0x23440` stores a shared
reference by buffer list ID. Normal release at `0x236a0` erases one ID.
The Binder death handlers for sender and receiver at `0x1d000` and
`0x1fcb0` dispatch to their disconnect methods via slots `+0x38` and
`+0x30` respectively. The sender leaves the channel. The attached
receiver's disconnect at `0x23720` removes it from the channel and clears
its entire reference map under a mutex. Other references may survive.
The sender listener in `libmdcclient.so` at `0x14fb0` simply returns.
None of these events confirms display completion.

**Framework data sharing.** In `libduml_frwk.so`, the receive path
imports a new token at `0x1ef4e8`. Successful registration of the fallback
marks the entry fixed. The [free callback](#can-the-ion-memory-callback-confirm-frame-release)
clears that flag. The monitor calls `dsh_channel_remote_shmhandle_clear`
at `0x1f34dc`. It scans 256 slots and attempts to free an occupied entry
only when it is unfixed, its stored timestamp is more than 300,000 µs old
and the node list has no matching token. It clears the entry even if HAL
free fails. **Do not use 300 ms as a delay before reusing a frame.**
The comparison measures entry age and gives no time guarantee after a
sender exits.

The [0600 and 0900 function indexes](../tests/test_linux_n3_hal.py) match
on both server death handlers, receiver disconnect and single-ID release.
The ION import constructor, destructor, framework fallback, add and clear
routines have equal sizes but different signatures. The indexes alone
cannot tell us whether those differences change behavior on 0900.

REA records for ION ownership, parcel transfer, Binder death, dispatch,
receiver cleanup and framework monitoring are
`ev_f3e863108ff4fd21dd35252ecec42c7b9883485c0a137ccac6136e355709ec14`,
`ev_6cb767ef807debf5fe229574a57a88d5fb37db87ec00c8515afade78f9897a5d`,
`ev_6c5229ef3f04e4a8c7349438dff8167f14f9692ab9657b4d964fdd5383e040d3`,
`ev_e062e807828ba1953b48bbb8fb89516e1093b2dbc9cf18b32de09b986eef6b90`,
`ev_2a212fc615edf78440dda4ff584b3169953d0534dcc529ceed282c04050d494d`,
`ev_3aade0a12ec5caae93a5a71c104f48ee5471efe3abc96a6363dae3270e966138`,
`ev_47374aae9ed8f5bef64adfbcde6f81a87a1602f00e4347ff80ce639e3f451162`.

### Does 0600 expose a display fence?

**No verified completion signal emerged from the stock display path.**
A fence would let the receiver wait until the display finishes reading
the submitted picture. The kernel supports fences, but we still need
evidence that this display driver creates and signals one for that read.

The [0600 archive test](../tests/test_linux_n3_archive.py) confirms
`DMA_SHARED_BUFFER`, `SYNC_FILE`, `ION` and `ION_EAGLE` in the kernel
configuration. The internal headers declare a DMA-BUF reservation object,
poll callbacks and `dma_resv_add_shared_fence`. The userspace headers
declare `DMA_BUF_IOCTL_SYNC` and sync-file query and merge operations.
They omit `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` and `DMA_BUF_IOCTL_IMPORT_SYNC_FILE`.
These declarations alone cannot tell us whether polling a particular
buffer covers display activity.

The [layout check](../tests/n3_display_layout.c) compiles the pinned
headers with `cc -fsyntax-only` on 64-bit Linux. The request size
(`0x420`) and push command (`0xc4204462`) match the 0600 AArch64 code.
`ioctl_disp_vop_push_frame` clears the request at `0xcbef4`, writes
`user_ctx` at offset `0x90` and `ion_handle` at `0x98`, and leaves
`frame_buffer.fd` at `0xa8` zero. After the ioctl at `0xcc344`, the
success path can recycle image-quality data starting at `0xb0`. It
returns without reading the frame fd. The field name cannot establish
that it carries a release fence.

| Other possible signal | What the 0600 code does |
|---|---|
| Buffer fd | `duss_hal_mem_get_fd` dispatches to `0x77770`, which copies the existing fd from handle offset `0x3c`. There is no per-picture identifier in this operation. |
| Memory sync | `ion_custom_sync` calls ioctl `0xc0104906` at `0x76534`. The legacy `ion_sync_fd` path uses `0xc0084907` at `0x28e4`. Both return status. Neither establishes a display wait. |
| Display event poll | At `0xc6cd8` the event task polls the cancellation fd. Unregister writes to that same fd to stop the task. |
| ION DMA callback | A DMA channel request at `0x78d00` starts the worker at `0x79ff0`. It polls a message socket at `0x7a17c` for separately submitted transfers. The display push path does not request that channel. |

The [library checks](../tests/test_linux_n3_hal.py) find no direct
imports of these fd lookups, DMA channel routines, polling or sync-file
waits in `libdisp_eng.so`, `libOmxDispSink.so` or `libOmxLiveDispSink.so`.
Both firmware indexes do show fd lookup stubs in `test_hal_mem` and
`lib_hal_dji_gdc.so`. Neither index covers the built-in display driver's
implementation. **Keep buffer reuse blocked** until the driver or a
matching contract ties completion to the last read, including on stop.

REA records for libion, HAL submission, polling and DMA channels are
`ev_8fa1c89c414faa459c1138a0945f66b29d50ca620023087e50701a8940f2cd2e`,
`ev_0665de60f169074a9b396e63174c5a3d08c5d897cd49c37f4fd82e8b74e99a99`,
`ev_dd5978b3c9a182b7599a1d16ec3c275278fe9a2d9fcd359e70ad95ac942d652a`
and `ev_7ad6a408c49712dfa9d03f150641ff7a190cda77fb7a428afd7f176a0d07babf`.

### Does the stock display engine confirm frame release?

**Keep the existing release checks.** The 0600 compositor gives us a
second example of DJI software expecting the original descriptor address
back. Its display engine can report success after a failed plane release.
Switching to this wrapper would hide a failure the PC model checks for.

The [archive checks](../tests/test_linux_n3_hal.py) verify the five
libraries and their direct imports. The following call sites come from
static inspection of the [0600 cache](#verified-0600-assistant-cache).
All addresses are relative to the ELF image.

| Path | Observed behavior |
|---|---|
| Submit in `libdisp_eng.so` | `displayFrameWithVsync` waits at `0x5c9c` **before** it locks the mutex and submits at `0x5d20`. A failed wait can log and continue. The ordinary and mirror paths pass the caller's descriptor to HAL push at `0x56b8` or `0x576c`. |
| Return in `liblw_compositor.so` | The LCDC callback forwards its third argument to a client callback at `0xd3e0` or the buffer queue at `0xd3f0`. The C2D callback passes it to the queue at `0x12c08`. The display threads also return a rejected submission directly at `0xddfc` and `0x13bec`. A queue return alone cannot tell us a picture was displayed. |
| Reuse in `libbufferque.so` | For queue-owned buffers, `releaseBuffer` calls `getBufferIndex` at `0x5654`. It rejects an unknown address. On a match it puts the pointer back on the list and signals the queue. Another mode bypasses this lookup. |
| Free in `libdfb_utils.so` and `libduml_fb.so` | `dfb_free_buffer` passes the handle slot at descriptor offset `0x20` to `fb_mem_free` at `0x3128`. Unmap at `0x7438` must succeed before free at `0x749c`. Success clears the slot at `0x74fc`. Neither helper checks display completion. |

The queue compares ten possible addresses at `0x4120`, starting at queue
offset `0x98` with stride `0x378`. The corresponding index starts at
`0x3c8`, exactly 816 bytes after the descriptor starts. This agrees with
the [receiver's descriptor size](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L93).
The comparison distinguishes addresses, but a late callback for an old
submission can still match a reused address in the
[PC simulation](#duplicate-callbacks-after-buffer-reuse).

**Shutdown has a separate failure case.** In `libdisp_eng.so`,
`releasePlane` calls the HAL at `0x51fc` and clears the acquired flag
on success. The normal close path calls `releasePlane` at `0x50dc` when
configured, ignores its result and can return zero at `0x5114`.
The destructor calls the same close routine. The direct HAL display-close
calls at `0x453c` and `0x5050` are in the open routines' cleanup paths.
The engine's only direct framebuffer-library import is `fb_disp_get_timing`.
There is no evidence here of a wait for the last hardware read.

The [firmware comparison](../tests/test_linux_n3_hal.py) found identical
queue and allocation-helper files. The compositor and framebuffer library
match by indexed functions despite different file hashes. The display
engine's close method grew from 300 to 316 bytes and its destructor from
36 to 48 bytes. The indexes cannot tell us whether 0900 handles release
errors differently.

REA records for the engine, compositor, queue, allocation helper and
framebuffer library are
`ev_cb4d13b9cc87e82b312256b1f327e1e35dd027b370cd307b2d52523fc16146da`,
`ev_efb129843881868d7aa6eb72093a01e22207f4dc393aaf1c7f7597bc3934670b`,
`ev_e5371bb31023b388952defaebad0e5b7b196db6cf59e1db2e5b3cd43b577ca97`,
`ev_b71ffda90a92a8a2a3a8b5d0d2b2c6c4a8a6b35ae4644f077da21e7507a9fc08`
and `ev_01a02191c5d3c7f3553232fca063bd6ac3b405d672ce776a4ed21776b2a71ba2`.

### Can the stock compositor own a copy of each frame?

**Keep live output disabled.** The 0600 compositor can allocate separate
output buffers, but its client queues the caller's descriptor address.
Neither submitting a frame nor queuing an output proves that a copy took
place. These are static observations from build 24631. Addresses below
are relative to each ELF image.

The stock GUI library references `/system/etc/gui/zv90x_gui_disp.json`.
That file selects LCDC, GRAP0 and 1920×1080 ARGB for both input and
display. The [receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c)
produces NV12 for VIDEO0. The GUI configuration alone cannot tell us
which path is active at runtime.

| Step | What happens on 0600 |
|---|---|
| GUI submission | In `libewplatform_unity.so`, `ds_send_gfx_buffer` checks the address against the free queue at `0x12b48`, removes the matching frame, synchronizes memory and calls `pushFrame` at `0x12b8c`. The callback registered at `0x19cac` looks up one of two descriptors at agent offsets `0x1a0` and `0x4e8`, requeues the context and signals an event. `EwBspDisplayWaitForCompletion` at `0x23b60` immediately returns. |
| Client handoff | The compositor sender in `libewbsp_gfx_sender.so` branches at `0xb594` to `compositor_client_push_frame` in `liblw_compositor_wrapper.so`. The wrapper calls `pushBuffer` at `0x4454`. In `liblw_compositor.so`, `pushBack` stores the original pointer in a 24-byte list node at `0x1121c`. The caller sets the result register to zero at `0x10d64` even if the peer is stopping and the push failed. |
| LCDC | The constructor at `0xcef0` selects direct submission for matching formats with configuration field `+0x34` equal to `0x100`. The conversion branch maps both buffers and calls RGBA-to-RGB conversion routines. Equal formats in that branch skip conversion at `0xdad8`. Neither branch guarantees an NV12 copy. |
| C2D | `ComposerC2D` allocates an output queue at construction. It dequeues a destination at `0x133b4`, passes it to `transferOperations` at `0x134a4`, then releases it on error or queues it on zero. The LCD display thread acquires the queued output at `0x13a38` and submits it at `0x13bdc`. |

**One input can produce a successful no-op.** With one parcel at z-order
0 or 1, no second parcel and no scale, crop, flip or rotation flags,
the first handler is `ScaleHandler::process` (virtual dispatch at
`0x13860`, relocation at `0x176b8`). The zero-flags branch at `0x14558`
sets the result to zero. The first input is present, so `0x1458c` jumps
to the return path without drawing. The destination can then be queued
at `0x134c4` with its previous contents. A lone z-order 2 parcel takes
a different path through `doRotate` at `0x145a4`. The two-input blend
calls `doComposing` at `0x155c8`, which returns the result of
`duss_hal_2d_draw` in `libc2d_eng.so`. These calls alone do not establish
when the source is safe to reuse.

**Shutdown still depends on the display engine.** The GUI stop path calls
`compositor_close` before client destruction. The wrapper returns zero
regardless of the close result. C2D calls `closeDisplayEngine` at
`0x1313c`, destroys the queue users and returns one at `0x131d0`.
Neither resolves the [plane release failure](#does-the-stock-display-engine-confirm-frame-release).
The reviewed interfaces provide no verified way for a separate receiver
to supply pixels to the running GUI and leave the entire buffer lifetime
under its control.

The [archive checks](../tests/test_linux_n3_archive.py) pin the GUI
configuration and key instructions. The [ELF checks](../tests/test_linux_n3_hal.py)
verify the libraries and their links. REA records for the GUI, wrapper,
compositor and 2D engine are
`ev_9f4c7d4529651f785711030ee97fcede9e5047d6d791e2e77d07b52cbee24030`,
`ev_775ef3cd51a8e254e7590836b4e867802a31d7a22cafe4c03dabe373e0033e01`,
`ev_d4ab7d81372f036b6e438552eb2074f7a8dcd336461e78aeef217dd65487ca96` and
`ev_50bf0f68404be1f2c635028f1ccaf1dc1792a9e7271386fb4c9dbd0a7b8357b6`.

### What happens to the last frame in DJI's 0600 software?

**One stock component expects the same descriptor address back.** This
supports checking pointer identity in the PC model. It leaves the last
driver access to the underlying memory unresolved.

In `libOmxLiveDispSink.so`, the path through `_returnLastHoldBuffer`
(0x19970) with a held picture allocates an internal frame and copies the
pixels (0x19b04). It waits for sync **before** pushing that frame
(0x19cc8–0x19cd8). The [descriptor copies](#duplicate-callbacks-after-buffer-reuse)
share the original pixels. The [last-frame test](#dedicated-last-frame-buffer)
copies both planes. Neither the sync wait nor a successful push confirms
their return.

The sink registers the callback at 0x17110 via 0x16b38. It forwards the
HAL's third argument unchanged to `frameReturnCallback`. The comparison
at 0x197b8–0x197c0 uses the same pointer slot (offset 0x540) as the push.
A match clears the internal hold flags at 0x198c4. Separately, `deinit`
calls release at 0x112d4 and takes an assertion path on error. On the
successful close path it cleans up the internal allocation after 0x114f0.
This does not establish that every stop submits a replacement picture.

In `libOmxDispSink.so`, `stopVideo` waits 40 ms before releasing a valid
plane (0xf70c–0xf718). Only −1012 triggers a 100 ms wait and one retry
(0xf720–0xf77c). The method can log failure and still return zero at
0xf87c. In the 0600 HAL, a failed release ioctl at 0xcca88 maps to
**−1001** at 0xccb28. After a successful ioctl, the optional display IQ
cleanup at 0xccc84 can propagate a separate error via 0xcc8f0 before any
release callbacks. We have no evidence that this hook is active for
VIDEO0 or produces −1012. Keep the release result separate from the
frame count, and do not use either delay as a cleanup deadline.

The [offline checks](../tests/test_linux_n3_hal.py) pin both 0600 files
and verify their HAL imports. The 0600 and 0900 indexes match 423 of 424
records in `libOmxDispSink.so`, including `stopVideo`. Only 245 records
match between the 614 and 714 in `libOmxLiveDispSink.so`. Its last-frame
helpers, return callback, buffer processing and deinitialization all
differ by indexed size or signature. These comparisons use normalized
function records. They cannot identify the runtime path on either release.

ELF addresses above were checked with AArch64 disassembly. REA records
for the live sink, regular sink and optional cleanup are
`ev_451d1eaec669a272449d4130c5420a20e9a033e3531f24a3e67b34c8f02de6ec`,
`ev_7095ff6104b2c1352fc2e119aeed7991624566221ffe7bf5f3c7879a71d9911c`
and `ev_d94cd14af5db5fffcb35ca25e36d49ce88776d9f0255cc772756c4854edf896d`.

### Do other stock display clients confirm release?

The [function index checks](../tests/test_linux_n3_hal.py) found the same
six clients with 16-byte stubs for frame submission, callback registration
and plane release among 587 indexed binaries on both 0600 and 0900. Alongside
`test_disp`, `libdisp_eng.so` and the two sinks above, two more components
import all three functions in the verified 0600 image. Both appear in
`omx_config.json`. Their presence does not establish runtime selection.

* In `libOmxPanoVideoSink.so`, `frameBufferCallback` (0x10ad0) forwards
  the descriptor. `returnBufferCb` (0x13c40) looks up the buffer by
  descriptor address and queues the result under a mutex. `DisplayRender::stop`
  (0x107b0) retries release once after 100 ms for −1012 and reports failure
  if the error persists. `deinit` (0x105b0) can log the stop error, proceed
  to close and return success. Keep the explicit release result.
* `libOmxLcdcWBSource.so` handles display writeback. Its producer (0x6b40)
  waits for sync before submitting a buffer. The callback (0x6810) uses the
  returned descriptor to calculate the byte count. Stop (0x51f0) checks
  release. Deinitialization (0x5390) joins the producer thread before close.
  This is a separate path from VIDEO0 scanout.

Only the `getComponentFactory` record differs between the two indexes
for each component (412 of 413 and 187 of 188 records match respectively).
These are normalized function records. Neither component supplies a
guarantee about the driver's last memory access, and the index cannot
exclude dynamic lookups. The addresses above refer to the 0600 ELF files.

### Does the camera display confirm its last frame or a successful stop?

No. The 0600 camera sink copies the last pixels and an 816-byte descriptor
in `processHeldBuffers` at `0x1f6ec` and `0x1fb20`. It starts and detaches
a worker to submit the copy. The worker sets the flag at offset `0x530`
even after a submission error. The flag or a zero held count can skip a
100 ms wait. The cached descriptor's return callback signals a waiter
without decrementing the ordinary held count. Neither the flag nor an
empty count establishes when the display finished reading the copy.

In `libdcam_media.so`, `cam_disp_eng_get_frame_stat` reports submission
success and error counts. They identify no individual frames. More
importantly, a backend stop error at `0xa4d8` can still reach the code
that clears the started flag at `0xa6ac` and returns zero. A client relying
on this return value alone could report a successful stop in error.

`libOmxCamDispEngSink.so` is absent from the stock component list. The
eight system inventories contain no `libdcam_disp_*` backend, including
the named `libdcam_disp_e3t_lcdc.so`. They agree on the media library
digest. The 0600 and 0900 function indexes match all 578 normalized sink
records and 112 media records. This separate path supplies no release
guarantee for VIDEO0. The [checks](../tests/test_linux_n3_archive.py)
inspect the 0600 binaries without loading them.

REA records for the copy, worker, callback and stop are
`ev_d15bd5f897e34559dffc905215b3a0c3a353b243bcb4ae47da27c6ae072e8e22`,
`ev_328c4e2372f16d970d5969b224ae40f1fb6eedc772b9ce301cc1db3ac82904f6`,
`ev_71401d672b446141bcbbd5e0ff7f27a5bca3a6644a0c3074a28c6651ccde6424`
and `ev_6dbd7b6f3365423aa38cd195657f2ef27201ef7bd9d7928029ab93e8d784dcee`.

### Can a built-in pattern release the last frame?

**A successful pattern change gives the receiver no evidence that it can
free the previous frame.** The 0600 kernel headers distinguish built-in
frames from output patterns. The available libraries expose only the
latter of these two paths.

| Path | Evidence from the [0600 cache](#verified-0600-assistant-cache) |
|---|---|
| Built-in frame | The internal header `include/video/dji_dss.h` declares `disp_vop_get_buildin_frame`, `disp_vop_push_buildin_frame` and `disp_vop_restore_buildin_frame`. The public display header has no corresponding command. The two matching strings in `hdmi_lt9611.ko` occur in `.debug_str`, with no matching function symbols. |
| Plane enable or disable | `test_disp` calls `duss_hal_display_enable_plane` at `0x314bc` and checks for failure. In the HAL, `0x64af8` reads slot `0x120`. The zeroed table's initializer writes slot `0x108` and resumes at `0x140`, leaving `0x120` empty. That path returns −1009 at `0x64b10` before any driver request. |
| Output pattern | `TestDispActionSetPattern::run` calls the HAL at `0x4b9d0`. The populated slot `0x250` leads to `display_pattern_set`. Its helper at `0xcf1e0` sets the output ID and pattern. Type 2 takes fixed RGB values. The ioctl at `0xcf2b8` reports status without a plane selection or a frame-return callback. |
| False color | Both stock video sinks call `duss_hal_display_plane_fcolor_set` from `setFalseColor` at `0xe290` and `0x140f0`. This effect uses Y, U and V masks. It supplies no replacement frame. |

The [layout check](../tests/n3_display_layout.c) compares six distinct
commands for background, output source, pattern, plane source, OSD color
and false color. The pattern and the list of returned frames occupy the
same union offset, `0x18`. Only the command determines how to interpret
those bytes. The [archive check](../tests/test_linux_n3_archive.py)
also checks the kernel declarations and HDMI debug information.

Across 587 binaries in each of the 0600 and 0900
[function indexes](../tests/test_linux_n3_hal.py), only `test_disp` has
16-byte stubs for pattern and plane enable. The 0600 ELF confirms both
imports. This does not establish a usable plane switch on either build.
Keep the [explicit release and outstanding-frame checks](#shutdown-with-outstanding-frames)
even if the visible image changes.

REA records for the HAL controls, initialization, stock test, regular sink
and live sink are
`ev_806cdf2639556825fdf8b209d7cd9b010d5ebcaca5862fa5921998a55dca7de9`,
`ev_202ae29ad6b3fdaa89663cd93c23b049306e5a14358689efc7c437ef5cdae052`,
`ev_89adf884e3c9f6e350799792a4e092ebff6431002f04975b9d541928e166ecc2`,
`ev_45274c7f638c693d9947fed195be6d68eb6663e46fd076e89585a9709cf3d7e4`
and `ev_be95438833d243e72a3b3f4724cc38d05a9935a520a04dc1da2b5a66e3a9d06e`.

### Do the 0600 display tests show how to release the last picture?

**They distinguish stopping submissions from releasing a plane.** The
[archive check](../tests/test_linux_n3_archive.py) reads six examples
in `/system/etc/disp_auto_test.json` from the verified 0600 cache.
Five specify a 1920×1080 NV12 checkerboard on video plane 4. The 4:3
example uses 1440×1080. None is a live H.264 playback result. The
test program accepts a supplied path and otherwise refers to
`blackbox/disp_auto_test.json`. We could not establish that it ran
the packaged examples on this N3.

The following addresses are ELF virtual addresses before rebasing.
The [library checks](../tests/test_linux_n3_hal.py) pin the three
reviewed binaries. No firmware program or test script ran.

| Operation | Evidence and limits |
|---|---|
| Start submissions | In `test_disp`, the frame parser stores the rate at `0x2a478`. The suffix `$1` requests one frame per second. At `0x2d700` a zero rate selects a single push. A nonzero rate selects a timer at `0x2d730`. |
| Stop submissions | Action 13 maps to `disp_plane_stop_pushing_frames` at `0x2d8d0`. It destroys active timers. In `libduml_osal.so`, timer destruction calls `pthread_join` at `0x14e38` on the timer thread. This wait covers the producer. It cannot confirm pixel release. |
| Disable output | All six examples end submissions, disable port 7, release planes 4, 5 and 6, then close. The [0600 header check](../tests/n3_display_layout.c) identifies port 7 as DSI2DSI. Action 4 passes zero for enable at `0x2ded0`. The HAL at `0xcb4dc–0xcb4fc` selects the port request and checks its status without reading a returned frame list. |
| Separate test path | In `disp_auto_test`, the release call at `0x2eab8` precedes source cleanup at `0x2eaec`, even on a logged release error. Port disable at `0x2eb34` is conditional and comes **after** the plane loop. Close follows at `0x2eb68`. |

**Do not add a port toggle or a timed delay to the receiver as proof of
release.** The bundled receiver does not control this port. The kernel
headers track port references separately from plane ownership. The E3T
controller also declares a single volatile, read-only AXI idle bit.
It has no frame identity or guarantee against a later read. Neither
sequence establishes when a particular descriptor and its pixels can
be reused after submission or an error.

REA records for the action parser and timers, port and frame arguments,
alternate shutdown path, HAL and timer library respectively are
`ev_5103b5a8e827a4b65d3fd77a2f4c178a5dcfa84996e5c0a2f94eab1fdfcc5ed7`,
`ev_994775aaecd1fbb978d12c1712569913d0c78f6b5b049f3baa9b3b02d02398ee`,
`ev_d8131b2854bde6c2ede272e2e918fa5a25d686833de3ad531e7f404194b961c2`,
`ev_1dfabe2d12bcbb3dc48fe64ddca0499837f6eb84c1b4f8eb17c6d19a71981111`
and `ev_be4cce1afd1e44ecacf9af26905253880856363d876fa46ded96188f33cc7d7b`.
The action map uses the packed ELF relocations at table `0x7d050`.

### Did the indexed shutdown code change on 0900?

**No difference showed up in the two indexed test paths.** The
[comparison](../tests/test_linux_n3_hal.py) matches each entry by binary
and address, then compares the name, size and normalized signature. This
keeps the two `disp_auto_test` entries at `0x2dfb0` and `0x4f030` separate.
The release action at `0x43d30` is one of several methods named `run`.
Addresses here omit the index's `0x100000` base.

| File | Matching entries on 0600 and 0900 | Whole file SHA-256 |
|---|---:|---|
| `bin/test_disp` | 1,382 / 1,382 | Different |
| `lib64/libduml_osal.so` | 375 / 375 | Same |
| `lib64/libduml_hal.so` | 2,119 / 2,119 | Different |
| `lib64/libduml_fb.so` | 85 / 85 | Different |

Only 1,804 of the 3,961 rows exceed 16 bytes. Short entries can include
import stubs. The [eight inventories](#decoder-memory-and-display-beyond-the-wrapper)
also agree on the full hashes for the timer library and
`etc/disp_auto_test.json`. The [0600 cache check](#verified-0600-assistant-cache)
verifies both files directly. This supports using the same six examples
for comparison. It does not tell us which sequence a running headset uses.

**Neither index covers the 0600 frame-return worker.** The interval
from `0xc18f0` up to `0xc1df0` contains the [normal callback dispatch](#descriptor-identity-through-the-0600-display-library)
at `0xc1d94`. The indexed `display_open` ends at `0xc18e8` and
`display_set_frame_cycle` starts at `0xc1df0`. We found no overlapping
row in either index. The [ELF check](#check-an-archived-dji-library-offline)
now reports the SHA-256 of those 1,280 bytes, including possible padding.
On 0600 it is `d3983b8630767bc55372d3d9434235a044bfc15478e398ac59f222f35a2186cd`.

The [expanded 0900 index](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/reversing/index/zv300-0900-plus.csv.gz)
also leaves this interval uncovered. On 2026-12-23 we checked the compressed
file with SHA-256 `d74ccd19c7521987cfc467cbe7fa0c80a9c0a151f6197deae1c9bbc9a265ed55`.
All 2,119 original HAL entries retained their addresses, names and sizes.
The 85 additional entries brought the total to 2,204. We checked each
entry's full address range, including entries starting before the worker.
The [expanded index rehashed the original entries](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/firmware/zv300-decompilation-closeout.md#L155-L169),
so this comparison used only locations, names and sizes.

The pinned 0900 and 1000 HAL files share one whole-file hash. Either
file could supply the missing bytes. We had neither file for this check.
A difference would need inspection for code movement or padding. Even
identical bytes would leave the driver's last hardware read unverified.
Keep the 0600 live test disabled.

### Can display diagnostics confirm a frame return?

**Keep the deadline for each submitted frame.** The 0600 stock tests
look for a rising frame count or a list of display clients. Neither
observation identifies a particular descriptor that the receiver can reuse.

The [archive check](../tests/test_linux_n3_archive.py) reads five stock
scripts as text. The [inventories](../tests/test_linux_n3_hal.py) give
each script the same file hash on 0600, 0900 and 1000. The tests never
run these scripts or read a live headset.

| Script in the system image | What it looks for |
|---|---|
| `bin/simulator_test.sh` lines 127–175 | An increase of at least 250 over five seconds. The script labels itself [ZV900](../docs/research/n3/N3_FIRMWARE_0600.md), so this threshold says nothing about N3 performance. |
| `bin/test_workmode_switch.sh` lines 56–94 | An increase of at least 50 over two seconds. |
| `bin/test_scale_percent_switch.sh` lines 33–80 | An increase of at least 400 over ten seconds. |
| `bin/test_wl_codec.sh` lines 26–35 and 121–159 | A count difference compared with configurable rate limits. |
| `bin/test_djidss_close_user_app.sh` lines 36–39 | Lines containing `user pid` in `/proc/display/status`. A process ID gives no frame ownership information. |

All four counter readers select the first block after `VOP` in
`/proc/display/plane` and extract `frame cnt:`. The first three split
on the literal spelling `plnae`. The codec test uses `plane`. None
checks the selected plane ID. The live spelling, which frames count
and whether the counter belongs to VIDEO0 remain unverified.

The internal `dji_dss.h` header lists `status`, `plane` and `irqs`.
It separates the counter from the current frame, DMA node and drop count.
The HDMI module's debug types corroborate those fields. Neither plaintext
image contains the literal path `/proc/display/irqs`. The header alone
cannot establish that the file exists or which values it exposes.

In the 0600 HAL, `ioctl_disp_get_feature` queries capabilities at
`0xc9f48`, `0xca048` and `0xca134`. The property query at `0xced20`
uses the image-processing interface. `display_get_plane_order` at
`0xc3c90` returns zero without writing a result. None of these calls
supplies a list of returned frames. REA record
`ev_89afa1a6c3cf8b317aedb73d14e144ce5419ccd76785243961e6f09ab678c0f6`.

The [PC ownership test](../tests/n3_receiver_ownership.c) withholds the
first return while another buffer completes 300 times. After 301 pushes
and 300 matching returns, the first buffer still times out and stays out
of circulation. A fresh session ignores its late return. This tests the
receiver's bookkeeping without assuming how the kernel counts frames.

### Can a stock support log prove a frame was released?

No. The 0600 HAL logs the display output, plane and physical buffer
address from `duss_hal_mem_get_phys_addr` using the handle at descriptor
offset `+0x20`. The same allocation can serve several submissions. The
messages omit the submitted descriptor pointer (`user_ctx`) and any
unique submission number. The [PC ownership test](../tests/n3_receiver_ownership.c)
reuses eight mock allocations across 18,000 submissions. A stale
descriptor and the current one have identical contents, yet only the
current pointer can acknowledge the submission in this model.

| 0600 HAL function entry | Message | When the HAL can log it |
|---|---|---|
| `0xcbea0` | `Userspace pushframe` (debug) | Before the push ioctl at `0xcc344`. A failed push can leave this line. |
| `0xcc3f0` | `Userspace popframe` (debug) | After a successful pop ioctl and address lookup for a returned frame. |
| `0xcca00` | `Recycle frame` (info) | After a successful plane release ioctl and address lookup for a returned frame. |
| `0xc3900` | `release recycle … frames` (info) | The batch count precedes the callbacks. It cannot confirm their completion. |

Logging itself can lose events. In `libduml_util.so`, `duss_log_print`
at `0x4ee60` checks a nonblocking read lock, the enable flag and the
module threshold. The Android writers at `0x4f580`, `0x4f630` and
`0x4f6f0` map levels 4 and 3 to debug and info via the table at
`0x2c348`. The header flags determine whether module `0x26` appears
as `DUSS26`.

`product_service_early_config` requests `system_log`. In `etc/init/`,
`init.e3t.rc` names `/blackbox/system/fatal.log` and the override in
`init.log.rc` names `/blackbox/system/system.log`. Both specify
`*:E` with no explicit `DUSS26` exception. The collector in
`etc/blackbox.json` lists that directory and the configuration also
declares an exporter. The [archive checks](../tests/test_linux_n3_archive.py)
and [library checks](../tests/test_linux_n3_hal.py) establish only the
stock configuration and message formats. The active channel, actual
tag and contents of a DJI Assistant export remain unverified. Even a
complete address trace cannot establish the last hardware read.

REA records `ev_2d05f01202dd23b8deb7de7e831288d3856bda9020558ea62854c3c03dc1785f`
and `ev_92f1b555668839c51e812f0ffed025241d09c6c3a1d25e6a00360d46c04c3a5f`.

### Which kernel contains the 0600 display driver?

The Assistant cache identifies **5.4.123-rt59-g3dd1c5c18648-ab24631**.
The archive test compares `include/generated/utsrelease.h` against the
`vermagic` in the three modules below and in `odcma_drv.ko`. All four report the same release and
`SMP preempt_rt mod_unload aarch64`.

| Module | REA inspection record |
|---|---|
| `kheaders.ko` | `ev_43d288cde5187cfb8c6aa34c26310f10bb1683dee6b3c4d8542146962422937f` |
| `hdmi_lt9611.ko` | `ev_5833dab51f3bbd956bc3466c3760f17ab7c8962dad390014d30e5b0004073c4f` |
| `vc_decoder.ko` | `ev_a9bbd5c7e8a1097a6f4dde107c64e6c4e2952fd4df658af305a68129a265a1d2` |

The generated `autoconf.h` enables `DJI_DISPLAY`, `DJI_DISPLAY_BASE`,
`DJI_LCDC`, `DJI_DSS_PANEL`, `DRM_DJI` and `DRM_DJI_VOP_V4` as built-ins.
The HDMI bridge is a separate module. This explains why searching the
module list alone cannot establish how the driver recycles frames.

A filename check of the [verified vendor image](../docs/research/n3/n3-firmware-0600-evidence.json)
found no separate kernel or display module. The archive test verifies
the [recorded digest](../docs/research/n3/n3-0600-decoding-player-evidence.json)
of the encrypted `normal.img` boot container and leaves it unopened.

### Does the second 0600 kernel contain the frame queue?

**The matching build string also occurs in the crash kernel.** The
[archive test](../tests/test_linux_n3_archive.py) identifies the ARM64
image at `/system/bin/Image_k2`. The stock `dji_crashdump.sh` selects it
with `kexec -p` and `ramdisk_k2.img`. The ramdisk starts
`start_dji_system_k2.sh`, which reads `/proc/vmcore`. The kernel banner
matches the modules above, but REA found no embedded kernel configuration
in this image. Applying the display configuration from `kheaders.ko` to
this second kernel solely by release string would be misleading.

The test expands 35,923 compressed kernel symbol names and checks all
141 name-block boundaries. It finds crash handling and DJI functions,
with no names matching `display`, `lcdc`, `vop`, `disp_`, `dji_fb`, `drm`
or `dma_fence`. This rules out tracing the named display hooks in this
symbol table. It leaves the normal kernel's queue behavior unknown.
The [0600 and 0900 inventories](../tests/test_linux_n3_hal.py) agree on
the two scripts and ramdisk. The kernel image hashes differ.

REA kernel inspection record
`ev_4adf0a613ddcc1166d5f56530989bd1be0e0d8017c2af65c01f69a6530e2a167`.

### Does the updater wait for the same frames as VIDEO0?

**No link to a VIDEO0 submission was found.** The 0600 and 0900 inventories
give the same SHA-256 for `/system/xbin/dji_update_engine`. Static analysis
of its graphics routines found three ways to switch pictures. This does
not establish which backend runs on the N3. No update was started.

| Backend | 0600 ELF evidence | What it can establish |
|---|---|---|
| Android Display Framework (ADF) | `Flip` calls `adf_interface_simple_post` at `0x6d070`. It saves a nonnegative result in the submitted slot, advances to the next slot and calls `sync_wait` at `0x6d0a8` with a 3,000 ms timeout if that slot has a fence. | The wait concerns an ADF slot. Even a failed wait can log and continue. The archived configuration lacks `CONFIG_ADF`, and the HAL push path supplies no such fence. |
| Direct Rendering Manager (DRM) | The call to `drmModePageFlip` at `0x6ee14` passes zero flags and user data. The wrapper issues `0xc01864b0`. | This call requests no flip event. The [archived headers](../tests/n3_display_layout.c) also expose a DJI vsync request that carries only an output ID. |
| Framebuffer | `Flip` calls ioctl `0x4601` at `0x704a4` or copies pixels at `0x704c8`. | Neither path returns a VIDEO0 descriptor. |

An updater fence cannot fill the [simulated driver confirmation](#can-explicit-plane-release-and-close-confirm-shutdown).
The missing evidence is still the ordering of the normal display driver's
last read, queue removal and return of the same `user_ctx`.

REA DRM record `ev_e7da751f601fa600ad8ffe7e21f9efb8f0ee0d65eebc414d5895a258e886dfaf`.
The ADF and framebuffer calls were checked in AArch64 disassembly.

### Can a read-done interrupt identify the last use of a buffer?

**The 0600 headers distinguish video reads from refresh and writeback.**
They leave open whether the controller can read the same frame again.
Keep waiting for a matching frame return in the PC model. A change in a
read counter alone cannot justify freeing or reusing the pixels.

The [archive test](../tests/test_linux_n3_archive.py) extracts the E3T
definitions from `include/soc/dji/display/dji_lcdc_e3t.h` in the verified
kernel headers. The [compile check](../tests/n3_display_layout.c) compares
the main LCD controller's interrupt status bits without accessing hardware.

| Status bit | Meaning in the header |
|---|---|
| `0x001` | Display vsync |
| `0x004` | All reads done. The generic `DJI_LCDC_IRQ_RD_DONE` name selects this bit. |
| `0x008` | Next configuration |
| `0x200` | Video read done |
| `0x400` | Writeback done |

The following offsets are bytes within debug types in `hdmi_lt9611.ko`.
They describe software structures. They do not establish which interrupts
the running driver enables or how it assigns each plane.

| Scope | Evidence from the 0600 build |
|---|---|
| Interrupt definitions | `dji_lcdc_reg_irq` separates `all_rd_done` at 80, eight `plane_rd_done` entries at 112 and `disp_vsync` at 240. These entries describe registers. The public plane enum assigns video ID 4. |
| Output | `dji_vop_device` has nine plane records at 3088 and a single `irq_cnt_rd_done` at 10440. |
| Plane | `dji_plane_status_info` has distinct configured and DMA frame nodes at 552 and 560, a queue at 568 and a repeat count at 588. |
| Controller | `stop_next_frame_completion` belongs to `dji_lcdc_device` at 32. There is no submitted descriptor in that field. |

**The HDMI bridge handles connection changes.** In the 0600 module,
`lt9611_bind` registers a GPIO interrupt handler at `.text+0x2d90`.
The handler at `0x3464` reads the bridge over I²C and calls
`lt9611_handle_hpd_event` at `0x14f8`. The latter passes the output device
and hot-plug state to a callback. The initial `lt9611_output_funcs` table
has a relocation for hot-plug registration at `.data+0x78` targeting
`lt9611_lcdc_cb_register` at `.text+0x444`. Its vertical blank slot at
`.data+0x88` is zero with no relocation. Neither observation demonstrates
a frame return. The [0600 and 0900 indexes](../tests/test_linux_n3_hal.py)
match 80 of 81 normalized function records in this module, including all
three callback routines. Only the `lt9611_bind` record differs.

For a matching driver, trace `dji_lcdc_vop_plat_ops.bld_irq_handle` through
the DMA frame change, repeat handling and queue removal. Check that the
driver cannot select that frame again before returning its `user_ctx` on
normal pop or explicit release. The available module describes the hook
but lacks the implementation. The public display event list has no
read-done event.

REA records for binding, interrupt handling, hot-plug delivery and callback
registration respectively are
`ev_e6607d46037e2548f2a81b10035ad36766c4ea7e07f0d5bd45d1b51fa0f1c712`,
`ev_385cfc10c5140b11f8b5bcd67afbe8c5075c5ebea23a676960c2cf8911c8e131`,
`ev_f85c270fc005d5211a5fc524880b993d93a11f5e4555ac35e4506bca0c055878`
and `ev_84b7851a9e26493a3a48ad0722bafb59721bdc09b04bee94d5e97aa5e37968fc`.

### Is there a matching public driver for 0600?

The 2026-12-22 search found no matching implementation in
[DJI's source catalog](https://www.dji.com/opensource) or indexed public
repositories. Search terms included the kernel revision `3dd1c5c18648`,
`drivers/video/eagle/display`, `disp_vop_release_plane` and
`dji_fb_inout_queue`. The closest
[OpenDJI display analysis](https://github.com/LAP87/OpenDJI/blob/9f1336329bc4e6b7a1765a67520030c008d27800/findings/root-and-security/dji-kernel-subsystems.md#L117-L139)
covers [0900 build 29024](https://github.com/LAP87/OpenDJI/blob/9f1336329bc4e6b7a1765a67520030c008d27800/findings/root-and-security/dji-kernel-subsystems.md#L11-L15).
Its inferred behavior cannot establish the return order on 0600 build 24631.

The follow-up search used 41 distinct GitHub code queries, including
`bld_irq_handle`, `plane_rd_done`, `dji_lcdc_vop_plat_ops`, `irq_cnt_rd_done`
and `dji_fb_frame_node`. None of the returned files implemented the 0600
driver. This search covered indexed default branches. It cannot rule out
other branches or unindexed source archives.

A separate search of GitHub code and commit history included the full
kernel release, `stop_next_frame_completion`, `dji_lcdc.h` and combinations
of `dji_display_stop`, `dji_disp_consumer`, `dji_display_wait_vsync` and
`user_ctx`. The [0900 subsystem notes](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/root-and-security/dji-kernel-subsystems.md#L135-L150)
and diagnostic code found in these searches did not establish when the
0600 hardware finishes reading an individual frame, including after a
failed submission.

| Candidate | Why it cannot confirm 0600 buffer release |
|---|---|
| [Ambarella Linux](https://github.com/sin5678/DJI_Ambarella_Linux/blob/e27b678e50fcd5836c072365815288ae03e4d6e1/Makefile#L1-L4) and [Manifold](https://github.com/summershrimp/manifold_kernel/blob/82e4e650dc53a8e7544e70c276de1fd706b47a2d/Makefile#L1-L4) | Their Makefiles identify Linux 3.10.71 and 3.10.40 respectively. |
| [OpenDJI kernel comparison](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/root-and-security/kernel-export-matrix.md#L11) | N3 0900 shares the `5.4.123-rt59` prefix but ends in `g9f5c230d0af7-ab29024`. The 0600 suffix is `g3dd1c5c18648-ab24631`. |
| [OpenDJI display observations](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/mods-and-ui/n3-display-vsync-input-dvr.md#L42-L61) | VOP0 at 1080p60 on 0900 describes output timing. It gives no per-buffer completion guarantee. |

The [consumer wait path on 0900](https://github.com/LAP87/OpenDJI/blob/d5842fdca3be63778b544763aec0c10700b47b93/findings/root-and-security/dji-kernel-subsystems.md#L135-L150)
led to a separate check of `include/video/dji_disp_consumer.h` on 0600.
`dji_display_wait_vsync` accepts only a consumer pointer. Both stop and
deinit return void. None of these declarations identifies a submitted
frame or returns a list of released buffers. The [archive test](../tests/test_linux_n3_archive.py)
also checks that the three literal function names are absent from the
reconstructed system and vendor images outside the compressed headers.
This leaves the built-in kernel implementation unverified.

The [0600 archive check](../tests/test_linux_n3_archive.py) confirms
`CONFIG_ARCH_E3T` and the HDMI bridge source path
`drivers/video/eagle/display/hdmi_lt9611.c`. The bridge's debug information
names a private `dji_lcdc.h` and a `stop_next_frame_completion` field on
`dji_lcdc_device`. Neither appears in the 7,427 files in the embedded
header archive. Of the 54 system modules, only the HDMI bridge contains
the names `dji_fb_frame_node` and `dji_fb_inout_queue`. Its debug types
declare both without defining them. The archived `include/video/dji_dss.h`
uses pointers to those types for the configured frame, DMA frame and
plane queue. A device-wide field name gives no guarantee for any one buffer.

**Where to look in a candidate source tree.** The outer
`disp_vop_release_plane` takes a `dji_disp_parm` block that can hold a
recycle group. Inside `dji_disp_vop_ops`, `pop_frame` takes a recycle
group explicitly, while `plane_release` takes only the output and plane ID.
The declarations leave open who fills the release batch and when. Check
where both paths copy `user_ctx`, what stops the last DMA read, and which
frames remain owned after a failed release. Matching only the VOP release
hook would leave those questions open.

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

### Can a power cycle restore the 0600 screen?

**A normal boot requests the DJI screen again.** The [0600 cache check](#verified-0600-assistant-cache)
reads four files from the verified system image without running them.

| File under `/system` | What happens on 0600 |
|---|---|
| `etc/init/init.e3t.rc` lines 36–44 | Init declares `start_dji_system` as a one-shot service in class `main`. The separate `watchdogd` entry has no display health check here. |
| `bin/start_dji_system.sh` lines 8–27 | The startup script loads the product configuration and dispatches the service stage to `product_service_config`. |
| `bin/product_config.sh` lines 5–7 and 147–153 | Charger mode (1) skips the screen request. Normal boot (0) sets `dji.glasses_service` to 1. |
| `etc/init/dji_glasses.rc` lines 1–9 | The screen service is disabled by default. The property explicitly starts it at 1 and stops it at 0. |

The [host](../orchestrator/n3_video0.py#L264-L275) requests an explicit stop.
Under [Android 9 init semantics](https://github.com/aosp-mirror/platform_system_core/blob/android-9.0.0_r1/init/service.cpp#L998-L1046)
that suppresses automatic restart. The screen property is outside Android's
[`persist.` namespace](https://github.com/aosp-mirror/platform_system_core/blob/android-9.0.0_r1/init/property_service.cpp#L166-L171).
The boot script explains why a fresh start could work. It supplies no timer
to recover the screen if the PC disappears during startup. The encrypted boot
image leaves DJI's initial class startup unverified.

In [issue 7](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7393582627),
[plisek98 reported recovery after reboot](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412006100)
on 0600 using `n3h264live`. The report leaves the power sequence and
[file cleanup](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7412233332)
unclear. [OpenN3Display issue 41](https://github.com/nitinbngowda/OpenN3Display/issues/41)
reports UI return after PC capture failed with `n3_video0_rx` on 0900, without a reboot.

For a future controlled test, record separately whether the screen and buttons
recover while powered, whether a full power-off and normal startup restores
them with USB disconnected, and whether any settings or files remain changed.
A stock boot alone cannot verify recovery after interrupted playback.

### What does a reboot establish about USB networking?

On 0900, users reported [loss of temporary access](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7531728774)
and [a return to normal operation](https://github.com/AndriiShramko/shramko-goggles-link/issues/112#issuecomment-7493849532)
after read-only checks. Neither report compared the N3's IP settings
before and after reboot. [Issue 309](https://github.com/AndriiShramko/shramko-goggles-link/issues/309)
describes a separate problem on the PC where DHCP needed manual restoration.

The [0600 cache test](../tests/test_linux_n3_archive.py) matches
`host_info.rndis0_ip` in the shipped device table to the Linux ping target
and checks the hash of the [previously analyzed network code](../docs/research/n3/N3_USB_NETWORK.md#offline-address-evidence).
The goggles can override that address at runtime with `dji.sys.ip`.
Replies at the configured address establish reachability. They cannot
show whether a changed setting would revert on reboot.

The owner reported leaving the 0600 N3 switched off and connected by USB
for the first measurement. We did not read the internal boot mode. For
each powered run the owner started the N3 without USB, checked the DJI
screen and menu controls, then connected the same cable to the same port.
Linux saw the device and its adapter disappear between runs and assigned
a new USB device number on each connection.

| Owner observation on 01.00.0600 | Replies from `192.168.60.2` | Mean round trip |
|---|---:|---:|
| USB connected before using the power button | 3/3 | 0.287 ms |
| Normal startup and responsive controls | 3/3 | 0.302 ms |
| Full shutdown, normal startup and responsive controls | 3/3 | 0.257 ms |

All three connections exposed eight interfaces in one configuration,
a mounted exFAT card and an RNDIS adapter with carrier and no host IPv4
address at inspection. Both powered runs started during automatic address
acquisition. Neither USB detection nor a ping confirms normal startup.

Each time we unmounted the verified card, ran [the ping test](README.md#check-whether-the-n3-replies)
with `192.168.60.1/24` temporarily on the PC and verified rollback.
NetworkManager profile IDs and active connections differed between the
two powered connections, but matched each run's own starting snapshot
after rollback. Default routes stayed unchanged and the card remained
unmounted. We did not change headset settings or send video.

### Stock playback on the owner's N3

On 2026-12-22 the owner tested firmware 01.00.0600 with USB disconnected.
The N3 started normally and the menu responded. The owner played an existing
recording in the DJI album for about 15 seconds, saw moving video and backed
out during playback. The normal screen returned without a reboot. Opening
the menu, moving the selection and backing out worked again.

With playback stopped and USB still disconnected, the owner powered the
N3 fully off and back on. The screen and controls worked at startup. The
same clip played again for about 10 seconds and the menu responded after
exiting playback.

The owner intentionally enabled **OTG Wired Connection to Computer**.
With USB connected and playback stopped, the N3 displayed
`OTG Wired Connection` in red and disabled Album. The [Linux check](README.md#read-only-n3-hardware-diagnostics)
identified the N3 at 480 Mbit/s with eight interfaces. The RNDIS link had
carrier and no host IPv4 address. A separate check of the same USB port
found a USB storage interface and a read/write exFAT mount. The Album
restriction appeared before any manual address assignment or streaming.

The owner left USB connected while we unmounted only the N3 volume on
Omarchy. After closing and reopening the menu, Album was still greyed
out and the red OTG text remained. Linux confirmed the volume was still
unmounted and the RNDIS link was up. Unmounting the filesystem alone
did not restore Album.

When the owner unplugged USB without restarting the goggles, Linux no
longer detected a DJI device. Album became selectable and the clip played
again. The red OTG text remained visible. Treat the text, host USB
detection and ability to play video as separate observations.

Before the final power cycle, the owner selected **Exit** under **About →
OTG Wired Connection to Computer**. After restart the red text was gone
and Album and the controls worked. We did not check the text between Exit
and shutdown, so we cannot isolate which step cleared it.

**USB comparison without manually enabling OTG.** The owner left the OTG
setting untouched after startup and used the same cable and port. Linux
again identified the N3 at 480 Mbit/s with eight interfaces, RNDIS carrier
up, no host IPv4 address and one read/write exFAT mount. Album was greyed
out without any red OTG text. We unmounted only the N3 volume and verified
that it remained unmounted while the link stayed up. The owner reopened
the menu and Album was still greyed out. After unplugging, Linux no longer
detected the N3. Album returned, the same recording played and the controls
worked without a restart.

On this headset manual OTG selection was unnecessary for RNDIS carrier.
Neither wired run allowed Album playback. Both exposed USB storage, so
these tests cannot separate the effect of USB attachment from the effect
of the goggles presenting the card to the host.

The recording stayed on the goggles. Its codec, resolution and frame rate
were not measured. This checks the built-in player and controls. It leaves
PC video input, display buffer release and recovery after interruption of
the experimental receiver unverified.

### Can 0600 present USB networking without storage?

**The tested N3 advertised one configuration, combining networking and
storage.** This matches the stock N3 startup rules. The
[archive check](../tests/test_linux_n3_archive.py) reads the verified 0600
system image. The [inventory comparison](../tests/test_linux_n3_hal.py)
matches the sizes and SHA-256 digests of the following three files across
0600, 0900 and 1000.

| File | Evidence on 0600 |
|---|---|
| `etc/init/init.e3t.usb.rc` | The rules create one configuration, `c.1`. Every RNDIS block links mass storage too. The initial setup has eight function links. The ordinary profile at lines 121–132 has seven. |
| `bin/setup_usb.sh` | The ordinary profile at line 140 matches the init rule. Its seven functions are RNDIS, mass storage and five bulk functions. RNDIS used two interfaces in the hardware check, accounting for eight interfaces in total. |
| `bin/vold` | In `VolumeManager::handleUsbEvent` (ELF address `0x8b090`), the Android USB device event for `CONFIGURED` calls `attachPC` and `DISCONNECTED` calls `detachPC`. The handlers at `0x8a690` and `0x8af10` pass the change to the volume layer. |

The shared `dji_sys` binary contains the label `rndis,empty_storage,bulk`.
It appears in USB property tables and in AC103 code. Neither N3 setup file
defines a matching profile. The label alone cannot establish that the N3
can select it or that it would hide the storage interface.

On 2026-12-22 the owner left OTG untouched and connected the same N3 to
Omarchy. The [host diagnostic](README.md#read-only-n3-hardware-diagnostics)
at `97248fc0` reported one advertised configuration, active value 1,
at 480 Mbit/s. A separate read of Linux's cached USB descriptors matched
the active interfaces. Each interface listed only alternate setting 0.

| Interface | USB class (hex) | Linux driver |
|---|---|---|
| 0 and 1 | `e0` and `0a` | `rndis_host` |
| 2 | `08` | `usb-storage` |
| 3–7 | `ff` | Unbound |

The same configuration and interface settings remained after a normal
unmount of the N3's read/write exFAT volume. Carrier stayed up without a
host IPv4 address. This explains the diagnostic's exit code 1. Linux had
no second configuration or alternate storage setting to select during
this connection. We did not change USB modes, assign an address or send
video. Another firmware or connection mode could advertise a different set.

### Why did Album stay grey after unmounting on Linux?

**The goggles manage their own access to the card.** Unmounting on Omarchy
stopped Linux using the filesystem. It left the USB connection configured.
On both [wired trials](#stock-playback-on-the-owners-n3), unplugging the
cable restored Album without a restart.

The verified 0600 system image contains two parts of an explanation.
Addresses below are ELF virtual addresses before relocation.

1. **Card handoff.** In `vold`, the ordinary `VolumeBase::attachPC` path
   calls `unmount` on the goggles at `0xbd428` before `exportPC` at
   `0xbd434`. If export fails, it releases the export information and tries
   to mount again at `0xbd448`. On detach, `VolumeBase::detachPC` releases
   the export information at `0xbeb50` and calls `mount` at `0xbeb58`.
2. **Button availability.** In `libew_gls.so`, `DuGalleryMenuG_Init`
   (`0x5547490`) requires the card to be reported inserted, its status to
   be one of `0, 3, 8, 9` and recording state to be outside `3, 2, 4`.
   The Album entry at `0x5599450` combines that condition with activation,
   gallery permission and tutorial checks. `Action8` passes the result to
   the menu data builder, which stores it at offset `0x50`. The item binds
   that field to `OnSetEnableOutlet` at `0x5672860`. Visibility uses a
   separate field at `0x38`. These checks show no direct test of the red
   OTG indicator.

The [storage manager](../tests/test_linux_n3_hal.py) can report a card
as absent even while it remains physically inserted. For example,
`libapp_util.so`'s `StorageManager::pushStorageState` maps internal status
`6` to outgoing status `1` and clears the inserted flag at `0x19b324–0x19b330`.
It calls through offset `0x1210`, where `ew_gui_init_pushes` registers
`DeviceGndSDCardSDCardInfo_PushData`. The UI callback updates status and
insertion at `0x545c4f4` and `0x545c500`.

The [offline archive test](../tests/test_linux_n3_archive.py) checks the
volume calls and menu comparisons. We did not observe which volume path
ran or which status reached the UI during USB export. The evidence supports
a card handoff as the explanation. It cannot establish that status `6`
occurred or that a different card state alone would enable Album. These
trials leave PC video input and recovery after streaming untested.

### Can another stock process restart the screen?

The [archive checks](../tests/test_linux_n3_archive.py) account for all
nine literal `dji.glasses_service` references in the verified 0600 system
and vendor images. Two are init rules. Only normal boot requests a start.
`dji_sys` contains a stop request, as do five power and clock test scripts.
Neither image contains the literal status property `init.svc.dji_glasses`.

The simulator test checks the process ID and can request a start. The
player test requests a start with two media services. The timing switch
test has a commented-out start. Each script name occurs only in the
`/bin` directory listing. None establishes automatic recovery after a PC
disconnect. Computed names, other IPC and the encrypted boot image remain
outside this check.

The 0600 USB rule for `sys.usb.config=none` publishes the USB state
without starting or restarting a service. The rule alone cannot tell us
which events a physical unplug produces. The stock display helper
`test_djidss_close_user_app.sh` has a recovery function, but it requires
a separate invocation with a list of applications. Its name appears only
in the directory listing across the two images. Its default action can
stop other display clients. Keep this script out of hardware tests.

### Can the 0600 LCD monitor restore the DJI screen?

The stock LCD monitor runs **inside** `dji_glasses`. It stops with the
process. Its backlight recovery callback only logs a message on this build.
The [archive check](../tests/test_linux_n3_archive.py) pins the reviewed
executable and strings. The following observations come from static analysis
of that executable, using ELF virtual addresses before relocation.

| Location | Observation |
|---|---|
| `gs_lcd_init` at `0x39140` | Copies `gs_bl_attr` into the LCD state. At `0x39aec` it requests an in-process task named `lcd_monitor_task` with entry point `0x39d20`. |
| `gs_lcd_monitor_task` at `0x39d20` | Sleeps 500 ms per iteration and reads `dji.debug.lcd_recover`. The enabled path checks two callback slots at offsets `0x18` and `0x20`. |
| Initial callback table | The packed Android relocations point from `0x3ff40` to `gs_backlight_ops` at `0x3fe70` and from `0x3fe88` to `0x38d00`. The temperature slot at `0x3fe90` starts empty. |
| `gs_backlight_detect_and_recover_bl` at `0x38d00` | A valid argument takes the logging path for `running`. A null argument takes the error logging path. Neither path requests a restart or checks the picture or buttons. |

The initial table cannot establish which callbacks are installed at runtime.
Neither this log message nor a running service confirms that the user can
see and operate the DJI interface. The [PC recovery tests](#recovery-after-supervisor-death)
model those observations separately.

### What could survive a power cycle on 0600?

**Treat session files as persistent.** The [offline cache test](#verified-0600-assistant-cache)
also reconstructs the vendor image and verifies its SHA-256 before reading
`/etc/fstab.e3t`. It maps `/data` to the ext4 userdata partition. The
[archived filesystem check](../docs/research/n3/n3-firmware-0600-evidence.json#L120-L126)
reported an inode bitmap padding issue. The test reads the image without repairs.

Both stock images contain `/data/local/tmp`. Neither contains a literal
`shramko-n3`, `n3_video0_rx`, `stop_revert.sh`, `/odji` or `mod_n3_menu.so`.
I found no stock startup reference to the receiver. This check cannot rule
out dynamically constructed paths, separate mounts, changes in live userdata
or behavior in the encrypted boot image.

The Linux tests use a simulated display. The following file effects come
from reviewing the existing experimental launcher and bundled receiver.

| Event | Possible leftovers under `/data/local/tmp` |
|---|---|
| [Transfer interrupted](../orchestrator/n3_video0.py#L209-L249) | The `shramko-n3` directory, a partial `n3_video0_rx.b64` or the decoded receiver. The host has yet to request a screen change. |
| PC crash or USB loss after launch | The receiver and `shramko-n3/v0.log`. The [receiver's recovery helper](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1191-L1242) requests the UI without removing these files. |
| [Normal stop](../orchestrator/n3_video0.py#L313-L328) | The host requests removal of its receiver folder. A running service gives no evidence of deletion. |
| [Final cleanup](../orchestrator/n3_adb.py#L57-L90) | An interruption can leave the stop script, encoded copy or `stop_revert.sh.out`. The script keeps `stop_revert.log` if the service check fails. Acknowledgment covers dispatch only. |

The pinned receiver can also create or remove `odji/glasses_start` when a
compatible menu supervisor is already active. The [launcher's Analog Keep
check](../shramko_goggles_link.py#L3932-L3945) can return an empty list when
it cannot check. A future Linux hardware test needs positive confirmation
that the scratch directory is safe to use and no conflicting menu is active.
Preserve any pre-existing files. Verify file cleanup independently of the
screen and button checks before calling a session fully reversed.

### Offline checks before launch and after cleanup

The [recovery process](../tests/n3_display_watchdog.py) inspects a private
Linux test directory while holding the session lock. Before starting the
supervisor it requires readable directories and checks for the receiver
folder, stop helpers and their outputs, `odji`, the menu module and known
analog installation folders. Even an empty receiver folder or a dangling
link at a reserved name blocks startup. The check leaves existing files
alone. A refused start releases the lock because the display is untouched.

The recovery process keeps the original directories open. After shutdown
it reopens the paths without following links and compares their filesystem
and inode numbers. Missing or replaced directories and leftover files keep
the lock held. A fresh process with a new lock still refuses a partial
transfer left in the same tree.

The [tests](../tests/test_linux_n3_watchdog.py) simulate file creation and
removal separately from verification. With x264 and a private NetworkManager
instance, both one-picture runs returned the frame, restarted the simulated
display and restored the network. Only the run that removed `v0.log` and its
directory allowed a retry.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k guard_file
N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py \
  -k 'guard_requires_receiver_release and x264 and single'
```

### File changes during simulated playback

The [PC recovery process](../tests/n3_display_watchdog.py) uses Linux
inotify between simulated staging and the start of cleanup. It watches
the open directories for changes at reserved names. Writes and renames
inside the staged receiver directory interrupt playback, with one
[exception for receiver diagnostics](#receiver-logging-during-playback).
The monitor and supervisor exit share one wait, so a frozen supervisor
cannot prevent detection. Unrelated events do not extend the deadline.

After five x264 pictures returned, a separate process created and removed
a file inside the receiver directory. The guard stopped the supervisor,
waited for the receiver and watchdog to exit, restarted the simulated
display and waited for simulated network rollback. The shared lock
remained held even after the directory was clean.

| Other PC test cases | Result |
|---|---|
| Rewrite a file and restore the original bytes, rename a directory away and back, or briefly create a menu module or stop helper | Interrupted the session and blocked retry |
| Leave a foreign file in the receiver directory | Preserved the file and reported the cleanup conflict |
| Create and remove a similarly named backup beside the receiver directory | No conflict |
| Lose events, fail a read or flood the event queue with unrelated changes | Treated the monitor as unreliable and refused reuse |

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py \
  -k 'guard_active_file or guard_file_monitor or (guard_supervisor_loss and active and x264)'
```

Watches cover direct entries only. The final inspection checks for leftovers
after cleanup. A new guard with a different lock cannot reconstruct events
that left no files. These tests cannot observe an in-memory menu or the
headset filesystem.

### Receiver logging during playback

The [launcher](../orchestrator/n3_video0.py#L280-L286) redirects both output
streams to `v0.log`. The [PC harness](../tests/test_linux_n3_watchdog.py)
passes one newly created log descriptor to the C receiver as stderr. It
keeps stdout for frame returns. Only frame returns count as video progress.

The guard checks that the directory entry and the open descriptor refer
to the same empty file with one link. It holds the descriptor until the
session ends. The guard accepts modification events for this log while
the file size tracks the shared write position. It also watches the file
itself for a second open, metadata changes or a replacement.

During playback the guard checks the deadline again after eight consecutive
reads with only expected log modifications. The final check requires an
empty queue. A separate PC stress run verified 50,000 diagnostic lines
(4,400,000 bytes) from a child process byte for byte.

| PC test | Result |
|---|---|
| One x264 picture | The same log captured decoder startup and the decoded NV12 checksum. Clean shutdown allowed another session. |
| A second process appends, overwrites without growing the file, truncates it or replaces it after five pictures | Each case stopped playback, restored the simulated display and blocked retry. The test preserved the replacement file. |
| Continuous diagnostic output with no picture returns | The supervisor deadline still expired and retry stayed blocked. |

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py \
  -k 'guard_log or (guard_supervisor_loss and log and x264) or (guard_requires_receiver_release and single and x264)'
```

Inotify cannot identify the writer. The model conservatively treats even a
second read-only open during playback as a conflict. It assumes a trusted
receiver with a single inherited output descriptor. The checks do not
establish the integrity of every byte or the behavior of DJI's filesystem.

### Display recovery during startup

The [0600 UI trace](../docs/research/n3/N3_UI_IPC.md#the-resolved-playback-chain)
links normal boot to the DJI display service. Five [archived file records](../docs/research/n3/n3-ui-ipc-evidence.json#L137-L203)
match the 0600 inventory by path, size and SHA-256. Comparing the
[0600 and 0900 inventories](https://gist.github.com/LAP87/6ecf885774d443a606fb3ea6c30c56f7/31f5d8ec59fd41d06b266d9a6128910bf60ea674)
shows identical hashes for `etc/init/init.e3t.rc`, `bin/product_config.sh` and
`etc/init/dji_glasses.rc`. The [boot script](#can-a-power-cycle-restore-the-0600-screen)
`bin/start_dji_system.sh`, application `bin/dji_glasses` and libraries `lib64/libapp_util.so` and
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

### Host loss during a display service request

The [PC supervisor](../tests/n3_display_watchdog.py) allows 200 ms per
simulated status, stop or restart request. The initial status check, stop
and stop confirmation share the startup budget, which can shorten that
wait. Recovery has its own bounded retries even after startup expires.
Before launch, the supervisor checks for a disconnected host even if a
launch byte was already waiting in the pipe or Unix socket.

A timeout ends the wait. The service operation can still finish later.
Only one request may be outstanding per display. If recovery runs out of
retries, the supervisor reports an unconfirmed outcome and retains the
display lock until the outstanding request finishes. A permanently stuck
operation leaves the simulated display unavailable. Once the lock clears,
the next session must obtain a fresh `running` reply. A late reply from
the previous session cannot authorize launch.

The [startup tests](../tests/test_linux_n3_watchdog.py) stall each of the
five calls in turn, from the initial status through restart confirmation.
Each test closes the host connection, checks that the supervisor returns
within one second, and verifies that a competing session cannot start.
Another case delays stop for 80 ms with a 50 ms startup budget. Recovery
waits for the late stop, then restarts the service once and verifies its
state. These are test timings for a simulated service.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'stalled_service or stop_outlasts_startup or host_dies_with_launch'
```

### Host loss during receiver launch

The [PC supervisor](../tests/n3_display_watchdog.py) gives the launcher
one opportunity to create a receiver. It records the process handle as
soon as creation returns and continues watching the host and the original
startup deadline while the launcher finishes.

| Point of interruption | Simulated recovery |
|---|---|
| Before creation starts | Revoke the launch. The old launcher cannot start a receiver when it resumes during the next session. |
| Creation is in progress | Allow 200 ms for a handle. If still pending, report recovery unconfirmed and keep the display locked. If a receiver appears later, stop it and wait for exit before restoring the display. |
| After creation returns | Stop the registered receiver even if the launcher stalls, raises an exception or returns a different handle. |

The [launcher tests](../tests/test_linux_n3_watchdog.py) interrupt both
sides of process creation with host loss, an explicit stop and startup
expiry. They suspend the first receiver to force escalation to `SIGKILL`
and resume the old launcher while its replacement is running. Separate
tests delay the creation call itself and cover both success and failure.
A permanently blocked creation call leaves the display unavailable.
These tests use Linux child processes and a simulated display service.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'stalled_launcher or creation_pending or launcher_fails'
```

### Watchdog with decoded H.264 on localhost

The [C loopback harness](../tests/n3_receiver_stream.h) can report each
decoded frame returned by the simulated display. It writes one byte after
`on_disp_pop` advances the receiver's counter. TCP traffic, decoder input,
queued pictures and buffers reclaimed without a display callback do not
renew the watchdog. This mode is confined to the PC tests.

Run the playback, ownership and shutdown cases with x264 or the Linux NVENC
encoder. They use generated 1080p pictures, FFmpeg software decoding, and
TCP sockets bound to localhost. No monitor sharing or goggles are needed.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'watchdog_h264 and x264'
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'watchdog_h264 and nvenc'
```

All eight pinned cases passed with each encoder on Omarchy, including NVENC on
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

**Limits.** The watchdog has no Android integration. The
[separate process tests](#simultaneous-watchdog-and-sender-failure) cover
watchdog death while the parent survives.
Before hardware use, verify an independent lifetime across USB loss, bounded
service calls, hardware display callbacks, and coordination with both existing
recovery paths. A service reply cannot establish that the display is visible
and responsive. Live video on 0600 remains blocked.

### Threaded frame ownership

The [three extra cases](../tests/test_linux_n3_watchdog.py) use the pinned
receiver's return thread and a PC-only completion handler. The receiver
reports each submission and each matching completion over a private pipe.
The watchdog process starts a separate 0.8-second test deadline when it
sees each submission. Only the matching return clears that deadline.
The parent waits for receiver exit before restarting the simulated display.

| Fault | Result with generated 1080p video on x264 and NVENC |
|---|---|
| First callback delayed until the return thread handles buffer 4 | All ten pictures completed. Buffer 0 became available in time for picture nine. |
| First callback missing | Seven other pictures completed. Picture nine waited for buffer 0. The watchdog reported a callback timeout. |
| Return thread blocked before recycling buffer 0 | Eight callbacks arrived. Picture nine waited for buffer 0. The watchdog reported an idle timeout. |

All three cases confirmed one simulated restart. A separate test keeps
returning buffer 1 every 50 ms while buffer 0 is overdue. The watchdog
still expires buffer 0. Duplicate submissions, unmatched returns and
mixing the two reporting formats end the session as invalid progress.

### One picture without buffer reuse

The [single-picture test](../tests/test_linux_n3_video.py) sends one
generated 1920×1080 H.264 keyframe over localhost. It waits for a submission
to the simulated display while the socket is still open. No second picture
or end-of-stream signal is needed to make the software decoder produce
that first frame. The visible NV12 rows keep the same Adler-32 checksum
through simulated release and match a separate FFmpeg decode.

The [PC receiver](../tests/n3_receiver_stream.h) signals the packet reader's
stop pipe on the first decoder submission, before display callbacks. The
return worker stays alive. Even two keyframes in the same write produce
one submission. With a complete picture the model waits up to 250 ms
after the packet reader stops before initiating release. Extra input or a
disconnect ends this wait early. No second client is accepted.

**The direct one-picture test keeps decoder slot 0 out of circulation.**
The [completion handler](../tests/n3_receiver_completion.h) counts a
matching display return once and leaves the original out of the decoder
return queue. A separate thread reads the Y plane before release and
keeps the pixel pointer. After the simulated plane release and final
close, it reads the UV plane through that pointer. The combined checksum
matches a separate FFmpeg decode, and the slot remains unavailable until
pool cleanup. The [replacement test](#dedicated-last-frame-buffer) still
overwrites the decoder slot deliberately to check its independent copy.

The [independent recovery process](../tests/n3_display_watchdog.py) gives
the one-picture supervisor three seconds, including startup. A retry requires
a clean receiver exit with one observed return, a restored simulated service,
confirmed network rollback and [verified file cleanup](#offline-checks-before-launch-and-after-cleanup).
These are PC test
deadlines, not measurements of headset latency.

| Test with x264 and NVENC | Result |
|---|---|
| Sender keeps the video and control connections open | The receiver initiates release. Returning the original address twice counts once. A retry succeeds. |
| All frames returned, but close fails, leaves another reference or lacks independent driver confirmation | Exit 4 and retry refused. The missing-confirmation case also blocked the replacement and ten-picture tests after all expected returns. |
| Close reports success while the reader still holds the original | The 80 ms reader deadline expires. Exit 4 and retry refused. |
| Release supplies no frame addresses | Buffer 0 stays held. The receiver exits with code 4 and the next session is refused. |
| Sender disconnects halfway through the keyframe | No picture is submitted. The receiver exits with code 5 and the next session is refused. |
| Half a keyframe arrives and the socket stays open | The independent deadline ends the session before the reader's ten-second idle timeout. The listener closes and the next session is refused. |
| Receiver and supervisor both freeze while holding the picture | The recovery process waits for both exits before restarting the simulated display. The missing release confirmation prevents a retry. |

Run with a generated source, localhost video and isolated NetworkManager on Omarchy.

```bash
N3_TEST_NVENC=1 N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q \
  tests/test_linux_n3_video.py tests/test_linux_n3_watchdog.py -k single
```

Eight NVENC runs repeated the two clean direct and burst cases and six
close failures with an isolated NetworkManager instance. Network rollback
alone never permitted a retry. Driver confirmation remains a simulated
input. A real process exit can release mappings even if the receiver
never explicitly frees the pixels. Keeping a slot out of the decoder
queue only prevents reuse while the receiver owns that memory.

**Hardware decision for 0600.** Keep the physical test disabled. The
[bundled receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1043-L1113)
still admits further pictures. Its [startup and exit paths](#display-recovery-during-startup)
cannot guarantee recovery if USB disappears while the stock screen is
stopped. The PC recovery process cannot take over after that loss. A
hardware candidate needs its own one-picture limit, a recovery mechanism
on the headset active before display handoff, and evidence that it can
[release the last frame](#does-display-close-wait-for-callbacks). The
physical decoder may also buffer the first input without producing a picture.

### Keeping a picture after receiver death

The [recovery process](../tests/test_linux_n3_watchdog.py) reserves one
3,346,432-byte Linux memfd before simulated display handoff and prevents
resizing. The [PC receiver](../tests/n3_receiver_stream.h) maps it directly
as decoder output slot 0 and closes its fd. Undersized, resizable and
write-sealed allocations fail before pipeline startup, as does a missing
owner socket for a shared frame.

At the first simulated push, the receiver clears its process-local handle
from a copy of the 816-byte descriptor and sends the slot number and copy
over a private Unix socket. The [owner](../tests/n3_display_watchdog.py) checks every byte
against the fixed 1080p NV12 layout, binds its own mock handle at `+0x20`
and records the new descriptor address as `user_ctx`. It hashes the full
allocation before acknowledging the push. The crash tests stop the receiver
only after that acknowledgement.

The receiver can request a simulated return. The owner counts it once
at the submitted address. A byte-identical copy at a different address
cannot release the frame. Even if the receiver counts a local return and
exits successfully, a missing owner return blocks retry.

After reaping the playback processes, the owner seals the allocation
against writes. For submitted pictures it rechecks the descriptor address,
contents, handle and full allocation hash. It also hashes 1,920 visible
bytes in each of 1,620 NV12 rows, skipping stride padding. The checksum
matches a separate FFmpeg decode for both x264 and NVENC. The truncated
input control instead preserves the slot's initial fill pattern.

| PC outcome | Pixels after exit | Retry after network rollback |
|---|---|---|
| Clean stop with simulated driver confirmation | Match | Allowed after screen and controls checks |
| Receiver killed at first submission | Match | Refused |
| Frozen receiver and supervisor both terminated | Match | Refused |
| No return, or only the receiver counted a return | Match | Refused |
| Foreign handle rejected before submission | Match | Refused |
| All returns counted, driver close unconfirmed | Match | Refused |
| EOF halfway through the picture | Initial fill | Refused |

On uncertain shutdown the owner holds the fd and any submitted descriptor
through rollback and rechecks them when the test runner ends the simulation.
This requires the owner to survive. The Linux write seal checks for writable
mappings and cannot detect a hardware reader. The return is scripted.
The [0600 import paths](#can-another-process-hold-the-same-allocation)
give no guarantee for the lifetime of ION tokens or pending callbacks.

### Dedicated last-frame buffer

The [PC receiver](../tests/n3_receiver_stream.h) can now replace the
single decoded picture with a display-only copy during shutdown. It copies
3,317,760 bytes of NV12 data (2,048 bytes per row, 1,080 Y and 540 UV rows)
and gives the replacement its own descriptor and memory handle. This
models the ownership change in [DJI's live sink](#what-happens-to-the-last-frame-in-djis-0600-software).
It uses host memory and scripted callbacks. It does not model hardware
sync timing, cache coherency or when the driver stops reading either buffer.

The simulated push leaves decoder slot 0 held. Only a matching callback
and the return worker make that slot available. The test then overwrites
both original planes and reads the replacement through its own handle.
The visible pixels still match the checksum from a separate FFmpeg decode.
The replacement never enters the decoder pool or reports a second decoder
completion to the watchdog.

| x264 loopback case | Observed result |
|---|---|
| One keyframe or two queued together | One picture decoded. Duplicate returns of each descriptor counted once. A clean guarded session allowed a retry. |
| Allocation failed, push failed or the original callback never arrived | No decoder completion or overwrite. The receiver exited with code 4. |
| Only the stale original and a different descriptor sharing the replacement handle came back | The original had completed. The replacement stayed held and the receiver exited with code 4. |
| Release failed after reading the replacement handle | The receiver exited with code 4 despite the original completion. |

The [session guard](../tests/test_linux_n3_watchdog.py) refused a retry
in all five failure cases. The receiver frees the replacement on clean
shutdown after the return worker joins. Unconfirmed cases end the PC
process without explicitly freeing held buffers.

**A callback can arrive while the copy is still being read in the model.**
A second thread reads the Y plane and pauses with the pixel pointer.
The release path then processes its batch. When the reader resumes, it
reads the UV plane through that same pointer and delivers a callback.
Semaphores fix this order without depending on a sleep. Both callback
orders produced the checksum from an independent FFmpeg decode.

| x264 shutdown case | Receiver and retry result |
|---|---|
| Only the reader returns the copy, after the release batch | The receiver waited for the reader, accepted the late callback and allowed a retry. |
| Release returns the copy before the UV read | The reader finished, its duplicate callback caused no extra decoder return and a retry succeeded. |
| The reader stays blocked after release returns the copy | The 80 ms join deadline expired. The receiver exited with code 4 and the guard refused a retry. |
| Control disappears while video stays silent or resets | Both readers finished and both receivers exited with code 0. The guard recorded link loss and refused a retry. |
| Control disappears with a silent video socket and a blocked reader | The receiver exited with code 4. The guard refused a retry. |

The [watchdog tests](../tests/test_linux_n3_watchdog.py) close the control
pipe only after the reader pauses. The receiver checks for an open socket
with no data or a TCP reset when the supervisor requests shutdown.
The simulated service restarted in all three link-loss cases. The guard
still required confirmation of a normal receiver exit before allowing
another session. These tests model host loss on localhost. They cannot
establish what the N3 driver does on USB removal or whether its screen
recovers.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py tests/test_linux_n3_watchdog.py -k 'single-copy and x264'
```

### Ten pictures without reusing display memory

The [PC receiver](../tests/n3_receiver_stream.h) stops accepting input
at the tenth decoder submission, even if the sender leaves the socket
open or sends an eleventh picture. Each picture gets a separate display
descriptor, handle and copy of both padded NV12 planes. Ten pictures
represent about 167 ms at 60 fps and use 33,177,600 bytes for display
pixels alone. Before `init_pipeline` opens the simulated ION device or
enables VIDEO0, the PC reserves and writes all [26 buffers](#memory-budget-on-0600).
Slots 1–10 hold display copies, 11–18 hold compressed input and 19–26
hold decoder output. The mock allocator checks the receiver's subsequent
requests against those sizes and hands back the existing buffers.
Each display submission checks the plane sizes and uses its own slot
exactly once. The test checks picture contents and ownership without
timing physical presentation.

Decoder slots 0 and 1 are reused for pictures nine and ten. A paused
reader holds the first display copy across both writes and the release
batch. That batch returns picture ten before nine and includes a duplicate
and a stale address. After the reader finishes and all decoder slots
return, the test overwrites all eight decoder buffers. The ten retained
pictures and the delayed read still match an independent FFmpeg decode.
After the return worker exits, the receiver releases its mapping and
all sixteen input and output buffers.

**The independent owner retains all ten display copies.** In the watchdog
tests, a fixed-size memfd holds ten non-overlapping ranges of 3,317,760
bytes each. The owner binds each range to its own descriptor. A slot can
be submitted only once, even after its return. The owner keeps pictures
one through eight outstanding until it accepts picture nine. It then
receives returns in reverse order, with a duplicate of picture eight.
The final batch requests ten, one, ten and nine. Only ten and nine are
new. A batch with an unknown slot or more than six entries fails before
any return counts.

After the playback processes exit, the owner seals the memory against
writes and checks every submitted descriptor and pixel range. The visible
pixels match an independent FFmpeg decode even on early termination.
On uncertain shutdown it repeats the checks after rollback. This test
never reuses a display range and assumes the owner survives.

| [Watchdog test](../tests/test_linux_n3_watchdog.py) | Result |
|---|---|
| Ten pictures, or eleven offered | Ten completions. The receiver exited cleanly and a retry succeeded. |
| EOF after four pictures | Four completions and exit code 5. |
| Sender goes silent partway through picture nine | Eight completions. The independent three-second deadline stopped the session. |
| Reservation fails at any slot from 1 through 26 | All earlier reservations freed, zero submissions or completions and exit code 4. |
| Startup fails after all 26 reservations | Zero pictures sent to the display, all 26 buffers freed and exit code 3. |
| Picture nine's callback is missing or the release batch fails | Nine or eight completions respectively and exit code 4. |
| Receiver killed after the owner accepts picture nine | Eight local completions and zero owner returns. All nine submitted pictures survived. |
| Receiver reports ten completions and exits successfully while the owner lacks picture nine's return | The stale return for picture one cannot release picture nine. Retry refused. |
| The reader remains blocked after release | All ten completions arrived. The reader missed the 80 ms test deadline and the receiver exited with code 4. |

Every failure prevented a retry. The watchdog stops the simulated stock
service before launching the receiver. Even an early reservation failure
therefore requires a service restart. Across 26 reservation failures and
66 subsequent startup failures, the watchdog observed that restart, waited
for simulated rollback and kept the session locked because receiver release
was unconfirmed. These cases need no video socket.

On Omarchy, separate address-space limits on the ordinary PC receiver
forced real `malloc` failures at each slot. Each time, the receiver freed
exactly the preceding allocations and exited with code 4. All 92 injected
failures passed AddressSanitizer, LeakSanitizer and UndefinedBehaviorSanitizer.

All 20 synthetic x264 and NVENC burst cases passed with a private
NetworkManager instance and virtual adapters. Set `N3_TEST_WATCHDOG_SESSION=1`
to include that rollback check. A separate local run replayed all ten
cases from each of the three keyframes in the
[Liftoff recording](#can-album-index-a-pc-generated-mp4).
All 30 runs matched the expected picture hashes, return order, exit
status and retry decision. The ten cases starting at the first keyframe
also passed with AddressSanitizer and UndefinedBehaviorSanitizer.

In the earlier receiver-only model, a trace of `malloc` and `free` on six
successful replays confirmed that all 26 allocations were released and
no second decoder pool was allocated. The shared model uses a single
mapping for the ten display copies.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'guard_burst or (guard_requires_receiver_release and burst)'
```

The PC can join its own reader. This experiment cannot establish when
the 0600 driver stops reading after shutdown, whether the N3 has enough
free display memory, or whether the stock screen would recover. The
firmware restriction remains in place.

### Startup failures after reserving all 26 buffers

The [watchdog test](../tests/test_linux_n3_watchdog.py) injects one
failure per process into the [receiver's startup sequence](../tests/n3_receiver_pipeline.c).
The PC harness frees the entire reservation even if the receiver requested
only part of it. It also frees exactly the descriptors created before the failure.

| Failed step | Operation | Descriptors freed |
|---|---|---:|
| 1–7 | Open and start ION, open the display, acquire the plane, set blending or register the callback | 0 |
| 8–31 | Request, map or describe an input buffer | 0–7 |
| 32–55 | Request, map or describe an output buffer | 8–15 |
| 56–58 | Open or start the decoder, or create the return worker | 16 |
| 59–66 | Prime one of the eight decoder outputs | 16 |

In 59 cases the receiver had logged successful VIDEO0 setup. Step 7
also deserves attention. Blending has succeeded when callback registration
fails, even though the setup message is absent.

The PC model tracks successful open and acquisition separately. At steps
1–4 it issues neither a release nor a close, even when a failed open leaves
a non-null output. A failed acquisition at step 5 needs only a close. All
61 failures at steps 6–66 need a plane release followed by a close.
These startup cases assume successful cleanup and submit no pictures.

An independent PC trace verified that both ends of the stop pipe closed
and the original 26 pointers were freed in every case. Only the eight
priming failures had a running worker. Each joined it before freeing any
buffer. The bundled receiver exits on startup failure. The explicit cleanup
above belongs to the simulator and cannot confirm physical display recovery.

### Abrupt receiver loss during startup

The [startup crash test](../tests/test_linux_n3_watchdog.py) pauses the
PC receiver after a successful operation, before the next simulated call.
Step 0 follows reservation of all 26 buffers. Step 6 follows blending
and precedes callback registration. Step 66 follows the final decoder
prime. At each pause Linux confirms the receiver has stopped before the
test signals either process through its process descriptor.

| Interruption | Cases | Who restarted the simulated service |
|---|---:|---|
| Receiver killed | 14 | The surviving supervisor observed receiver exit by `SIGKILL`. |
| Supervisor killed with the receiver paused | 14 | The independent guard adopted and stopped the receiver. |
| Receiver killed, then supervisor killed before it could respond | 14 | The independent guard handled both exits. |
| Receiver killed and supervisor frozen | 3 | The guard enforced its three-second deadline after blending, worker creation and final priming. |

In all 45 cases the test observed one service restart, waited for simulated
rollback and refused another session. The receiver never ran normal cleanup.
When the guard took over, both process descriptors indicated exit by the
time the test received the restart notification. The step 6 log still
lacked the VIDEO0 setup message. The guard uses the earlier service stop
request to decide whether to restore the service.

A separate run killed both processes at the other 53 startup points.
Together the runs covered every boundary from step 0 through 66 for
combined loss, with the same restart and retry behavior throughout.

These tests run without a video connection. The simulated service reports
that it is running, but there is no release confirmation or observation
of a physical picture. The session lock therefore stays held.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py::test_guard_burst_startup_death
```

### Service restart after a startup crash

The [restart tests](../tests/test_linux_n3_watchdog.py) kill both the
receiver and its supervisor after blending (step 6), worker creation
(58) or final priming (66). The independent guard then tries to restart
the simulated display service. Each of the six cases runs at all three
points.

| Simulated outcome | Restart attempts | Guard result |
|---|---:|---|
| Service stays stopped | 3 | Display recovery unconfirmed |
| Service starts but every status request fails | 3 | Display recovery unconfirmed |
| Restart acknowledgement lost, fresh status reports running | 1 | Receiver release unconfirmed |
| Service starts on the second attempt | 2 | Receiver release unconfirmed |
| Restart completes after rollback | 1 | Display recovery unconfirmed |
| Running status arrives after rollback | 1 | Display recovery unconfirmed |

The delayed cases hold the request open until rollback finishes. The
first delayed status test exposed an early release of the guard's local
display lock. The shared session lock still prevented another launch.
The [guard and supervisor](../tests/n3_display_watchdog.py) now release
the local lock only when the outstanding operation finishes. A late reply
cannot change the recovery result.

In all 18 cases another process tried to start a session during rollback
and again afterward. Both attempts returned `display busy`. Even a fresh
running status cannot confirm that the killed receiver released its
display buffers. A separate run repeated all six outcomes just after
blending with the supervisor killed and the receiver paused, then with
the receiver killed and the supervisor frozen. All 12 cases produced
the same rollback and retry decisions. These tests make no claim about
a picture on the N3.

The following command also checks rollback with a private NetworkManager
and virtual adapters. The test verifies the original profiles, device state,
IPv4 addresses and routes and checks that no checkpoint remains. Omit the
environment variable to simulate network rollback.

```bash
N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py::test_guard_burst_restart_failure
```

### Memory budget on 0600

**Capacity is unknown.** With the HUD disabled, the
[ten-picture experiment](#ten-pictures-without-reusing-display-memory)
requires **65.17 MiB** for input, decoder output and retained pixels.
The [stream test](../tests/n3_receiver_stream.h) totals the reservations
before pipeline startup. After startup it checks the same total using
the [mock allocator's](../tests/n3_receiver_pipeline.c) tally of the
receiver's requests plus the display copies.

| Buffers held together | Count | Bytes each | Total bytes |
|---|---:|---:|---:|
| Compressed input | 8 | 1,048,576 | 8,388,608 |
| Decoder output | 8 | 3,346,432 | 26,771,456 |
| Retained NV12 copies, 2,048 × (1,080 + 540) | 10 | 3,317,760 | 33,177,600 |
| Total | 26 | | 68,337,664 |

This is a lower bound for this layout. Using decoder-sized allocations
for the copies would bring it to 68,624,384 bytes. The optional HUD adds
two 65,536-byte buffers. The table excludes internal decoder allocations,
driver overhead, other processes and the PC test reader's checksum snapshot.
The PC uses ordinary RAM. Its success cannot establish N3 capacity.

The [verified Assistant cache](#verified-0600-assistant-cache) explains
why a free RAM figure alone would be insufficient. Addresses below are
ELF virtual addresses in build 24631.

* The receiver requests alignment `0x80`, heap ID zero and flags zero.
  In `libduml_hal.so`, `duss_hal_attach_ion_mem` at `0x76b20` connects
  allocation to `0x76f90`. That path converts heap ID zero to the ION
  mask `0xff04` (bits 2 and 8–15). The legacy path in `libion.so` at
  `0x1d70` passes the length, alignment, mask and flags to the driver.
* The decoder's `DWLMallocLinear` at `0x7f690` also requests `0xff04`,
  with alignment `0x800`. Internal requests can compete for the same
  heaps. The mask gives no per-heap capacity or allocation order.
* `duss_hal_mem_query_heap_status` at `0x675d0` reaches `0x78810`.
  Its default path uses the same mask. The query at `0x76590` returns
  two values from the running driver. Their units and relationship to
  the largest available block remain unverified. The separate heap
  address lookup at `0x79850` reads a runtime debugfs file.

The [archive test](../tests/test_linux_n3_archive.py) verifies 4 KiB
pages and a limit of eight contiguous memory areas (`1 + CONFIG_CMA_AREAS`).
The generated configuration gives no CMA size. Neither reconstructed
image contains a plain device tree signature or a `cma=` argument.
The public ION header assigns DMA heap **type** 2, while debug data in
`odcma_drv.ko` assigns 4. Neither enum establishes which heap **IDs**
the mask selects on a running N3.

Keep the live path disabled. The bundled receiver still requests its
input and decoder pools after enabling VIDEO0. Only the PC simulator
reserves their backing memory beforehand. This does not verify that the
N3 can allocate or map those buffers or when the driver finishes reading.

REA records for HAL allocation, heap status, libion and decoder allocation
respectively are `ev_04fa775bf577bc1648ee2d06377bcf5f5e314afe941c99c4400410d30f912208`,
`ev_80ea752c74b53f9f7926b467b99bdbebf8a44cf086bb8a9b50c9adb3cfa1e363`,
`ev_763537e42df0b16cb7835257ddb2649e44de95a6274263b8b2e78c681a51b953` and
`ev_75eeeed7ea066ce7b8bd12f515d582eb63a819b456230f339eaa307c6375267e`.

### Shutdown with outstanding frames

The [shutdown tests](../tests/test_linux_n3_watchdog.py) use FFmpeg to
decode five generated pictures per session, encoded by x264 or NVENC.
When the watchdog
requests shutdown, one picture has completed, three are held by the
simulated display and one is waiting in the mailbox. The
[PC receiver](../tests/n3_receiver_stream.h) removes the waiting picture
before delivering callbacks during simulated plane release. The return
thread stays alive until all confirmed buffers are back. On clean shutdown
the harness joins the worker before destroying semaphores or decoder state.

| Trigger | Observed result |
|---|---|
| Stop request | The six-entry batch contained 3, 1, 3, 0, 1 and 2. Only 3, 1 and 2 were newly completed. A separate callback for the waiting picture was ignored. |
| Host control pipe closed with the video socket still open | The watchdog detected link loss. The receiver drained the same buffers and exited cleanly. |
| Host lost and callback for buffer 2 withheld | The receiver reported an unconfirmed release after an 80 ms test deadline and exited with code 4 without returning buffer 2 to the decoder. |
| Release fails after reading all six handles | No release callbacks were delivered. The receiver retained all three outstanding buffers and exited with code 4. |
| Normal callbacks return all four submitted frames before plane release fails | The receiver exited with code 4 despite balanced frame counts. The session guard refused a retry. |
| All four frames returned before a successful close without explicit release | The receiver exited with code 4 and reported the missing release. |
| All four frames returned before successful explicit release | The release batch was empty. The receiver exited cleanly with the same four frame returns. |
| Close reports success without explicit release or further normal callbacks | No held buffer was recycled. The receiver exited with code 4 and the shared session lock prevented a retry. |
| Reported count of seven | The model rejected the result before reading any handles and reported unconfirmed release. |
| Original decoder address returned instead of the submitted copy | The bytes and memory handle matched, but the address differed. Buffer 2 stayed held. |
| Normal return overlaps release | A separate thread held three addresses across release. After all buffers came back it read the three handles and delivered no duplicate completions. The receiver joined it before freeing memory. |
| Normal return stays blocked | All buffers came back. The reader missed the same 80 ms deadline and the receiver exited with code 4 without tearing down the pool. |
| Only the pending normal callback can return slot 2 | Release supplied 3, 1, 3, 0, 1 and 3. The pending callback supplied 1, 2 and 3. Only 2 was new. All frames returned once and the guard allowed a retry after recovery. |
| The same pending callback stays blocked | Only 3 and 1 completed during release. The receiver exited with code 4 before close and the guard refused a retry. |
| Release fails, then the pending callback returns all three slots | All three completions arrived in order 1, 2, 3. The release error still blocked close and retry. |

When release leaves a frame outstanding, the simulation lets the pending
callback finish before waiting for the decoder to get its slots back.
Both waits share the original 80 ms deadline. Waiting for the decoder
first caused a timeout while the test itself held back the last callback.
These are simulated return orders. We have no trace of that order on 0600.

Each pipe isolation case starts a fresh receiver process after the simulated
service reports running. The first session's late completions remain
readable on its own pipe throughout the second session. The second receiver
finishes release even after its progress reader closes. Each process has
its own memory pool. [Shared session tests](#retry-after-plane-release)
separately check whether a new session is allowed. These tests cannot establish when a real driver stops
using physical memory, or whether the DJI display has recovered after USB
loss. The deadline is for PC testing only.

To repeat just these cases on the Omarchy PC with the NVIDIA encoder enabled, run

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k watchdog_h264_release
```

### Watchdog across a complete session

The [integrated test](README.md#test-the-watchdog-across-a-complete-session)
uses a generated PipeWire monitor, FFmpeg with NVENC, the C receiver with
software decoding and a simulated display. In the first two cases the sender
and watchdog share a Python process. A private Unix socket carries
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
routes and absence of checkpoints.

### Sender process failure

The [crash cases](../tests/test_linux_n3_watchdog.py) run the Python sender
in a separate process. Only that process holds the sending ends of the video,
watchdog and network connections. After a simulated display return, the test
sends SIGKILL to the sender. The watchdog must detect link loss before the
four-second idle deadline. The parent must reap the C receiver and verify a
single simulated service restart. The test also checks that the listener closes and that
the capture helper, GNU timeout and FFmpeg all exit.

On Omarchy with an RTX 3060, the short runs interrupted the sender after
60 returns. The longer runs waited for NetworkManager to report a renewed
120-second checkpoint timeout. Times below run from sending SIGKILL through
the simulated service check, including its 50 ms polling delay.

| Receiver when sender died | Before renewal | After renewal (1,796 returns) |
|---|---:|---:|
| Responsive, exited on SIGTERM | 69 ms | 77 ms |
| Suspended, required SIGKILL after 250 ms | 320 ms | 318 ms |

The isolated network controller survived all four crashes. It saw the
socket close, rolled back and verified the original state and an empty
checkpoint list. In the [separate test that kills the D-Bus client](README.md#test-the-installed-networkmanager-in-isolation),
the adapter returned to its original state after 0.03 seconds. An immediate
retry was refused until the checkpoint expired at 90.04 seconds. A fresh
activation and rollback then succeeded.

### Simultaneous watchdog and sender failure

In the [crash tests](README.md#test-the-watchdog-across-a-complete-session)
the parent owns the simulated display lock and the C receiver. A separate
Python watchdog watches the sender connection and receiver frame returns.
It forwards progress and its final status over a private Unix socket.
If it exits without a status, the parent detects the socket closing.
If it hangs, the parent allows half a second beyond the watchdog deadline
before terminating it. The parent waits for the receiver to exit before
requesting display restoration.

The test sent SIGKILL to the watchdog and then immediately to the sender.
It checked both exit signals and required the parent to detect watchdog loss.
In all four cases the simulated service restarted once, the video helpers
exited, the listener closed and the private network returned to its original
state. These individual timings include the simulated service check.

| Receiver when both processes died | Before renewal (60 returns) | After renewal (1,796 returns) |
|---|---:|---:|
| Responsive | 67 ms | 69 ms |
| Suspended | 309 ms | 309 ms |

The [process tests](../tests/test_linux_n3_watchdog.py) also cover a clean stop,
watchdog death with the sender link open, a suspended watchdog and a failed
service restart. Unconfirmed restoration fails the test session and blocks the
next handoff while the simulated service remains stopped.

These tests require a surviving parent. The following tests kill that parent
and keep a separate Linux process alive to handle recovery.

### Recovery after supervisor death

The [PC recovery process](../tests/n3_display_watchdog.py) takes a shared
lock before it starts the supervisor. It uses Linux's child subreaper
feature to adopt any receiver and watchdog left behind if the supervisor
dies. This also covers a receiver created just before the launcher could
record its process handle. A pipe records whether the supervisor attempted
to stop the simulated display. A display already stopped before the test
is left alone.

After supervisor exit, the recovery process uses Linux process descriptors
to signal its adopted children. It allows 250 ms for normal termination,
escalates to `SIGKILL` if needed and waits for exit before asking the
simulated display service to restart. An unconfirmed exit or service
restart leaves the shared lock held. Only sessions using that same lock
are excluded.

The [supervisor-loss tests](../tests/test_linux_n3_watchdog.py) cover
startup, interrupted process creation, normal shutdown and a previously
stopped service. The video cases send five generated 1080p frames over
localhost using x264 or NVENC. After five display callbacks they kill the
supervisor with the video socket still open.

| Condition | Check |
|---|---|
| Responsive receiver | The receiver exits on `SIGTERM` and the watchdog exits before restart. |
| Suspended receiver | The recovery process reaps the receiver after `SIGKILL`. |
| Restart fails | After three attempts the next session is refused. |
| Restart succeeds but no status reply arrives | Recovery remains unconfirmed and the next session is refused. |
| Service exits during network rollback | A final service check prevents a retry even if both video observations pass. |
| Screen blank, buttons frozen or observation timed out | The shared lock stays held even with a running service. |
| Last picture frozen with responsive controls | Two decoded pictures with the same dark and light halves block a retry with x264 and NVENC. |
| Picture changes to solid white | The left half changes, but the right half stays white. The guard refuses a retry. |

The guard checks network rollback even when service recovery fails. After
rollback, it requests two observations of a simulated moving pattern outside
the menu. Two brightness samples must change from dark/light (16, 235) to
light/dark (235, 16), in order. Both observations must also report a visible
screen and responsive buttons. A missing sample, an unrelated change or a
reply containing only screen and button status keeps the lock held. The
guard checks the service again before allowing another session.

In the video tests a fresh [loopback receiver](../tests/n3_receiver_stream.h)
plays a two-frame 1080p H.264 test clip after the original receiver exits.
The harness prepares the encoder and decoder before acknowledging rollback.
Only then does the guard request each frame. At display submission the
receiver records the PC's monotonic clock in nanoseconds and reads the
brightness at (480, 540) and (1440, 540) from the decoded NV12 image using
the padded row stride. Each sample must fall between its own request and
reply. This check relies on the guard and receiver sharing the same clock
on one PC. The second reply waits for both buffers to return and the test
receiver to exit cleanly. The two requests share a 200 ms deadline. The
single-picture and plane-release tests use this same check once the
original receiver confirms release.

The harness watches the decoder's process descriptor and the guard's
control pipe together. It checks the exit status before forwarding the
second sample. These failures each leave the session locked and
the local test listener closed.

| Failure during the second picture | What the test verifies |
|---|---|
| Decoder stops after writing both pixels | The guard times out while the decoder still holds the buffer. The harness then kills and reaps the stopped decoder. |
| Decoder dies after writing both pixels | The expected brightness values arrive, but the process dies before returning the buffer. The harness discards the sample. |
| H.264 frame ends one byte early | The decoder receives only one complete picture, reports no second sample and exits with code 5. |
| Pixel report ends one byte early | The decoder returns both buffers and exits successfully. The guard rejects the incomplete sample. |
| Correct picture arrives before the second request | The decoder submits both pictures before the first reply. Even if the second reply arrives on time, its timestamp identifies an old picture. |

Run these five cases with both encoders on localhost.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'guard_supervisor_loss and probe'
```

Tests without video still supply scripted observations to exercise missing
and late replies. Screen visibility and button response are simulated in
all cases. The test clip models recovery after
[Gallery exits on timeout](#does-leaving-gallery-confirm-that-live-view-recovered).
It cannot measure the physical screen, prove that the original feed resumed
or distinguish a static scene from a stalled feed without a known reference.

Each video case checks that a competing session is refused, the old
listener closes and a retry succeeds only after confirmed recovery.

```bash
N3_TEST_NVENC=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'test_guard_'
```

The [complete session tests](README.md#test-the-watchdog-across-a-complete-session)
also killed the supervisor after the first checkpoint renewal with a
responsive receiver and a suspended one. Both runs used a private PipeWire
source, NVENC and a NetworkManager instance isolated from the host network.
The test sender refuses to reconnect once the supervisor's listener closes.
Process descriptors confirmed that the capture helper, timeout and FFmpeg
exited. The recovery process held the lock while the virtual adapter still
had its temporary address. Both retries succeeded after the lab verified
the original profiles, device state, addresses, routes and absence of
checkpoints. A separate test withheld rollback confirmation and verified
that another session could not acquire the lock.

With a frozen picture, the same test refused the retry both before and
after checkpoint renewal. In the longer run NetworkManager renewed the
timeout to 120 seconds. The isolated network returned to its original
state with no checkpoint remaining. The simulated display service stayed
up and the buttons responded, but the repeated video sample kept the
session locked.

All five failures in the table also blocked retries before and after
checkpoint renewal. In each run the isolated network returned to its
original state and the test reaped the replacement decoder. In the early
picture case, both buffers returned and the decoder exited successfully.
Only the time of the second sample showed that it was stale.

The recovery process must survive to verify the display and release the
session lock. These checks use a simulated display
and a shared lock on one Linux PC. They do not establish recovery on the
N3 after physical USB loss or a visible return to the normal DJI screen.

### What happens if the frame owner dies during playback?

**The surviving supervisor stops playback and leaves retry blocked.**
The [supervisor](../tests/n3_display_watchdog.py) watches the owner's
Unix socket for a hangup alongside the watchdog's progress messages.
It leaves acknowledgements for the receiver to read. Losing the owner
ends monitoring even if no further picture arrives.

The [owner-loss test](../tests/test_linux_n3_watchdog.py) sends eight
complete pictures and part of the ninth. At that point the receiver
has counted eight local returns and the [owner](#ten-pictures-without-reusing-display-memory)
still holds all eight display descriptors. The test kills the owner
with the video socket open. A separate observer adopts the supervisor
to check its exit without helping it recover.

| Condition | Observed result |
|---|---|
| Responsive receiver | The supervisor stopped the receiver with `SIGTERM` and closed the listener. |
| Frozen receiver and watchdog | The supervisor stopped both processes. The receiver required `SIGKILL`. |
| Simulated display restart fails | The supervisor attempted three restarts and exited with failure. |

In all three cases the receiver and watchdog had exited before the first
restart attempt, within the two-second test deadline. The ordinary idle
timeout is five seconds. Even when the simulated service restarted, the
supervisor reported failure. After network rollback the original lock
blocked a second session in a clean tree. A new lock with the original
tree also failed preflight and preserved the interrupted session's log.

The six x264 and NVENC runs used isolated NetworkManager and virtual
interfaces. Nine additional loopback runs replayed these cases from
each of the three Liftoff keyframes.

```bash
N3_TEST_NVENC=1 N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py::test_guard_frame_owner_loss
```

The owner's descriptor addresses disappear when it dies. Stopping the
remaining processes cannot confirm a final hardware read. These checks
require a surviving supervisor and cannot block a new launcher that has
neither the original lock nor the session directory.

### Can the receiver stop if both the owner and supervisor die?

**The PC receiver stops on its own while waiting for a connection or
reading video.** In the [shared frame tests](../tests/test_linux_n3_watchdog.py)
the owner and supervisor each hold a copy of one end of a private Unix
socket. The receiver inherits only the opposite end. Closing the last
copy wakes the receiver even when the sender leaves the TCP connection
open and sends no more data.

The [loopback receiver](../tests/n3_receiver_stream.h) checks the socket
before startup and watches it while waiting for the first connection.
During playback it uses the existing wait for a replacement client.
The receiver log can therefore say `client replaced` before the final
`supervision lost, release unconfirmed` message. No new client takes over.

The test suspends the owner, kills the supervisor and then kills the
owner. This order prevents either process from stopping the receiver.
After eight pictures, the sender pauses at one of three points.

| Last bytes sent | Result |
|---|---|
| End of picture eight | The receiver exited without waiting for the next length header. |
| Two bytes of the next header | The incomplete header did not block shutdown. |
| Whole header and five payload bytes | The receiver exited even with the watchdog killed too. |

All six x264 and NVENC cases exited with code 4 within two seconds of
owner loss. The listener closed and isolated NetworkManager rolled back.
The original lock and the leftover session directory each blocked a
retry independently. Nine Liftoff replays from three keyframes also
passed with AddressSanitizer and UndefinedBehaviorSanitizer enabled.

```bash
N3_TEST_NVENC=1 N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'shared_receiver_before_connection or (guard_frame_owner_loss and both)'
```

**Without a separate observer, the simulated display service stayed stopped.** Neither supervisor
survived to restore it or confirm frame release. The receiver must be
able to run and reach its socket checks. These tests cannot establish
recovery from a blocked driver call or safe hardware shutdown on 0600.

### Can an independent observer restart the service after both supervisors die?

**Yes in the PC model, with retries still blocked.** The [observer](../tests/n3_display_watchdog.py)
starts recovery only for an active test session that stopped the simulated
display and delivered eight pictures. It has two seconds in total to verify
four distinct exits through Linux process descriptors. Both supervisors
must have died by signal. The original session lock must still be held.
The observer then seals the shared frame storage against writes before
asking the simulated service to restart. It leaves the lock and log intact.

| Failure during playback | Observed result |
|---|---|
| Both supervisors die between pictures or during a payload | The simulated service reported running after one request. |
| Both die during a header and the first restart fails | The second request succeeded. |
| Receiver suspended or a writable mapping survives | No restart request. The test resumed the suspended receiver after the deadline for cleanup. |
| Service never starts or status replies disappear | Three attempts ended with recovery unconfirmed, including when the service was running without a reply. |

The [seven cases](../tests/test_linux_n3_watchdog.py) passed with both
x264 and NVENC and isolated NetworkManager rollback. The test runner
held the same memory file open through rollback and two refused retries.
All eight pictures matched a separate FFmpeg decode byte for byte after
removing row padding. All seven cases also passed from each of three
keyframes in the saved Liftoff clip with AddressSanitizer and
UndefinedBehaviorSanitizer enabled.

```bash
N3_TEST_NVENC=1 N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k 'guard_orphaned_display or orphan_restart_requires or guard_frame_owner_loss'
```

**0600 remains blocked.** The observer runs on the PC and controls a
simulated service. A retained memory file preserves pixels, but the dead
owner's descriptor addresses disappear. A write seal cannot tell when
the hardware finished reading a frame. This test cannot confirm a visible
DJI screen or restore the headset over a disconnected USB cable.

### Can explicit plane release and close confirm shutdown?

**The 0600 HAL exports both calls, but their return codes cannot certify
shutdown.** The [pinned receiver](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c#L1341-L1360)
loads neither. The [PC model](../tests/n3_receiver_stream.h) exercises
explicit release after stopping new submissions and removing the waiting
picture. It checks all frame returns and the release result before
attempting a final display close. A release error or a held frame stops
the sequence before that close.

In the five-picture tests below, all four submitted buffers returned
and the simulated plane release succeeded. The watchdog still had to
distinguish these [close outcomes](#does-display-close-wait-for-callbacks).

| Simulated close | Instance after the call | Retry after rollback |
|---|---|---|
| Error | Retained | Refused |
| Zero with another reference | Retained | Refused |
| Zero without independent driver confirmation | Cleared | Refused |
| Zero with driver confirmation but a blocked return reader | Cleared | Refused |
| Zero with driver confirmation and no active readers | Cleared | Allowed |

The driver confirmation is a test input. Neither controller close nor
[device close](#can-closing-the-device-confirm-the-last-frame-was-released)
supplies it on 0600. In the blocked case a real PC thread held
three descriptor addresses beyond the mock close and missed the join
deadline. Each failure exited with code 4 before normal pool cleanup.
The [watchdog tests](../tests/test_linux_n3_watchdog.py) also repeated
the four failures and a clean stop with x264 and an isolated NetworkManager
instance. Restoring the PC network could not clear an uncertain display
state. This leaves live shutdown on 0600 unverified.

### Retry after plane release

For the [plane release model](#shutdown-with-outstanding-frames), the
[recovery process](../tests/n3_display_watchdog.py) requires a separate
confirmation from the supervisor after the receiver exits cleanly. The
supervisor writes that confirmation on the same private pipe used to
record the display stop. The recovery process checks the pipe and
supervisor exit status before unlocking. It still checks network rollback
when the confirmation is missing.

| Five-picture session | Retry with the same lock after service restart and network rollback |
|---|---|
| Late reader finished and receiver exited cleanly | Allowed |
| Reader still active after all returns | Refused |
| Matching memory handle at a different address | Refused |
| Close alone with three frames still held | Refused |
| All frames returned, then close alone or a failed release | Refused |
| All frames returned, then explicit release succeeded with an empty batch | Allowed |
| Supervisor died after clean receiver exit, before confirmation | Refused |

The [tests](../tests/test_linux_n3_watchdog.py) simulate rollback by default.
To repeat with x264, NVENC and a private NetworkManager instance that
verifies its original profiles, addresses, device state, routes and checkpoints, run

```bash
N3_TEST_NVENC=1 N3_TEST_WATCHDOG_SESSION=1 .venv/bin/python -m pytest -q tests/test_linux_n3_watchdog.py -k test_guard_requires_receiver_release
```

The pinned receiver has no equivalent release confirmation. Its separate
process-loss tests check process exit and service recovery only.

## Offline startup and recovery checks

On 64-bit Linux with a C compiler, run these checks from the checkout without connecting the N3.

```bash
.venv/bin/python -m pytest -q tests/test_linux_n3_video.py -k 'receiver_frame_ownership or bundled_receiver_session or bundled_receiver_pipeline'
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
layout expected by the receiver. The [0600 comparison](#0600-decoder-and-display-interfaces)
checks key fields independently against firmware code.

The mock now checks every byte of the 80-byte open and 48-byte start
requests against independently constructed values, including the callbacks,
pool pointer, alignment, no-reorder option and zero-filled fields. It verifies
all 16 mappings before decoder open. Five temporary source variants changed
an open padding byte, a start padding byte, scale width, an extra flag or
the trailing word. All passed the earlier mock and failed this check.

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

Run all nine cases from the checkout on Linux with a C compiler. Allow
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
| Reconnected encoder omitted the picture parameter set | The second connection completed its greeting. The sender refused the incomplete keyframe. Only the first connection submitted a picture. The simulated service and network cleanup ran. |
| Interrupted during startup, a partial frame or the reconnect wait | The receiver closed without requesting restoration. After startup cancellation, the simulated host attempted restoration and checked the service before network rollback. |

The reconnect cases use the Linux recovery sender with synthetic H.264 framing.
They interrupt the connection just before the second frame. All three outcomes
exercise the host's simulated restore, service check and network rollback.
The receiver's restore decision and host actions are observed separately.
These measurements exclude hardware decoding, physical USB loss detection and
the time for the DJI screen to return. They cannot establish how two real
restoration attempts would interact.

### Does the recovery sender preserve the encoded flight?

On Omarchy we fed the saved Liftoff recording to both FFmpeg output
profiles using the RTX 3060. The reference used the Windows sender's
NVENC output arguments with the same local NV12 input as the Linux test.
Both encodes produced 360 distinct pictures. Only the first 141 decoded
picture hashes matched between the two encodes. Switching just the frame
timing mode reproduced the raw stream. Enabling global headers on the
raw encode and repeating the headers at keyframes reproduced all 360
decoded pictures and the coded slices from the FLV encode.

The [regression test](../tests/test_linux_n3_video.py) isolates packaging
by taking **one** H.264 stream through FLV, the recovery sender's framing
and the local reader without re-encoding. All 360 decoded NV12 hashes
matched the original in order. The test also runs on generated x264 data
without a recording or GPU. It checks decoded content, allowing the
access unit delimiters to differ.

We also [replayed the saved flight](README.md#rehearse-recovery-with-a-saved-liftoff-flight)
at source rate with an encoder exit, a simulated disconnect and a decoder
refusal. In three runs the PC display model received 295, 295 and 296 of 300 pictures.
Three or four pictures waited for a keyframe and were discarded. One
picture was deliberately rejected. The remaining difference was zero
or one picture in transit at disconnect. The service check and network
rollback used test doubles.

Each new encoder must start with an IDR. The sender checks for the two
parameter set types in order before the IDR slices. This structural check
cannot verify their contents or how the N3 decoder will interpret them.
Four queued requests previously exhausted all retries before the next
picture. One fresh IDR now covers requests received while it is pending.
Invalid requests still fail immediately. Partial FLV output and control
traffic share the current picture's deadline.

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
received a [0900 playback report](#runtime-evidence) on December 22.
The [0600 cache](#verified-0600-assistant-cache) independently answered the
checksum, export and direct decoder dependency questions. The
[threaded frame tests](#threaded-frame-ownership) and
[shutdown tests](#shutdown-with-outstanding-frames) cover lost callbacks,
blocked readers and workers, and [when to refuse a retry](#retry-after-plane-release)
on the PC. The [startup checks](#host-loss-during-a-display-service-request)
bound display service waits. The [launcher tests](#host-loss-during-receiver-launch)
cover host loss before, during and after process creation. The
[independent recovery process](#recovery-after-supervisor-death) covers
supervisor loss during a full local session after checkpoint renewal and
[failed or delayed service restarts](#service-restart-after-a-startup-crash)
after a startup crash.
The [host network helper](n3_network.py) also checks for leftover addresses
and its checkpoint before reporting successful rollback.

On 2026-12-22, after the Assistant refresh, revision `5ac089b0` identified
one N3 at 480 Mbit/s on Omarchy. The PC video checks passed. The
`rndis_host` adapter had carrier, but DHCP finished without an IPv4 address.
The firmware version in this report came from the owner.

```bash
python linux/n3_linux.py --report --n3-firmware 01.00.0600
```

The [temporary network test](README.md#temporary-n3-network-test-on-omarchy)
verified `192.168.60.1/24` on the PC and rolled back before the separate
`--ping-test`. The N3 at `192.168.60.2` answered all three pings in
0.165–0.352 ms (mean 0.264 ms). After each test, independent checks matched
the profile IDs, active devices and default routes to the pre-test snapshot.
Carrier stayed up with no temporary address, subnet route, profile or
checkpoint left. No video was sent to the goggles.

The [one-picture test](#one-picture-without-buffer-reuse) avoids reusing
the original frame. The [separate copy test](#dedicated-last-frame-buffer)
checks that the display copy survives reuse after a simulated return.
The [stock live sink](#what-happens-to-the-last-frame-in-djis-0600-software),
[panoramic sink](#do-other-stock-display-clients-confirm-release)
and [compositor queue](#does-the-stock-display-engine-confirm-frame-release)
check descriptor identity. Their callbacks, the
[camera sink's completion flag](#does-the-camera-display-confirm-its-last-frame-or-a-successful-stop),
[display sync signals](#can-a-display-signal-confirm-the-last-hardware-read),
the [ION notification](#can-the-ion-memory-callback-confirm-frame-release),
the [DMA-BUF interfaces](#does-0600-expose-a-display-fence),
[output pattern controls](#can-a-built-in-pattern-release-the-last-frame),
[stock display tests](#do-the-0600-display-tests-show-how-to-release-the-last-picture),
[display diagnostics](#can-display-diagnostics-confirm-a-frame-return)
and [stock log messages](#can-a-stock-support-log-prove-a-frame-was-released)
all leave the final hardware read unconfirmed.
The [read-done interrupt definitions](#can-a-read-done-interrupt-identify-the-last-use-of-a-buffer)
separate video reads from refresh but leave frame retirement unresolved.
The [0600 kernel build](#which-kernel-contains-the-0600-display-driver)
narrows the missing evidence to the matching display driver or a documented
driver contract. Does each normal or release return preserve the submitted
`user_ctx` address? What guarantees the last access to each descriptor and
its memory handle, including on a failed release? Until those questions are
answered, keep descriptor copies confined to the PC model. The
[stock compositor](#can-the-stock-compositor-own-a-copy-of-each-frame)
can queue an output without drawing the submitted picture and still
uses the same display shutdown path.

The [stock playback test](#stock-playback-on-the-owners-n3) established
normal playback and menu response on the owner's N3 before and after a
power cycle. [Gallery can exit on timeout](#does-leaving-gallery-confirm-that-live-view-recovered)
without confirming a new frame. Keep the firmware restriction until there is evidence for live H.264 playback from the PC
and return of the normal DJI display after a clean stop, failed startup, USB
interruption and restart on 0600.

| Work | Rough estimate for one developer | Starting assumption |
|---|---|---|
| Compare the two releases' exports and linked dependencies | Half a day to one day | Versioned library files or complete export and dependency lists are available. |
| Connect the existing Linux capture, temporary addressing, session and stop logic | 3–5 days | A supported receiver and session interface already work on the target firmware. |
| Verify playback and recovery on the N3 with Liftoff and Uncrashed | 2–4 days | A working integration and safe recovery procedure are available. |

These are planning estimates. The time to obtain or adapt a compatible 0600 receiver
is still unknown. A new decoder or display implementation would require a fresh estimate.
