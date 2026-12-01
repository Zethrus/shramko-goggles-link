# Goggles N3: offline analysis of the 0600 firmware archive

Research date: 2026-11-30. **No complete stock PC-video input path was established.**
The [subsequent bounded follow-up](N3_STOCK_FOLLOWUP.md) traces the network player and disabled
DLNA mode, compares 0900/1000 archives, and still finds no qualifying stock USB input.
The Goggles 2 simulator protocol has a real parser in this archive, but its associated media
work mode is disabled and its implementation library is a stub. That is stronger evidence
than an unsuccessful USB write, and does not justify a forced simulator/video experiment.

The first milestone remains live Windows application video over USB on an **unmodified** N3.
No further requests were sent to the goggles during this investigation. The owner was told
they could power the goggles off; their subsequent power state was not measured.

## Artifact identity and applicability

The input was the publicly downloadable
[0600 archive](https://aerotab.ru/hackdji/firmware/ddd-6706-zv300-01-00-0600), retrieved through
that page's download link on 2026-11-30. The final download host was
`dji.storage.yandexcloud.net`, a third-party mirror, not a DJI domain.

| Artifact | Observed identity |
| --- | --- |
| Archive | `V01.00.0600_zv300_dji_system.bin`, 212,264,960 bytes |
| Archive SHA-256 | `2b6091f730f9e002e5dcabb92dea8b2e3a79ad867da6352ded72e3ba94c668ef` |
| Manifest | Device `zv300`, formal release `01.00.0600` |
| Manifest IMaH version bytes | `01.00.06.00` when formatted as four two-digit decimal components |
| E3T module | `zv300_2805_v10.00.50.35_20251024.ar0.pro.fw.sig` |
| Android build | `e3t_zv300`, build `24631`, Android 9 |
| Strings in the archived `dji_sys` | `Oct 24 2025` and `12:45:48` |
| Earlier live N3 reply | `E3T ZV300 AC Oct 24 2025\|12:45:48` |

The archive itself explains the two version spellings and is consistent with the owner's
`01.00.06.00` reading and the live build string. **It is not a dump of the owner's device.**
No full installed-version query or comparison of installed files was performed.

The archive hash matches the mirror's published hash. The three outer IMaH payload SHA-256
fields also match their bytes. DJI signatures were not authenticated; neither the mirror's
label nor these checks establishes manufacturer authenticity. Conclusions below are about
the inspected bytes, with the observed build match as supporting applicability evidence.

Detailed hashes, file sizes, tool versions, function locations, and retained evidence IDs are
in [n3-firmware-0600-evidence.json](n3-firmware-0600-evidence.json). Firmware, extracted DJI
code, and decompilations remain in ignored local `work/n3/firmware-0600/` and are not published.

## Findings

### 1. A simulator stream parser is present

`/system/lib64/libMediaSimulatorLinker.so` contains substantive code:

- `SimulatorLinker::inputResourceInit` registers command set `0x0b`, command `0x53` with a
  supplied event-client handle, and installs `receive_simulator_stream` as its callback.
- `checkMbEvent` checks the message length against a 32-byte stream header plus the declared
  stream length.
- `processSimulatorStream` assembles fragments, tracks sequence/timestamp fields, and submits
  a completed buffer to `MbPipeLinker::sendBuffer`.

This corroborates the command and framing family in the pinned
[Goggles 2 protocol](https://github.com/Ammaar-Alam/goggles-bridge/blob/b307f4d08f3c361a5b823094d487328dd7d08738/docs/PROTOCOL.md).
It does **not** establish that stock N3 startup creates this linker, registers it on the USB
route we tested, allocates a decoder pipeline, or connects that pipeline to the display.
The parser's internal event structure is not itself a complete USB packet specification.

The archive also includes `simulator_test.sh`, whose own banners identify it as a **ZV900**
test. It starts local processes, sends simulator commands, and checks another processor.
It was read as a legacy artifact and was never executed. Its presence is not an N3 test result.

### 2. The media work mode is disabled and its library lacks the implementation

`/system/etc/dji_media_service.json` declares:

| Mode | `supportable` |
| --- | --- |
| `liveview` | `true` |
| `local_playback` | `true` |
| `simulator` | `false` |
| `hdmi_dp_in`, `wifi_cast`, `wifi_sink`, `wifi_liveview`, `dp_sink`, `uvc_only`, `remote_playback`, `dmp` | `false` |

The default work mode is `liveview`. The documented app-liveview feature is an output path;
these configuration values do not establish an incoming PC stream.

Static tracing connects this configuration to the mode machinery:

1. `MediaServiceConfig::loadConfig` parses the simulator section into the field returned by
   `supportSimulator`.
2. `WorkModeManager` calls `createWorkMode(10)` only when `supportSimulator()` is true.
3. Its mode table maps mode 10 to `libWorkModeSimulator.so` and the
   `createWorkModeSimulator` factory. Its loader uses `dlopen` and `dlsym` to obtain it.
4. The shipped `libWorkModeSimulator.so` is only **3,848 bytes**. Its `.text` section is
   **12 bytes**, containing `__on_dlclose` cleanup. Its dynamic symbol table has no defined
   factory export; specifically, it does not export `createWorkModeSimulator` or
   `destoryWorkModeSimulator`. Ghidra independently found cleanup/PLT functions only.

Thus the library name and protocol parser do not amount to a working simulator display
backend in this build. Changing a configuration flag alone is not an evidenced solution,
and changing files would violate the stock-only requirement in any case.

The archived `dji_sys` imports `stop_simulator_linker` and `destory_simulator_linker`; the
inspected caller uses them during `sys_platform_zv900_deinit` when a stored handle is non-null.
That cleanup reference does not demonstrate an initialization path. No supported stock
activation sequence was recovered from this investigation.

### 3. The media-player lead has not exposed a stock PC input

The archive includes `libOmxFFNetDemuxer.so`, with network-demuxer and content-URI symbols.
This is a useful residual lead, not proof that a host can request URL playback.

The examined player client uses Android Binder. `start_player_service` instantiates
`DjiMediaPlayerService` and starts its Binder thread pool. In `libDjiMediaPlayerServer.so`,
the traced `RxPlayerCtrl::setDataSource(char const*)` branch handles a `v1://` remote-file
reference and extracts a numeric file index. `MediaDussEvent::SetPlaybackSource(int)` sends
that index **outward** to peer `0x0100` using message ID `0x0002007b`.

That particular command is not an inbound H.264 stream or an arbitrary URL setter. The
investigation did not establish a USB-to-Binder path that would let the PC start a live stream
on the N3. It also did not exhaust every player, display, or DUML handler in the firmware.

### 4. The third-party N3 streamer supplies its own receiver

Source review at E420Z commit `1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9` found:

- [Host setup](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/app/n3live.py#L128)
  requires root and a mod loader, installs modules under `/vendor`, and starts a patched UI.
- [Receiver implementation](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/mods/h264/h264live.c#L1045)
  creates TCP port `5572` inside the injected module. It is not evidence of a stock listener.
- The module calls the native `vc8000d` decoder and display path. The project's testing claim
  applies to firmware **0900**, not this inspected 0600 build.

This provides a hardware/decoder research reference. Its installation and runtime changes
remain excluded from this port. No upstream program or on-goggles executable was run.

## Method and verification limits

- The outer archive is TAR containing three IMaH modules. A bounded local parser checked
  header/chunk ranges and payload digests using the layout in pinned
  [dji-firmware-tools](https://github.com/o-gs/dji-firmware-tools/blob/962a13c13c202f38ce3ca63f752c6db81429ed60/dji_imah_fwsig.py#L512).
  All three outer encryption-key fields are empty. The E3T chunk contains an ordinary ZIP.
- REA 6.8.0 inventoried and extracted the ZIP with its integrity policy set to `fail`:
  15 entries, no integrity contradictions. The outer TAR was handled with Python because
  REA's artifact opener did not accept it; no additional extraction packages were installed.
- Existing Brotli support decoded the system/vendor block payloads. Transfer-list v4
  commands were restricted to `new`, `zero`, and `erase`, with checked ranges and exact
  consumed-data lengths. Reconstruction used 4,096-byte blocks, consistent with
  [Android 9 recovery](https://android.googlesource.com/platform/bootable/recovery/+/android-9.0.0_r1/updater/blockimg.cpp).
  Unwritten/discarded blocks were zero-filled locally. The images are reconstructions,
  not byte-exact device partition captures.
- `e2fsck -fn` passed for the system image. The vendor image reported an inode-bitmap padding
  inconsistency (exit 4); it was not repaired. Every code/configuration finding above comes
  from the **system** image. No clean vendor-filesystem claim is made.
- `debugfs` read selected files from local images without mounting them or opening a device.
  `readelf` and Ghidra 12.1.4 provided static evidence. Neither establishes runtime reachability.
  Ghidra addresses in retained evidence use a `0x100000` load base; the JSON also records
  ELF-relative virtual addresses to make follow-up independent of that choice.
- All REA sessions were exported and closed. No Windows streaming, N3 video display, USB
  throughput, decoder limits, or new live Goggles 3 regression was tested in this phase.

## Decision and the remaining gate

**Do not proceed to simulator activation, forced video, firmware updates, or a Windows N3
sender on the evidence gathered so far.** The Stage 2 outcome is: no suitable stock input
has been established. The known simulator route has concrete obstacles in this archive.
This is not a proof that all undocumented stock routes or all N3 firmware are impossible.

Further useful research must identify a specific existing entry point that accepts host video
or a live-stream URI, trace its activation and decoding/display path, and establish applicability
to the owner's build. The unresolved media-player/USB boundary is a possible research target;
the network-demuxer filename alone does not pass this gate. New evidence should lead to a bounded,
reviewable experiment before any additional device command is sent.

If such a route is found, the existing plan still applies: a visible test picture and moving
counter first, then a separate Windows backend using the Windows host's RTX 3060/NVENC capture path,
then reconnect and sustained-playback checks. Head tracking remains deferred. Until then,
the fork's delivered functionality is model safeguards and diagnostics, not N3 streaming.
