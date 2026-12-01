# Goggles N3: Assistant application follow-up

Completed 2026-11-30 against baseline `0f69c45`. **Assistant's installer barrier
is resolved. The recovered application identifies the N3, but the examined
paths still do not establish stock PC-to-N3 video input.** No live diagnostic or
streaming implementation is justified by this pass. The goggles can stay off.

This follows the owner's approval to unpack Assistant and inspect its N3
command handling. It continues the video-only, unmodified-device requirement:
A Windows PC with an RTX 3060 is the eventual sender, and the N3's reported firmware
is `01.00.06.00`. The work used Ubuntu and retained local packages only after
obtaining the extraction tool. Neither DJI Assistant nor its installer was run.
No USB/device command, root/ADB operation, firmware/settings change, driver
installation, or host network change occurred.

The [evidence index](n3-assistant-control-evidence.json) records hashes, source
byte ranges, native addresses, coverage limits, and 35 REA records in three
exported bundles. Raw proprietary artifacts and analysis remain in ignored
`work/n3/assistant-control/`.

## Extraction and integrity

The input was the same official Assistant 2 Consumer Drones Series `2.1.42`
installer retained by the [previous pass](N3_HOST_CONTROL.md). Its SHA-256 is
`95766b985f38658b3aa8ed7c0b79bada38b9c9571111e55a2f1225349a8c5d33`.
The version's applicability to the installed N3/0600 firmware remains untested.
The earlier limited signature checks are not upgraded into an authenticity
verdict by successful extraction.

Ubuntu's `innoextract` package `1.9-0.1build1` and one required Boost library were
downloaded and unpacked into the local research directory. Package hashes were
checked against APT metadata. No system package was installed. Upstream documents
preliminary Inno Setup 6.1.0 support in this release; the actual run recognized
the installer's 6.1.0 Unicode format and completed without warnings.
[Extractor documentation and release notes](https://constexpr.org/innoextract/)

All **1,118 extracted files**, totaling **966,862,720 bytes**, matched their
installer-listed SHA-1 checksums. An independent SHA-256 inventory was retained.
This verifies the extracted bytes against this installer, not publisher trust.

The main application archive, `DJIApp/app.asar`, required a second extraction
step. Its 1,899 file entries comprise:

- **1,000 invalid entries**, each declaring 1 GiB at payload offset zero, beyond
  the 192,178,049-byte archive. REA's ordinary inventory rejected the archive.
- **899 valid entries**. Their non-overlapping ranges cover all 192,034,825 bytes
  of the actual data payload after the 143,224-byte header region.

Only validated ranges were copied into a separate source tree. Every output was
hashed and checked against its exact original byte range. The original archive
was not changed, and no application JavaScript was evaluated. Full payload-byte
recovery does not mean all recovered code was semantically analyzed.

## The N3 has an explicit application profile

The recovered device profile contains `Gl_zv300_gl`, with device type
`zv300_gl`, redirect `GLASS`, and initial view `#/upgrade`. This is a concrete
N3-specific application mapping, consistent with the earlier `ZV300` device
identity. The same profile is present in the index and shared application bundles.

The goggles page's bootstrap loads its root component through Webpack modules
`860` and `993`, and its template through module `710`. The component explicitly
includes `zv300_gl` in its selection of the newer firmware-upgrade component.
The template explicitly routes that model to the `flight-log-v4` export view.
The root component/template contains no simulator or live-video view. Its other
visible functions include Assistant log export and conditionally displayed data
maintenance. This is a statement about the inspected page, not every possible
shared service or alternate runtime configuration.

The profile and component facts are tied to exact source slices in the index.
Selecting the native plugin and communicating with the owner's installed
firmware have not been observed at runtime.

## Shared WebSocket names are PC interfaces

The shared frontend defines `wsHost` as `ws://<host>:19870` and `wsHost2` as
`ws://<host>:19871`. The default host is `localhost`, with an override read from
the PC application's local storage. These are Assistant application endpoints;
they are **not established network ports on the N3**.

The same shared source declares `/controller/live_video/`,
`/controller/h1_live_video/`, `/controller/fpv_live_video/`, and
`/controller/simulator/`. A declaration in this multi-product library does not
establish a usable N3 route or the direction of encoded media. No matching N3
frame-input operation, encoder contract, or device-side source setter was
recovered from those declarations. They were not probed on the PC or goggles.

The generic controller wrapper also exposes state-changing maintenance actions.
It cannot be treated as a harmless capability query or a guessed video-control
channel. A complete mapping through shared controller handlers into USB/DUML
remains outside the completed trace.

## The goggles plugin registers eight maintenance routes

`DJIGlsService.dll` is a 32-bit native plugin. Its exported `GetDeviceDllInst`
(`0x10061560`) constructs `DJIGlsDeviceDll` through `0x1005e7d0`. Constructor
assembly selects the vtable at `0x104d8ed0`; its slot at `+0x34` points to the
route-registration function `0x1005ed80`. The pointer was checked against the
original PE bytes as well as Ghidra's reference.

That function populates an empty route map with the following entries:

| Registered route | Handler factory |
| --- | --- |
| `/upgrade` | `0x1005e1c0` |
| `/controller/upgrade` | `0x1005e1c0` |
| `/controller/module_activate` | `0x1005dec0` |
| `/controller/flight_record` | `0x1005e140` |
| `/controller/p4_ext` | `0x1005e040` |
| `/config/glass` | `0x1005df40` |
| `/controller/config/user` | `0x1005e0c0` |
| `/data_clean` | `0x1005dfc0` |

There is no live-video or simulator registration in this function. This narrows
the shared frontend lead; it does not exclude a base-class fallback, a different
service, or unexamined commands behind a generic handler.

The apparently broad `/controller/p4_ext` route was followed into its factory
and constructor (`0x10065c90`). It constructs `DJIFtpDataExportView` and registers
11 commands covering file listing/download/export, log and module listing/export,
file-page exit, local-path opening, and information retrieval. The exact command
names are indexed. This is file/log handling at the registration boundary; no
incoming PC video operation was established. Every downstream command was not
audited for all effects.

The shared frontend's `/config/glass/` wrapper declares `get_auth_status` and
`set_auth_status`. The inspected goggles root component uses its authorization
prompt only for `gp150_gl`, a different model. Neither this name nor its presence
justifies changing N3 settings or inferring a video unlock.

## The simulator command launches a PC process

`start_lite_simulator` is registered by the general service in `DJIService.exe`.
This path was traced through its callback rather than inferred from a filename:

1. Registration at `0x4dd190` associates the command with a callable whose
   vtable is `0x853998`. Assembly and the table's bytes identify the callback
   at `0x4e2f40`.
2. That callback delegates to `0x4eaa70`. The handler prepares a `release`
   argument, selects external-app slot **0**, and calls `0x4d6640`.
3. The service-manager constructor at `0x4d4af0` associates slot 0 with
   `applicationDirPath + /DJISimulatorUI.exe`. The executable path's original
   bytes and slot-zero insertion instructions were checked; the map lookup at
   `0x4d5550` was also inspected.
4. `0x4d6640` reaches `ExtraAppHolder::StartExternalApp` (`0x7a94b0`), which
   constructs a `QProcess`, sets its working directory, and calls
   `QProcess::start` with the selected executable and arguments.

This establishes a local Windows simulator-launch operation. It does not
establish rendered-frame transport into N3. The simulator child's implementation
was not audited, and neither the service nor child was executed. The inspected
frontend's simulator controls occur in aircraft-page bundles; no corresponding
view was found in the goggles root component/template.

Addresses here are preferred PE virtual addresses: image base `0x10000000` for
`DJIGlsService.dll` and `0x400000` for `DJIService.exe`. They are not the addresses
used by the earlier ARM64 goggles-firmware analysis or observed runtime addresses.

## Decision and remaining gaps

The extraction task succeeded and yielded relevant application code. The
examined N3 page, goggles plugin registrations, and simulator launcher still
provide **no qualifying stock PC-video input operation**. Stages 4–6 remain
conditional: no live control test, synthetic image, or Windows streaming backend
was prepared or claimed.

The remaining boundary is narrower than the previous installer blocker:

- Shared/base service dispatch and generic controller command implementations
  are not exhaustively traced. An alternative stock source-selection command
  would need a demonstrated route through these layers into the firmware player.
- Exact USB/DUML serialization, authentication, model/version conditions, and
  cleanup for such a video operation are still unknown because no such operation
  has been identified.
- Most recovered application code and the simulator child remain unexamined.
  Fly's protected implementation remains a separate coverage gap.
- Nothing here proves compatibility with the installed `01.00.06.00` firmware,
  actual video playback, or that root is necessary.

The subsequent approved [shared-controller investigation](N3_SHARED_CONTROLLER.md)
followed that focused question. It resolved the parameter-view registrations,
numeric write adapter, indexed command builder, and base WebSocket dispatcher.
No adapter into the media source setter was established; unknown commands return
the registered-command list. N3 table definitions and downstream effects remain
unverified. Keep hardware tests paused. Repeating USB identity/ARP probes or trying
the PC WebSocket names on the goggles would not answer that residual question.
No root or firmware update follows from either result.

The owner needs to do nothing for this completed pass. If device-dependent work
later becomes useful, request power-on and pause until the owner explicitly
confirms the goggles are on with their normal interface visible.

## Validation and limits

The evidence builder checked installer identity, extracted-file inventory,
complete valid ASAR payload ranges, 14 source-bound property/module facts,
native vtable and callback pointers, the eight route registrations, and the
simulator process-launch chain. The 35 retained REA records have unique IDs and
are indexed with their artifact hashes. Analysis sessions were exported and closed.

REA parsed three selected JavaScript sources without syntax failures. Its
semantic graph is partial because of node/alias limits and 95 unselected relevant
files. An existing Acorn 8.19.0 parser additionally supported exact module/slice
inspection of the goggles page, index, and version-2 WebSocket wrapper. Those
source observations do not claim complete application semantics or runtime reachability.

JSON, local links, metadata redaction, and the Git diff were checked before
publication. This changes documentation/evidence only; application tests were
not rerun. All hardware and Windows runtime milestones remain untested here.
