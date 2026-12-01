# Goggles N3: the two remaining stock-video leads

Research date: 2026-11-30. This continues [the first 0600 investigation](N3_FIRMWARE_0600.md).
The owner authorized another offline pass through the media-player path and other N3
firmware archives, plus an assessment of rooting risks. **No goggles command was sent.**
Root, ADB enablement, installation, configuration changes, and firmware updates remain
outside the approved scope. The goggles can remain powered off.

**Result: neither lead established live PC video over USB on an unmodified N3.**
There is real network-playback code, including a DLNA work mode, but the investigated stock
configuration does not instantiate that mode. The two newer archives retain the same missing
simulator backend. This is a bounded negative result, not proof that every undocumented
route is impossible.

The evidence index is [n3-stock-followup-evidence.json](n3-stock-followup-evidence.json).
It records artifact hashes, 27 decompiled function references, and nine retained local
evidence bundles containing 39 records. Proprietary binaries and decompilations remain in
ignored `work/n3/`; only findings and identifying metadata are published.

## Lead 1: stock media-player input

### A functioning network-source implementation exists

The earlier network-demuxer filename was a lead. The follow-up established a deeper chain
in the inspected 0600 archive:

1. `libDjiMediaPlayerServer.so` implements the Android Binder player service. Its
   `BnDjiMediaPlayer::onTransact` reads a string for the data-source operation.
   `Client::setDataSource(char const*)` forwards that string to its player object.
2. `DjiPlayerFactory::createPlayer` selects `OmxPlayerDriver` for player type 1 and
   `RxPlayerCtrl` for type 2. These are different paths; the previously traced `v1://`
   remote-file/index path is not the only player implementation.
3. In `libOmxPlayer.so`, `OmxPlayerDriver::setDataSource` recognizes `http://`, `rtsp://`,
   `rtmp://`, `udp://`, and `tcp://` strings as network sources, bypassing the ordinary
   local-file existence check. Recognition does not prove each protocol works at runtime.
4. `OmxPlayer::initSource` selects `OMX.dji.net_demuxer.http` when `isNetSrc()` succeeds.
   `onSetDataSource` passes the content URI into the OMX source and handles an unknown
   duration as a live broadcast. `setupVideoPipeline` builds and links the video graph.
5. The shipped `player_cfg.json` describes video decoding and a default `lcdc0_dsi` output
   at 1920×1080. These are configuration declarations, not measured N3 stream limits.

Useful Ghidra locations: player factory `0x10f690`; Binder dispatcher `0x10d8a0`;
player-driver setter `0x187850`; source selection `0x14bb30`; video graph `0x160110`.
Addresses include the `0x100000` analysis load base; ELF-relative addresses and file hashes
are in the evidence index.

**The missing step is external control.** Binder is an internal interface on the goggles.
Finding a callable player method does not provide a command that the Windows host can send through
the stock USB interface to invoke it.

### The examined UI entry is local file playback

`dji_glasses::gs_select_file_to_play` (`0x11dd90`) records an SD-card playback event and calls
`gls_player_play_file`. In `libapp_util.so`, that wrapper queues
`PlayerManager::setSource`; `doSetSource` resets the player, sets its source, and sets up
the pipeline. This explains how the normal UI reaches the player. The inspected callers
did not expose an ordinary USB command carrying an arbitrary URL.

Direct-call searches are not an exhaustive audit of function pointers, callback tables, or
all DUML handlers. The conclusion is **no recovered USB-to-player bridge**, not proof of its
absence everywhere. The archive also contains a local `dji_playerclienttest` executable;
its existence and command-line strings do not give a stock PC permission to execute it.
It was not run.

### DLNA is implemented, but the stock activation path is blocked

`libWorkModeDmp.so` is substantive code, unlike the simulator stub:

- `DmpWorkMode::start` (`0x104f00`) creates a `MediaRenderer` through `libdlna_cast.so`.
- `startPlayer` and `checkOrPreparePipeline` pass a supplied URI to the player, prepare it,
  and start playback (`0x105e40`, `0x106cf0`).
- The UI-side `DLNAManager::processCmd` inspected in `libapp_util.so` handles a stop request;
  it is not an arbitrary URI setter.

The obstacle is specific and traceable:

1. `/system/etc/dji_media_service.json` has `modes.dmp.supportable = false`.
2. `MediaServiceConfig::loadConfig` stores that Boolean at offset `0x37`;
   `supportDmp()` (`0x13b1e0`) returns that same field.
3. `WorkModeManager` creates mode 11 only if `supportDmp()` returns true.
4. `handleMessageByWorkMode` (`0x11d790`) switches among existing mode objects. A missing
   object produces an error; it does not lazily load the disabled implementation.
   The recovered direct caller of `createWorkMode` is the constructor.

Consequently, sending a speculative mode-switch request is not supported by this evidence.
Editing the flag would both violate the unmodified-device requirement and write the verified
system partition. It is not a proposed workaround. No network listener, live DLNA session,
or successful URL playback was observed on the owner's goggles.

**Lead 1 disposition:** network decoding is a real capability of the shipped code, but the
stock host-access and activation requirements remain unmet. No device experiment is proposed.

## Lead 2: firmware 0900 and 1000

Two publicly available archives were compared offline with 0600:

- [0900 mirror](https://aerotab.ru/hackdji/firmware/ddd-6768-zv300-01-00-0900), corresponding to
  the firmware tested by the E420Z project: `V01.00.0900_zv300_dji_system.bin`,
  SHA-256 `21e352920cecd774b3cf4d7cb9d62e9c6b3148b8613e76a0ba6d71eacd3d59e0`.
- [1000 mirror](https://aerotab.ru/hackdji/firmware/ddd-6864-zv300-01-00-1000):
  `V01.00.1000_zv300_dji_system.bin`,
  SHA-256 `bcece3f22a24ef3d0d1eb2fbc57fa8687c3a176458e6250ade26ee46b631040b`.

Both archives downloaded from the third-party `dji.storage.yandexcloud.net` host. Their
hashes match the mirror's published values. All three outer IMaH payload digests matched
in each archive; the relevant payloads are plaintext. **DJI signatures were not authenticated.**
These are archive comparisons, not installed-device measurements or upgrade recommendations.

Selected ZIP members were read with CRC verification. A bounded local helper reconstructed
only the system partitions from Brotli data and v4 transfer lists containing `new`, `zero`,
and `erase` commands. Both reconstructed system filesystems passed `e2fsck -fn` with exit 0.
Discarded/unwritten regions were zero-filled locally; these are not byte-exact device dumps.
No vendor image, updater, or native firmware program was executed in this comparison.

### The simulator obstacle is unchanged

In **0600, 0900, and 1000**, `libWorkModeSimulator.so` is the exact same 3,848-byte file,
SHA-256 `2278a70ffe5161f9ced09c0efec2b6c5c6a90c844a40ad838590b8ff191e5fc5`.
It still has a 12-byte `.text` section and no defined dynamic factory export.
`libMediaSimulatorLinker.so` is also byte-identical across the three archives.
All three configurations disable simulator, DMP, Wi-Fi casting/sink, HDMI/DP input,
and UVC-only modes. Therefore these newer releases do not repair the known simulator path.

### The new remote-playback mode is not a demonstrated PC receiver

0900 and 1000 enable `remote_playback` and contain `libWorkModeRemotePlayback.so`, which is
absent from the 0600 library inventory. This was investigated rather than treated as a
positive result based on its name.

In 0900, `RemotePlaybackWorkMode` (`0x110f90`) creates a `LiveviewObjectMainStream` using
`/system/etc/latency_first_lvpipe.json`. That pipeline's input is
`OMX.dji.video_reader.wlvdec`, with `wl_port_id: 0`, connected through a splitter to the
`extra_blending` display sink. The corresponding `WlVdecSource::init` (`0x10cec0`) creates
a DUSS WL channel. This is a liveview pipeline, not the arbitrary network-URI player
traced above. Its mode message handler returns without implementing a URI setter.

The pipeline JSON also contains USB identifiers, but these are **not proof of an external
PC input**: its declaration names `2ca3:1020`, interface 3, while the owner's observed
PC-facing device is `2ca3:0020` and the approved identity exchange used interface 4.
The investigation did not trace these configuration fields to an accessible PC transport;
their physical topology and any alternate routes remain unresolved.

The 1000 pipeline JSON is byte-identical to 0900. The `.text`, `.rodata`, and `.data.rel.ro`
sections of `libDjiMediaPlayerServer.so` are identical across all three builds, preserving
the previously examined player-service code in those sections. Other relevant binaries
do differ; this is not a claim of whole-firmware equivalence. The 0900 remote-work-mode
function trace was not repeated in full on 1000.

**Lead 2 disposition:** the selected newer releases add a playback mode, but no complete
PC-facing receiver or safe stock activation sequence was recovered. They provide no basis
for changing the owner's firmware to obtain USB desktop video.

## Decision

The acceptance gate remains an externally reachable stock input, an established activation
sequence, and a complete path to decoding/display on the applicable build. Neither lead
passes it. Stop hardware experiments and Windows N3 sender implementation at this gate.
The fork currently provides model safeguards and diagnostics, not N3 streaming.

The practical alternative with public implementation evidence is privileged execution on
the goggles. Its risks are assessed separately in [N3_ROOT_RISKS.md](N3_ROOT_RISKS.md).
This investigation does not establish that root is theoretically necessary, or that the
published rooted package is compatible with 0600.

If the owner later relaxes the unmodified-device requirement, the next proposal should
compare invoking the existing player with building a minimal receiver. The internal player
chain gives a reason to assess the former before adopting the full menu/mod-loader stack;
it does not yet prove a safe, installation-free streaming method. That is a separate decision,
and no rooting or on-device implementation is authorized by this research result.
