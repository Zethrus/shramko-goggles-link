# Goggles N3: stock service and player-control investigation

Investigated 2026-11-30 against the archived `01.00.0600` system image. The owner
approved stages 1–3: offline service mapping, player-control tracing, and preparation
of a diagnostic only if a useful, sufficiently understood request emerged.

**Result: no new live experiment is justified by this pass.** There is a stock FTP
listener implementation, and the stock player has a network-source decoder path.
The inspected services do not establish a PC-accessible operation that selects a
network source and starts that player. The bounded investigation is complete with
that unresolved link; it does not prove that every unmodified route is impossible
or that root is necessary.

Subsequent approved work: [the focused UI/IPC trace](N3_UI_IPC.md) resolves the
stock UI source request through local queues and callbacks into this player.
It also examines the registered external UI commands, without establishing a
PC-controlled network-source operation. The hardware-test gate remains unmet.

No device access, diagnostic packet, host adapter reconfiguration, goggles-side
execution, or firmware/settings change occurred in this phase. The N3 can remain
powered off. Windows application streaming and head tracking were not implemented.

## Scope and evidence

The objective remains Windows application video from the Windows host (RTX 3060 12GB) over USB
to the owner's unmodified N3, reported firmware `01.00.06.00`. Ubuntu is the research
host. The previous [single ARP exchange](N3_USB_NETWORK.md#approved-arp-experiment--completed-once)
proved address resolution for `192.168.60.2`; it did not establish an IP application
service or video receiver.

This pass used the existing reconstructed system image, SHA-256
`15403d20ef91ffba0800252a92d375a6f31ae252bbdd1ebe14076d9b7f149c40`.
Its hash was verified before extraction. Each opened binary's hash was recorded by
REA. New files were extracted with read-only `debugfs` operations; no extracted
binary or startup script was executed. This remains a third-party archive matching
the observed E3T build string, not a dump of the installed device. Manufacturer
signatures were not authenticated. See [archive provenance](N3_FIRMWARE_0600.md).

[The evidence index](n3-stock-services-evidence.json) records artifact hashes,
function addresses, evidence IDs, coverage, and validation. Nine new REA bundles
contain 62 records, including 41 function decompilations. Earlier player, work-mode,
and RNDIS evidence was reused. Raw bundles and firmware stay under ignored
`work/n3/firmware-0600/stock-network/`; they are not distributed in this repository.
All native-analysis sessions were closed. Addresses below include Ghidra's
`0x100000` load base; subtract that base for ELF-relative addresses.

## 1. Stock service map

These are observations of archived code/configuration. No listener in this table
was contacted, and no running process or firewall state was observed in this phase.

| Service/path | Startup and transport evidence | Receive/dispatch and prerequisites | Video relevance and disposition |
| --- | --- | --- | --- |
| `dji_ftpd` | Normal-boot script sets `dji.ftpd_service=1`; init starts the executable as root. `main` → `ftp_init` creates IPv4 TCP, binds port 21 on the wildcard address, and listens. | `ftp_loop` accepts connections, reads commands, and dispatches through a 23-entry table. Login uses `USER`/`PASS` against `/etc/ftp.conf`; installed credentials were not read or tried. | File transfer, with upload/file-write behavior. No playback operation was identified. A banner would not resolve the video-control gap. No FTP test proposed. |
| `dji_sys`, direct socket calls | Normal-boot system service. Six direct `socket` callers were resolved, including the previously traced uevent listener. | Kernel netlink events; interface/route ioctls; a UDP health-monitor listener bound to `127.0.0.1:7277`. The latter receives an eight-byte health-control message. | These direct sockets do not expose a USB-network player controller. Shared-library transports are considered separately below; this is not a complete socket census of the device. |
| Shared DUSS messaging in `libduml_frwk` | Default configuration is `/system/etc/dji.json`, with environment/property overrides possible. The inspected system table has a stock PC bulk route, interface 4, protocol `v1`, plus local/mobile/internal-peer routes. | Local channels bind abstract Unix datagram sockets named from `/duss/mb/0x…`. An implemented IPv4/UDP channel type exists, but no `ip` channel is declared in this configuration's message-route tables. | A USB bulk command can be distinct from RNDIS IP traffic. The route configuration is a lead for forwarding commands into media, not proof of an arbitrary URL/playback command or authorization to send one. |
| Mobile channel named `adb` | Two configured system routes use a remote-port field of 22345. `mb_adb_channel_create` allocates a USB/mobile connection handle; implementation selects mobile transport callbacks. | The inspected `adb_connect` implementation calls TCP connect to `127.0.0.1`, and `tcp_connect` is a client. Other handle variants are accessory/mobile transports. | This is not evidence of an N3 RNDIS listener on port 22345. No ADB, mobile-role, or connection-mode change proposed. |
| `dji_media_server` | Normal boot enables it. `MediaService::start` conditionally starts an event client and Binder services. Event client and player modules are enabled in the inspected config; DDS and MDC server modules are disabled. | `media_service_start_event` loads the `media_service/media_server` routes and installs command tables. All six enabled entries across the configured media-server/player route tables are `local` channels. | Some external commands may be forwarded here by the system router. Candidate streaming, profile, USB-state, negotiation, and codec-report handlers were inspected; none yielded an enabled external network-source player operation. |
| `dji_media_player` and player libraries | Normal boot enables the standalone executable. Its `main` calls `start_player_service(0)`; the media-server startup separately requests mode 2. The wrapper uses the configured service carrier to select ownership. | `DjiMediaPlayerService::instantiate` registers the local Binder service `dji.media.player`. The URI setter is a Binder transaction. An optional DUSS event client has ping/version callbacks and an audio acknowledgement callback. | The existing network demuxer/display path is real archived code. A stock PC-to-Binder source-selection bridge remains unestablished. A player ping/version reply would not establish that bridge. |

The system message-route table contains 38 entries with `status:1`: 30 local, five
bulk, two mobile `adb`, and one ICC. Across the complete configuration's message-route
tables there are 498 entries, 446 with `status:1`. These are configuration counts,
**not counts of running channels**. Routes for disabled processes and other peer
topologies must not be treated as reachable PC services. Log-output channels and
unrelated wireless/LTE implementations were not expanded into new research targets.

### FTP transport and side effects

`dji_ftpd` has SHA-256
`45ad59ccb37adfd303242f69167c2f31e42978a09ff378b1dbbbe6a9d3de7e30`.
The concrete trace is `main` (`0x1099f0`) → `ftp_init` (`0x103df0`) →
`ftp_loop` (`0x104570`). The initializer writes the IPv4 family and network-order
port 21 into a zero-initialized address structure before `bind`/`listen`.
This establishes an implemented wildcard listener, not live reachability.

The dispatch table at `0x10df08` contains 23 entries. The authentication gate and
`PASS` (`0x106630`) were inspected, along with `USER`, `OPTS`, `STOR`, and the
common transfer routine. `OPTS` handles UTF-8/listing options, not media source
selection. `STOR` (`0x107430`) calls `ftp_xfer_file` (`0x107600`) in write mode;
the inspected write branch resolves paths under `/blackbox/upgrade/` and opens a
file for writing. This is unsuitable for the unmodified-device milestone.
No login, credential extraction, file listing, download, upload, or banner test
was attempted. Individual file-transfer callbacks were not exhaustively audited.

### System and local messaging boundary

`bb_hms_client_init` (`0x18aa50`) binds UDP to loopback port 7277. Its callback
(`0x18aeb0`) passes received health-type/action fields to the health-monitor code.
Other direct socket callers are the uevent listener (`0x1add90`, earlier evidence),
netlink `getifaddrs` (`0x222700`), interface-address ioctl (`0x223380`), route ioctl
(`0x223430`), and a process-event netlink listener (`0x2502f0`). A socket used for
an ioctl is not an application listener.

In `libduml_frwk`, `mb_local_channel_create` (`0x21c2e0`) calls `socket(1,2,0)` and
binds an abstract Unix address. `mb_ip_channel_create` (`0x219ec0`) implements an
IPv4 UDP transport whose port comes from its configuration; its existence supplies
no fixed port to probe when the inspected route configuration does not select it.
`duss_sketch_get_config_file_name` (`0x2bfac0`) permits `DJI_JSON`/`ro.boot.json`
overrides. Their installed values and dynamically created routes remain unknown.

The PC route `/system_service/mb_route_table/system/77` uses `/bulk/pc`, interface 4,
protocol `v1`; a local route to the media-server host also exists. These configuration
entries do not establish the full receive/filter/forwarding behavior for an arbitrary
command. Channel filters, runtime authorization, and successful media dispatch from
this PC have not been verified. Local IPC alone is not proof that forwarding is
impossible; the missing operation and its prerequisites must still be traced.

## 2. Control-to-player findings

The previously established playable network-source chain remains:

`local Binder setDataSource(URI)` → `DjiMediaPlayerService::Client::setDataSource`
→ native player driver → `OMX.dji.net_demuxer.http`/content URI handling
→ decoder/display pipeline.

The [earlier player trace](N3_STOCK_FOLLOWUP.md#lead-1-stock-media-player-input) establishes
the relevant network schemes and pipeline. It does not establish an incoming PC
command. This pass resolved additional service and callback boundaries:

- `DjiMediaPlayerService::instantiate` (`0x112290`) registers `dji.media.player`
  with the Android service manager. This is local Binder registration, not a TCP
  or UDP bind. The previously inspected transaction handler at `0x10d8a0` reads
  the source string and calls the client setter at `0x114a50`.
- `MediaDussEvent::_start` (`0x10f7b0`, retained earlier evidence) installs two
  common-command entries and an audio acknowledgement callback. The first table's
  two function pointers were read from the analyzed artifact and followed:
  `dev_ping_cb` (`0x110030`) echoes data; `get_version_cb` (`0x110050`) returns a
  fixed version structure. `_audio_stream_send_ack_cb` (`0x1100c0`) returns zero.
  None selects a URI or starts video. This also does not prove the optional event
  client is active: its enablement and route lookup remain conditional.
- `MediaDussEvent::SetPlaybackSource` is the previously traced **outgoing** indexed
  remote-player operation. Its name does not make it an incoming network URL setter.
- `media_service_start_event` (`0x116fd0`) contains 34 explicit assignments to 32
  distinct `_on_event_*` handlers, alongside common and file-transfer callbacks.
  This pass examined the bodies of six selected `_on_event_*` handlers:
  device negotiation, USB connect, camera TLV, mode profile, start live streaming,
  and reported decode ability. The other callbacks and all UI dispatchers were not
  exhaustively decompiled.

### Why the streaming-related commands do not qualify

`_on_event_dm368_start_live_streaming` (`0x11a9e0`) handles a supplied payload by
posting a request for mode 4 or requiring that mode already be active. The handler
identifies that mode as Wi-Fi broadcast. `_on_event_set_mode_profile` (`0x118de0`)
also requests mode 4; `_on_event_camera_tlv` (`0x118930`) handles commands for that
mode. These are state-changing operations, not benign service queries.

The gate is concrete: `MediaServiceConfig::loadConfig` (`0x136770`, reused evidence)
initializes the byte at offset `0x31` to zero as part of an eight-byte zero store.
It changes that byte from `modes.wifi_broadcast.supportable` when the key exists.
**The inspected configuration has no `wifi_broadcast` key.** This is distinct from
its separately present `wifi_liveview: false` key. `supportWifiBroadcast`
(`0x13b180`) returns byte `0x31`; the work-mode constructor at `0x11c140` creates
mode 4 only when that value is true. The previously inspected dispatch at `0x11d790`
looks up an existing mode object; it does not create a disabled one on demand.
Forcing activation is outside the requirement and is not proposed.

`_on_event_report_decode_ability` (`0x119290`) takes a caller-supplied codec value
and posts a media message with it before acknowledging. It is a report **to** the
media service, not a read-only request for the goggles' supported codecs. It must
not be used as a capability probe merely because its name contains “ability”.
The inspected USB-connect handler likewise posts a media state message, and device
negotiation feeds the liveview controller; neither is a source-URL setter.

### Ranked candidates and decision

| Rank | Candidate | Evidence and confidence | Missing link / decision |
| --- | --- | --- | --- |
| 1 | Existing native player with a PC-hosted network source | High confidence in archived URI/decoder/display code and local Binder registration. | No traced stock external source-selection/start/stop operation. Best technical foundation, but no valid service experiment yet. |
| 2 | PC USB bulk → system router → media command handler | High confidence in route declarations and media callback registration; runtime forwarding/filtering is unverified. | Inspected promising handlers do not connect to the enabled native URI player. No safe query was found whose reply would resolve that specific gap. |
| 3 | FTP over the stock USB network | High confidence in listener/login/file-transfer implementation; installed reachability and credentials unknown. | File transfers do not display a live stream; uploads write goggles storage. A banner adds no useful player-control evidence. Reject for this milestone. |
| 4 | Wi-Fi broadcast / simulator / DLNA mode commands | Concrete disabled/stub findings for the inspected stock configuration; earlier simulator/DLNA evidence retained. | Requires an excluded activation/modification or an absent implementation. Do not try mode changes as exploratory probes. |

No candidate has an established external start/stop pair for the desired video
session. Consequently codec limits, host source address, return route, authentication,
request bytes, and rollback cannot yet be specified for a meaningful video experiment.

## 3. Experiment gate and validation

Stage 3's negative-evidence outcome applies. **No new diagnostic was created and no
live experiment is proposed.** A generic port scanner, FTP banner reader, repeated
ARP test, player ping, or guessed media command would not prove the missing control
path. There is therefore no host-address assignment or cleanup procedure to approve.
The existing completed identity/ARP diagnostics were not executed against hardware.

Validation performed during this pass:

- All 64 repository unit tests passed, including default nonexecution, N3 rejection
  by deployment paths, identity pinning, packet bounds, cancellation, and cleanup.
- The offline DUML CRC/frame self-check passed; its printed example packet was not sent.
- The service evidence index was checked against retained bundles and artifact hashes;
  FTP table addresses and counts were checked against the recovered table bytes.
- Documentation links, JSON syntax, and `git diff --check` were checked before publication.

No sender code changed. The known stale sender loopback harness was not used as a
passing check. No Windows streaming, live N3 video, throughput, latency, or physical
Goggles 3 regression result is claimed.

## Remaining evidence gaps and next decision

This ends the approved bounded pass through the three named service areas and their
relevant transports. It does not enumerate every running service, every function-pointer
target, every UI message handler, or every possible proprietary protocol.

1. The installed network listeners, dynamic routes, configuration overrides, and
   authentication/filter state are not observed. Confirming a listener alone would
   still leave source selection and display unresolved.
2. A stock USB-to-player IPC bridge could exist outside the inspected entry points.
   It needs a concrete incoming handler, payload format, availability condition, and
   start/stop behavior. The subsequent [scoped UI/IPC pass](N3_UI_IPC.md) resolves
   the local chain but leaves that external bridge unestablished.
3. A reproducible stock PC-video example or an official input-control protocol would
   be stronger new evidence than another generic connectivity test. No such example
   was established in this investigation.

The recommendation is to stop this RNDIS/service-testing lead here and keep the N3
powered off. Continue hardware testing only when a specific operation can answer a
meaningful remaining question. The unmodified-device requirement remains in force.
The [earlier root-risk review](N3_ROOT_RISKS.md), including the published loader's
0600 address mismatch, is unchanged; root was neither attempted nor authorized.
