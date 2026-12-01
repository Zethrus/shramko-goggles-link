# Goggles N3: stock UI-to-player control trace

Investigated 2026-11-30, following approval for the focused offline UI/IPC pass.

**The stock UI has a concrete path into the native player's network-source setter,
but no PC-accessible command to supply that source was established.** The missing
step is now narrower: an enabled external handler must accept a PC-selected source
and invoke the existing local playback chain. Finding protobuf, a command number,
or a function named “remote” does not supply that handler.

This completes the approved investigation. Stage 4 has no justified live experiment
yet; stages 5–6 remain conditional. No device access, packets, host network changes,
or goggles modifications occurred. No extracted firmware code was executed. The
N3 can remain powered off.

After the owner asked to proceed with the remaining stages, a
[targeted stage-4 prerequisite check](N3_STAGE4_GATE.md) examined additional media
handlers and the local player test. It found an unavailable optional controller,
shared-memory prerequisites, and a state-changing capability-report handler; no
live experiment qualified.

## Evidence and scope

The target remains Windows application video from the Windows host (RTX 3060 12GB) over USB
to the owner's unmodified N3, reported firmware `01.00.06.00`. Head tracking is
deferred. Ubuntu is the research host.

Analysis used the existing reconstructed `01.00.0600` system image, SHA-256
`15403d20ef91ffba0800252a92d375a6f31ae252bbdd1ebe14076d9b7f149c40`.
This is a third-party archive matching the observed E3T build string, not an
installed-device dump. Manufacturer signatures were not authenticated. See
[archive provenance](N3_FIRMWARE_0600.md) and the preceding
[service investigation](N3_STOCK_SERVICES.md).

[The evidence index](n3-ui-ipc-evidence.json) records hashes, addresses, evidence
IDs, and coverage. Seven final REA bundles contain 101 records, including 73
decompilation records; the common request handler appears under both a symbol and
an address selector. Earlier source-setter and decoder evidence was reused. Raw
firmware and decompilation bundles remain under ignored `work/n3/firmware-0600/`.
All native-analysis sessions were closed. Addresses below include Ghidra's
`0x100000` load base; subtract it for ELF-relative addresses.

## The resolved playback chain

```mermaid
flowchart TD
    PC[PC application / sender] -. "Missing: enabled source-selection operation" .-> UI
    UI[Stock UI playback request] --> Q[Local GUI queues: protobuf payload pointer]
    Q --> CB[Registered playback callback]
    CB --> PM[PlayerManager local queue]
    PM --> C[player_set_data_source]
    C --> B[Local Binder service: dji.media.player]
    B --> N[Native player / network demuxer]
    N --> D[Decoder and display pipeline]
```

The solid path is traced archived code, not a demonstrated PC video session. The
existing gallery UI does not thereby gain a URL-entry field.

| Boundary | Concrete evidence | Interpretation |
| --- | --- | --- |
| Normal UI startup | Normal-boot `product_config.sh` enables `dji.glasses_service`; init launches `dji_glasses -g -f`. `main` (`0x135370`), `gs_gui_init` (`0x11c550`), and `gs_gui_run` (`0x11c930`) load/start `libew_gls.so`. | The UI path is part of normal boot in the archive. Charging-mode startup is separate; the running process was not inspected. |
| UI source request | `DevicePlayerRequestPlay_OnSetFile` (`0x55ea2c0`) stores the UI string. `DevicePlayerRequestPlay_Post` (`0x55ea4d0`) sends internal ID `0x1f0`; its serializer (`0x556cd50`) converts the string and protobuf-encodes it. | This identifies the actual UI playback request, not a USB command. |
| Queue and dispatch | `DjiGuiMW_PostSetMsg` (`0x54e5a20`) queues a 16-byte envelope. `DjiGuiMwHandleMsg` (`0x54e6100`) dispatches through a table; the `0x1f0` entry selects `DevicePlayerRequestPlay_cbx_func` (`0x54f45e0`). | The envelope contains ID, length, and an eight-byte pointer to separately allocated payload memory. |
| Callback registration | `DevicePlayerRequestPlay_set_func` (`0x54dd880`) invokes callback offset `0x1d78`. `gs_mw_callbacks_init` (`0x1205d0`) installs `gs_select_file_to_play` (`0x11dd90`) in that slot. | This resolves the indirect caller that a direct-call search alone missed. The callback passes the string to `gls_player_play_file`. |
| Player queue | `gls_player_play_file` (`0x24b830`) → `PlayerManager::setSource` (`0x2ca7a0`) → local message type 0. The loop (`0x2ce9d0`) calls `doSetSource` (`0x2cab80`), which resets the player, supplies the source, and prepares the pipeline. | This is a mutex-protected C++ queue inside the process, not a network listener. |
| Network-source acceptance | `player_set_data_source` (`0x1035f0`, `libmedia_player_remote.so`) recognizes `http://`, `rtsp://`, `rtmp://`, `udp://`, and `tcp://` before the ordinary local-file existence check. `player_create` (`0x103280`) requests player type 1. | The normal wrapper can pass network sources to the native player. Recognition uses string matching; protocol presence is not proof that every format or stream will play. |
| Binder client and server | `DjiMediaPlayer::getMediaPlayerService` (`0x10bf70`) resolves `dji.media.player` through Android's service manager. Its setter (`0x10dc10`) invokes the player interface. Earlier server evidence resolves transaction 2 (`0x10d8a0`) → client setter (`0x114a50`) → the type-1 native driver. | “Remote” means a local service boundary here. No TCP/USB listener is created by this client path. Binder interface checking alone is not an authorization audit. |
| Playback lifecycle | `setupPipeline` (`0x2cae10`) calls asynchronous preparation; `doPlay` (`0x2cb220`) starts; `doStop` (`0x2cb690`) stops; `doRelease` (`0x2cb850`) releases and clears source/state. | Local lifecycle operations exist. No externally reachable start/stop pair has been established. |

The decoder/display portion is supported by the
[earlier native-player trace](N3_STOCK_FOLLOWUP.md#lead-1-stock-media-player-input).
New import inspection also confirms the dependency chain
`libapp_util` → `libmedia_player_remote` → `libDjiMediaPlayer`.
The retained ELF inventory is a selected subset, not every library in the image.

### Why the GUI message cannot be sent directly over USB

The GUI stream functions call `duss_osal_msgq_create/send/receive`. Their bodies in
`libduml_osal.so` (`0x10b720`, `0x10c150`, `0x10c420`) allocate a heap buffer and
copy bytes using pthread mutexes/conditions. Task creation (`0x10f980`) creates a
pthread. These are in-process queues. A pointer from a PC packet would not refer
to the required allocated object inside `dji_glasses`; a stock external adapter
would have to create and enqueue that object itself.

The GUI dispatcher decompiler initially recovered only two cases and reported an
incomplete jump table. Assembly and raw table bytes resolve this limitation:
the handler slot is `0x57f3440 + ID * 16`; ID `0x1f0` selects `0x57f5340`, whose
eight bytes `e0454f0500000000` decode to handler `0x54f45e0`. The conclusion does
not rely on the incomplete decompiled switch.

These identifiers belong to separate layers:

| Identifier | Namespace | What it selects |
| --- | --- | --- |
| `0x1f0` | Embedded Wizard GUI middleware | A protobuf playback-source request inside the UI process |
| `0` | `PlayerManager::Message` | The local source-setting operation |
| `2` | Player Binder transaction | The service's source setter |

None is established as a PC USB source-selection command. No guessed packet was
constructed from these numbers.

## External forwarding and alternate UI origins

### Stock DUSS UI commands

`CommandManager::init` (`0x339e70`) loads `/system/etc/commands.json`, constructs
callbacks, and starts a DUSS event client using `glass_service/gls_sdr` routes.
The inspected configuration has 63 entries with `status:1`, all local, including
four PC-target routes through `glass/1`. These permit an internal routing model;
they do not prove that PC-originated packets reach the UI, or prove they cannot.
The preceding system-router investigation supplies the separate USB-bulk lead.

The callback connection is concrete: `registerCmdCallback` (`0x33a580`) resolves
request name `yes` through `reqNameToFunc` (`0x294720`) to
`duss_common_req_handler` (`0x3b8970`), which finds the command-set object and invokes
its request handler. `UICmd::handleCmdReq` (`0x36aa70`) dispatches these operations:

| UI command branch | Inspected implementation | Relevance to PC video |
| --- | --- | --- |
| 0: accessibility information | `handleNodeGetInfo` (`0x334d80`) requests node names, roles, bounds, text, and related UI information. | UI introspection. No video URL is supplied by this operation. |
| 1: accessibility action | `handleNodeAction` (`0x335de0`) handles touch, keys, switches, focus, and list selection/visibility. | UI interaction, with possible state changes. No arbitrary source-string/property setter was identified in this dispatcher. |
| 2: user input | `handleUserInput` (`0x33cde0`) validates fixed message sizes and selected peer identities before handling keys/touch and display toggles. | Not a general string-forwarding operation. This was not tested and peer checks were not bypassed. |
| 4: EW platform request | `handleEwPlatformReq` (`0x246510`) handles an AR-home display-order request and related initialization. | Changes UI state; it does not populate the playback source. |
| 5: EW platform online state | `handleGetEwPlatformOnlineStateReq` (`0x2467d0`) returns a fixed two-byte response. | An answer would not establish a video source selector. No query proposed. |
| 7: XR action | `handleXrAction` (`0x264c70`) accepts the supported pointer-recenter action. | Pointer/UI behavior, not video input. |

The command configuration contains nine UI entries; branches 6, `0x0e`, and
`0x0f` have no specific request action in the inspected handler. The table above
is not a complete audit of all 213 entries across the configuration's 23 command
sets, nor of every downstream accessibility operation. A reachable UI-control
channel would still need a stock UI feature that accepts a network source.

### Other paths checked

- **Gallery:** `DuGalleryMenuPlayerPage_setFileSource` (`0x563ff80`) and the page
  state handler (`0x5641320`) feed the shared request. The inspected state machine
  requests local playback mode 8, starts/stops playback, and requests mode 1 when
  returning to live view. This does not supply an external URL-entry operation.
- **DLNA page:** `DuDLNAPlayerPage_OnSetPageState` (`0x561dcc0`) reuses that UI
  source method. Reuse does not bypass the previously established disabled DMP
  mode. No enabled standalone DLNA input was found in this trace.
- **Exhibit playback:** the UI next-file event (`0x562ada0`) feeds the same source
  method. `StorageManager::checkExhibitMode` (`0x29a630`) checks an SD-card marker
  and enumerates regular media files from the card's DCIM directory;
  `fetchNextExhibitFile` (`0x29b940`) advances through that list. This is an on-card
  media path, not a live PC stream. No marker or media file was created.
- **Media command manager:** `MediaServiceManager::processCmd` (`0x32f0c0`) covers
  work mode, mute, friendly name, camera/FPV state, enhancement, and virtual-view
  controls. Its inspected switch has no network source-string operation.
- **Embedded commands:** `emb_cmd_init` (`0x28cdc0`) starts a local queue and worker;
  `emb_process_cmd` sends motor calibration/rotation and LED commands. It is not
  a generic player command interface. `gs_cmdline_string` (`0x135cf0`) reads boot
  command-line fields, not a remotely supplied playback command.

## Decision and remaining stages

The strongest remaining hypothesis is a stock external handler elsewhere that
feeds a network source into the now-resolved local chain. This pass did not find
it. General UI control, a service status reply, and an ARP response would not fill
that gap. Repeating connectivity tests or sending undocumented playback IDs is
therefore not the recommended next action.

| Stage | Evidence required before execution | Current disposition |
| --- | --- | --- |
| 4: focused service/control test | A concrete stock external operation with transport, payload, availability conditions, bounded response expectations, relevant side effects, and cleanup understood; then owner approval for that exact test. | Not ready. No new diagnostic or request proposed. |
| 5: short video test | Stage 4 demonstrates useful control; source selection, start/stop, USB return routing, stream format, and recovery are understood. | Not ready. No video sent and no settings/mode change attempted. |
| 6: Windows integration | Repeatable video on the unmodified N3, followed by Windows USB/network/capture validation on the Windows host and preservation of Goggles 3 behavior. | Not ready. The existing sender/receiver remains unchanged. |

Keep hardware testing paused until new evidence identifies that missing operation,
such as a reproducible stock PC-video example or a concrete external handler. Root
is neither proven necessary nor authorized. The earlier
[root-risk assessment](N3_ROOT_RISKS.md) remains applicable if the owner later
chooses to revisit that separate approach.

## Validation and limits

Artifact and bundle hashes, evidence IDs/selectors, import relationships, route
counts, and the GUI dispatch table calculation were checked against retained local
evidence. The evidence JSON, documentation links, and `git diff --check` were
validated before publication. No firmware binaries or raw decompilations are
included in this change.

This phase changes documentation only. Application tests were not rerun for these
edits; the preceding service phase recorded 64 passing unit tests and the offline
DUML self-check at baseline commit
`a35feaee84f6287dcce71c5fd198d612f52a76f2`.
No installed runtime state, Windows compatibility, N3 display output, codec limits,
throughput, latency, or physical Goggles 3 regression result is established here.
Indirect/dynamic callers outside the inspected paths remain possible. The result
is a bounded failure to establish external source control, not proof that every
unmodified solution is impossible.
