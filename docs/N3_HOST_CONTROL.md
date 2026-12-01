# Goggles N3: bounded host-control investigation

Completed 2026-11-30 against baseline commit `192427a`. **No stock operation for
PC-supplied video was established. Host application command tracing remains
incomplete.** This closes the approved bounded research pass, not the broader
question of whether an unmodified N3 can ever receive PC video.

Subsequent approved work [unpacked Assistant and traced selected application
paths](N3_ASSISTANT_CONTROL.md). That follow-up resolves the installer barrier
described below; it still establishes no stock PC-video input. This document
retains the earlier pass's scope and results.

The later [offline Fly recovery](N3_FLY_RECOVERY.md) also resolves the protected
DEX barrier: all 22 recovered files match their original checksums. Three
media-control groups were screened, but no PC-video input was established.
Native SDK handler tracing remains incomplete after analysis/tool limits.

Two official application packages were screened and three firmware candidate
chains were examined. No candidate meets the prerequisites for stage 4. No new
diagnostic, video sender, or Windows backend was implemented. The goggles can
remain powered off; this pass required no device participation.

## Scope and provenance

The [approved plan](N3_CONTINUATION_PLAN.md) limits this pass to one DJI Fly
Android package, one Windows DJI Assistant 2 package, and at most three detailed
firmware candidates, using existing static-analysis tools. Packages were not
executed. No device commands, root/ADB operations, installations, host network
changes, or goggles software/settings changes occurred.

The target is still application video from the Windows host ( RTX 3060 12GB) over
USB to an unmodified N3, with head tracking deferred. The reported firmware is
`01.00.06.00`. Firmware analysis reuses the reconstructed `01.00.0600` archive
whose build string matches the earlier identity reply. This is not a dump of
the owner's installed firmware; its [provenance limits](N3_FIRMWARE_0600.md#method-and-verification-limits)
remain in force. A current companion application is not automatically compatible
with that older firmware.

The [evidence index](n3-host-control-evidence.json) records package URLs with
temporary signing parameters removed, retrieval times, byte counts, SHA-256
hashes, native artifact identities, and analysis record identifiers. Proprietary
packages, extracted code, and full analysis results remain under ignored
`work/n3/host-control/`; they are not included in the fork.

## Host packages: what was and was not recovered

Both packages were obtained through DJI's official download links on 2026-11-30.
The entry points are [N3 downloads](https://www.dji.com/goggles-n3/downloads)
and [DJI Fly downloads](https://www.dji.com/downloads/djiapp/dji-fly).

| Package | Recorded identity | Coverage achieved | Unresolved boundary |
| --- | --- | --- | --- |
| DJI Fly Android | `dji.go.v5`, version `1.21.18`, version code `3132440`; APK 743,992,356 bytes | Manifest, visible DEX classes, AppGuard bootstrap, selected native library layout/string screening | Actual DJI USB/playback command construction and N3/0600 model conditions |
| DJI Assistant 2 (Consumer Drones Series), Windows | Version `2.1.42`; ZIP 370,890,731 bytes; contained EXE 371,372,808 bytes | ZIP member inventory, PE/container identification, certificate-table structure | Inner installed application and its N3 command implementation |

### Fly exposes a loader boundary, not the needed command implementation

The manifest declares `com.dji.component.application.activity.DJIAoaActivity`
with `android.hardware.usb.action.USB_ACCESSORY_ATTACHED`, as well as playback
activities. This establishes an Android USB-accessory declaration. It does not
establish a PC-accessible command, incoming video direction, or an N3 firmware
condition.

The static DEX inventory contains 984 classes. The only enumerated class under
`dji.*` is `dji.go.v5.R`; the declared `DJIAoaActivity` implementation is absent
from that inventory. The manifest application is
`com.AppGuard.AppGuard.RGTYT`. Its `attachBaseContext` calls `GXNGN.load`, which
loads a native library; `doAttach` then loads and attaches an application class
through the class loader. These concrete calls identify a protection/bootstrap
boundary. The manifest alone cannot supply the hidden command serializers.

A limited native screen extracted five libraries: `libsdk_base.so`,
`libsdk_common.so`, `libsdk_key_value.so`, `libsdk_jni.so`, and `libilink2.so`.
The four SDK libraries have altered section/dynamic metadata. In particular,
export inspection of `libsdk_jni.so` failed because its ELF section-name table
is not a string table. Selected raw strings include relay/liveview names, but
those strings are not verified exports, call graphs, payload definitions, or
proof of video direction. No SDK metadata repair or protected-code execution
was attempted in this bounded pass.

**Result:** no qualifying host command was recovered. This is an explicit
coverage gap, not evidence that Fly contains no usable operation.

### Assistant remains inside an installer container

The ZIP contains one Windows executable. Its data includes the Inno Setup marker
`Inno Setup Setup Data (6.1.0) (u)`. The available artifact inspection returned
the PE root only, with no recovered inner application files. No suitable Inno
extractor was found among the existing tools checked. The installer was not run
and no additional extraction dependency was installed.

**Result:** the application's N3 transport and media code were not inspected.
The package cannot be excluded as a future evidence source on this basis.

### Signature checks have limits

The APK signature parser rejected the APK at its fixed 536,870,912-byte input
limit. An existing `jarsigner -verify -strict` invocation reported “jar verified,
with signer errors” and exited with code 4. It reported an untrusted/self-signed
signer, no timestamp, and differing JarFile/JarInputStream manifest-order handling.
This is not clean publisher authentication or Android v2/v3 signature verification.

The Assistant PE certificate table was parsed structurally. Authenticode digest,
certificate trust, and timestamp verification were not performed. Official
download provenance and content hashes identify the inspected files; neither
limited signature check is presented as a complete authenticity verdict.

## Three firmware candidates

Because the host serializers were inaccessible, the candidate selection used
the archived command registry and firmware dispatchers. **None has a matching
host command trace.** This limitation prevents an end-to-end USB reachability
claim even where a handler is present.

All addresses below refer to `libapp_util.so`, SHA-256
`09fe04ccc7b639f0e851c8c25875f549543c00aac91932d5f9b3dc5f949f64f9`.
REA/Ghidra addresses include its `0x100000` load base. Group names and command
IDs are registry identifiers, not ready-to-send USB packets. Evidence aliases
below resolve to retained records in the [index](n3-host-control-evidence.json).

| Candidate | Registration and trace | Finding | Decision |
| --- | --- | --- | --- |
| C1: self-defined request | `common/0xfe`; `CommonCmd::handleCmdReq` `0x2c1bd0` → `CommonManager::selfDefine` `0x2c3fb0` | Subtype 1 returns a fixed greeting; other subtypes return error `0xe3` | No source setter or PC video ingress; a greeting probe would not answer the missing video-control question |
| C2: OTG report | `glass/0x34`; `GlassCmd::handleCmdReq` `0x364400` → `OtgManager::handleOtgStatusPushSupportMobileAndPc` `0x3657e0` | Parses a two-byte connection-state report; a downstream branch can queue setting-dependent OTG work | State-changing report, with no demonstrated PC video source and incomplete asynchronous effects |
| C3: relay report | `hdvt/0xf8`; `HdvtCmd::handleCmdReq` `0x346cb0` → `HdvtManager::handleRelayFuncStatusPush` `0x34f8c0` | Consumes eight relay-status bytes, updates state/callbacks, and can change selected-drone context | No external media source or encoded PC input established; indirect effects and runtime route remain unresolved |

C1 was checked beyond decompiler output: its assembly passes the fixed
`hello glass!` literal to the helper at `0x2c4070`, whose format is the fixed
`%s` string. Byte reads corroborate both literals. This is not an arbitrary
host-command execution facility. Relevant aliases are `common_dispatch`,
`self_defined_request`, and `fixed_format_helper`; assembly/byte-read records
are also indexed.

C2 calls `handleOtgStatus` (`0x365a00`). One state reads user-setting item
`0x2e` and selects an OTG request according to its stored value. `setOtgStatus`
(`0x365f70`) stores mode/state and wakes an asynchronous worker;
`notifyOtgStatus` (`0x3660b0`) adjusts UI notifications. The worker's full effects
and the installed configuration were not resolved. It would be incorrect to
treat a fabricated OTG report as a harmless connection query. Relevant aliases
are `glass_dispatch`, `otg_report`, `otg_state`, `otg_setter`, and
`otg_notification`.

C3 invokes indirect callbacks and, in selected branches,
`ProductManager::configNewDroneTypeWithRelay`. Those callback implementations
and actual peer routing were not fully traced. A status handler's presence
does not justify impersonating an aircraft/relay or sending it arbitrary video.
Relevant aliases are `hdvt_dispatch` and `relay_report`.

## Command coverage: 213 rows, not 213 complete traces

The [CSV ledger](n3-command-coverage.csv) accounts for every physical row of
the archived `/system/etc/commands.json`: **213 rows across 23 groups, with
211 distinct group/command pairs**. The `camera/0x1e` and `camera/0x16` pairs
each occur twice; the ledger preserves both entries rather than collapsing them.

| Classification | Rows | Meaning |
| --- | ---: | --- |
| `previously_traced` | 9 | Earlier UI dispatcher evidence reused; downstream behavior is not exhaustively audited |
| `newly_examined` | 45 | Common, glass, and HDVT request dispatchers examined; only the three candidates above received deeper tracing |
| `excluded_with_evidence` | 75 | This registry supplies no request callback (33 rows) or an explicit not-implemented callback (42 rows) |
| `unresolved` | 84 | 76 other generic-dispatch request rows and eight skip-ack rows remain untraced |
| **Total** | **213** | One registry only, not all device protocols or processes |

The exclusion follows `reqNameToFunc` (`0x294720`) and
`registerCmdCallback` (`0x33a580`). Request names `no` and `null` produce a
null callback here; `not_impl` selects `duss_cmd_not_impl` (`0x294220`), which
logs and responds with error `0xe0`. This excludes only these request bindings
in this registry. It does not exclude acknowledgment handlers, another service,
another command registry, or different installed configuration.

The 45 newly examined rows are 26 common, eight glass, and 11 HDVT rows with
generic request dispatch. Dispatcher coverage must not be read as 45 fully
understood protocols. The eight `skip` rows stay unresolved because identifying
their skip-ack callback does not establish its complete behavior. CSV evidence
aliases link each classification to the indexed record and state its limit.

## Decision and remaining work

- **A1:** bounded package screening finished; the intended host-command trace
  remains incomplete at Fly's protected implementation and Assistant's installer.
- **A2:** all registry rows accounted for; three candidates examined to the
  explicit blockers above. No candidate completes the external-to-player chain.
- **A3:** no qualifying operation. End this bounded pass without hardware work.
- **Stages 4–6:** still blocked/not started. There is no evidence-backed stock
  control test, visible synthetic-video result, or Windows streaming integration.

More static research is possible. The most concrete next scope would be
recovering Assistant's inner application using a suitable extractor, or
recovering Fly's actual command implementation. Those tasks have not been
completed and are not automatically added to this pass. The unresolved registry
rows also remain available for a separately bounded investigation; their number
does not imply that any contains a video receiver.

Keep stock hardware experiments paused until evidence supplies an N3-relevant
input operation, its reachable transport and payload, understood effects, and
start/stop cleanup. Powering on the goggles would not resolve the present static
analysis gaps. If device participation becomes useful, request power-on and
wait for the owner's explicit confirmation before device-dependent work.
No root attempt or firmware update follows from this result. **Root is not
proven necessary, and stock video remains unproven.**

## Validation

The local data builder checked both downloaded package hashes, the extracted
Assistant executable and five native-library hashes, registry identity,
classification totals, duplicate pairs, and all CSV evidence aliases. It checked
the three candidate findings against retained decompilation, assembly, and byte
evidence, as applicable.

The index contains **32 new records in two canonical exported bundles** and
**four reused records** from the prior UI-boundary bundle. Earlier checkpoint
exports are not counted again. All native-analysis sessions were closed. JSON,
local document links, publication redaction, and the Git diff were checked.

This is a documentation/evidence change. Application tests were not rerun; no
application code changed. No N3 or Windows runtime validation occurred.
