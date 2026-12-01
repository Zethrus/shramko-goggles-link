# Goggles N3: remaining-stage prerequisite check

Checked 2026-11-30 after the owner asked to proceed with stages 4–6. The continuation
reached a technical blocker: **stage 4 still has no qualifying stock input
operation, so the video and Windows stages could not begin.**

This follow-up examined remaining media command handlers and a shipped player
client. It used offline artifacts only. No device packet, host network change,
root/ADB operation, installation, feature activation, or playback occurred.
The goggles can remain powered off.

The requirement remains Windows application video over USB on an unmodified N3,
with the Windows host as the target PC. The owner reports firmware `01.00.06.00`; analysis
uses the archived `01.00.0600` system image with SHA-256
`15403d20ef91ffba0800252a92d375a6f31ae252bbdd1ebe14076d9b7f149c40`.
The [provenance limits](N3_FIRMWARE_0600.md) still apply: this is not an installed
device dump, and manufacturer signatures were not authenticated.

## New evidence

### Optional liveview controller is not enabled by the inspected configuration

The remaining liveview commands lead to a concrete availability gate:

1. `MediaServiceConfig::loadConfig` (`0x136770`, earlier retained evidence)
   initializes byte `0x2a` to zero. It reads that flag from
   `modules.liveview_controller.loadable` when the configuration entry exists.
2. The inspected `/system/etc/dji_media_service.json` has **no
   `modules.liveview_controller` entry**.
3. `hasLiveviewController` (`0x13b110`, newly inspected) returns byte `0x2a`.
4. `MediaService::start` (`0x112cd0`, earlier retained evidence) calls
   `startLiveviewController` only when that getter is true.

The resulting inference is specific: this optional controller is not started by
that archived configuration. Ordinary `modes.liveview.supportable` is separately
true. Installed configuration overrides and runtime state remain unobserved.

`_on_event_dm368_req_sdr_liveview` (`0x119f70`) and
`_on_event_dm368_set_liveview_param` (`0x11a320`) reject an absent controller.
When present, they parse and submit liveview requests, changing state.
Their parsers in `libduml_util.so` are:

- `lc_parse_pipe_req_command` (`0x16f870`): application role, channel actions,
  tunnel identifiers, cadence/dimensions, codec fields, source UUIDs, cropping,
  and blending parameters.
- `lc_parse_tunnel_param_req_cmd` (`0x171470`): bandwidth/priority, codec, and
  cadence parameters for identified tunnels.

These are pipeline descriptions and control requests. This trace establishes
neither a PC network-URL field nor a PC-accessible encoded-video ingress for those
source UUIDs. Enabling the missing controller is outside the unmodified-device
requirement. No activation or guessed source identity was attempted.

### A misleading capability-query name

`_on_event_hdvt_get_gnd_ability` (`0x11b830`) is not a read-only capability query.
It parses caller-supplied ability entries and dimensions, posts a media message
with those dimensions, and acknowledges the report. Sending it would not simply
read the goggles' supported resolution. It does not qualify for stage 4.

`_on_event_dm368_set_codec_param` (`0x11a690`) likewise calls controller operations
or posts a media-state message. No source URL is selected by the inspected handler.

### Data sharing requires existing device-side memory/channel state

The data-share receive/release callbacks (`0x117b80`, `0x117c20`) delegate to
`duss_dsh_mb_recv_process` (`0x2ee310`) and `duss_dsh_mb_release_process`
(`0x2eea40`) in `libduml_frwk.so`.

The receive implementation requires initialized global state, an existing enabled
channel, and shared-memory handles. It imports/reuses shared memory, creates an
internal node, and queues node/channel pointers. Release uses the corresponding
channel and node state. This does not establish an operation that accepts ordinary
PC video bytes and connects them to the display. Its prerequisites are not a
documented PC streaming protocol; no handles were fabricated or submitted.

### The existing player test is a local program

`main` in `dji_playerclienttest` accepts a source and display index through command-line
arguments, constructs a type-1 `DjiMediaPlayer`, and prepares/starts playback.
It then performs a sequence of display-parameter changes and waits before reading
interactive commands from standard input. It is not a ready-made bounded video
test for this project.

No stock PC command to launch this program was established. Its existence does
not give the PC a local command line on the goggles. It was not executed. Additional
import screening of `dji_arhome` found no direct player API import; that limited
screen does not rule out indirect behavior through its dependencies.

## Stage status and next decision

- **Stage 4:** blocked by the absence of an understood, relevant, externally
  reachable stock operation. No live test was prepared or run.
- **Stage 5:** not started. An external source-selection/start/stop path and a
  usable input transport are still missing.
- **Stage 6:** not started. Implementing an N3 Windows backend without a working
  receiver protocol would not deliver application video.

The blocker is technical, not a request to repeat permission already given.
The [UI-to-player trace](N3_UI_IPC.md) remains useful, but no examined external
operation completes it. Further device testing needs new evidence of that missing
operation. Broader research is possible; this bounded pass does not prove every
stock route impossible or root necessary. A privileged prototype would change
the requirement and needs a separate scope decision; none was attempted here.

## Validation

[The evidence index](n3-stage4-gate-evidence.json) identifies five new REA bundles
with 12 decompilation records and two reused startup/configuration records.
Hashes and record references were checked against retained local artifacts;
the configuration gate was cross-checked against the getter, loader, startup
conditional, and archived JSON. Native-analysis sessions were closed.

This change contains findings and evidence metadata only. JSON, local document
links, and the Git diff were validated. Application tests were not rerun because
no application code changed. No N3 or Windows runtime result is claimed.
