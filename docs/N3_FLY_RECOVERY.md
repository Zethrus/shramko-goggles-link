# Goggles N3: offline DJI Fly recovery and media-control investigation

Investigation baseline: `63bb76a`, 2026-11-30.

**The protected DEX payload in the retained DJI Fly package is recovered.**
Offline recovery produced 22 DEX files containing 182,914 class definitions.
Every file matches its original stored SHA-1 signature and Adler-32 checksum;
neither field was regenerated to make a file pass. This makes the actual Fly
Java/Kotlin implementation available for investigation. Native SDK handler
tracing was incomplete at the end of this pass, and PC video input was not established.

Follow-up: [targeted native analysis](N3_NATIVE_SOURCE_SELECTION.md) subsequently
resolved the tooling obstacle and inspected all three entry points below. It
matched the latency control to an archived 0600 callback, traced the master-screen
start condition, and resolved N3 special-control routing. No PC input transport
or hardware experiment qualified. The original pass and its limits are retained below.

The target remains Windows application video from Windows/RTX 3060 over USB to
an unmodified Goggles N3 on reported firmware `01.00.06.00`. Head tracking is
deferred. This pass uses retained packages and local analysis copies only.
No DJI executable or recovered code was run, and no device traffic, root/ADB,
installation, settings change, or firmware operation occurred. The goggles can
remain powered off.

## Scope and provenance

This is the approved bounded follow-up to the
[host-control investigation](N3_HOST_CONTROL.md): recover the protected Fly
implementation, examine at most three relevant media-control candidates, and
trace qualifying candidates into the archived 0600 firmware. It does not
authorize a device experiment or survey of additional Fly versions.

The retained APK is DJI Fly `1.21.18`, version code `3132440`, package
`dji.go.v5`, downloaded through DJI's official download link on 2026-11-30.
It is 743,992,356 bytes, SHA-256
`a4d0bcfb6be9731bcc07dc66b67a3492c770ceda9d0fa94ec247df2889be8a0d`.
The earlier report's [signature-verification limits](N3_HOST_CONTROL.md#signature-checks-have-limits)
still apply. Successful DEX checksums establish internal consistency, not
publisher authentication or compatibility with the owner's older firmware.

The [evidence index](n3-fly-recovery-evidence.json) records source and derivative
hashes, DEX validation results, exact metadata changes, model identification,
retained analysis records, and coverage limits. Proprietary files, decompiled
bodies, reconstruction parameters, and local helpers remain in ignored
`work/n3/fly-recovery/`. They are not published in the fork.

| Retained APK member | Bytes | SHA-256 |
| --- | ---: | --- |
| `lib/arm64-v8a/libAppGuard.so` | 1,157,290 | `7cb08cc794e10fe7f7a4208ac91af4ed5b886be13c38e1f53ae224526110312a` |
| `lib/arm64-v8a/libdatajar.so` | 219,237,712 | `39d57900b050cf8610a56d950e84dc577e72fdd349d8559fab9de1e0f4a0df57` |
| `classes.dex` (visible bootstrap) | 2,206,688 | `1300c80412ccb9c08df6ecd986fef48de02f3e79b79e7f934af40eab71d140f1` |

## What was recovered

The ordinary APK inventory exposed only 984 bootstrap classes. A raw search
of `libdatajar.so` found class-name data but no standard DEX header. Simply
carving on `dex\n` or the DEX endian constant was insufficient.

The native libraries retain usable load segments and linking metadata behind
altered ELF section tables. A separate AppGuard analysis copy clears only the
ELF section-table header fields. Its initializer at Ghidra address `0x109210`
then becomes analyzable. The initializer reconstructs an embedded native
library; reproducing its observed byte transforms offline yielded a
1,036,333-byte ELF with valid load-segment bounds, SHA-256
`7f9bc0fbe97c3dc8f4d5c46fabc3e8eb462fa9856b27712b8d886bfeebe4f2da`.

The recovered loader's `FUN_0011aa44` locates the data-library payload and
reads 22 descriptors. It decodes at most the first 128 KiB of each embedded
DEX using independent SM4 blocks; the key setup and block routine are at
`0x124270` and `0x1243bc`. The reconstruction uses those observed operations
on local copies. No loader, JNI initializer, Android app, emulator, or injected
library was executed. The cipher implementation came from the already
installed Python cryptography package. [Cryptography cipher API](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/).

The result is **219,150,216 bytes across 22 DEX files**. All 22 have valid
header sizes, endian tags, descriptor bounds, original SHA-1 values, and
original Adler-32 checksums. Their class-definition counts total **182,914**.
These are counts for the recovered payload, not a count of N3-specific classes
or a claim that every class was reviewed. Header validation follows the
[Android DEX format](https://source.android.com/docs/core/runtime/dex-format).

An unsigned analysis-only ZIP combines the unchanged original manifest and
resource table with the recovered DEX files. JADX can now inspect the missing
DJI classes. This ZIP omits runtime libraries and file resources and is not a
replacement installable Fly release. Apktool consequently reports missing
file resources; the string tables used below were decoded and checked
separately. Neither rebuilding nor installing Fly is part of this work.

The retained native SDK also exposes its real dynamic table through the
virtual address mapped by `PT_LOAD`. Its `PT_DYNAMIC` file offset instead
points at a different, abbreviated table. A separate `libsdk_jni.so` analysis
copy corrects that offset and clears the invalid section-table fields. The
index records every changed byte; the original library remains untouched.
The mapping follows the ELF program-header and dynamic-pointer definitions.
[ELF program headers](https://gabi.xinuos.com/v42/elf/07-pheader.html),
[ELF dynamic section](https://gabi.xinuos.com/elf/09-dynamic.html).

## Model and USB-entry evidence

Both the default and English resource tables explicitly map
`product_official_name_GLS135` to **DJI Goggles N3**, and `GLS153` to
**DJI Goggles 3**. The recovered `GlassType` enum assigns GLS135 value `0x87`.
These are Fly product identifiers, not USB command IDs or evidence of a
particular firmware feature being enabled.

The previously missing `DJIAoaActivity` is a wrapper around
`com.uav.component.application.activity.AoaActivity`. Its recovered startup
method handles Android accessory-attachment intents, broadcasts Fly's normal
USB-accessory notification, and finishes. This establishes the app's USB
entry point. That method supplies no media URI, encoded frame payload, or
operation that starts playback on an N3.

## Media-control results

The bounded screen examines three related groups. No inferred key value or
product identifier below is a ready-to-send USB command.

| Candidate | Recovered evidence | Present conclusion |
| --- | --- | --- |
| `HdvtMode` | The shared goggles key has an enum with `NORMAL_LATENCY` (0), `LOW_LATENCY` (1), and `UNKNOWN`. | A latency-mode control; no source URI or frame-data argument is exposed by this API. Native serialization remains unresolved. |
| Airlink source management | `AvailableVideoSource` and `LiveVideoSource` are get/listen keys with setting disabled. Their records contain source identity, channel, codec, priority, and subscription state. `ManageSDRSource` takes a list of source IDs and `OPEN`/`CLOSE` actions; `MasterScreenSource` takes an integer. | These are concrete source-management interfaces, but the inspected forms supply no media URI or encoded-frame payload. Their presence in a shared SDK does not establish N3 support, an external input transport, or a connection to its player. |
| `WIFI_SCREEN_MIRROR` | The KMP goggles Wi-Fi capability map contains one entry: `GlassType.g`, resolved by its initializer to GLS153/Goggles 3. N3 is GLS135/field `f`, absent from that map. A capability lookup supplies a fallback list for absent entries. | This recovered map provides no N3 screen-mirror capability. Do not transplant the Goggles 3 entry or force the feature flag. This is a specific Fly code-path result, not an exhaustive hardware-capability verdict. |

The access-flag interpretation is verified through `UAVKeyInfo.n/q` and
`UAVKeyInfoBase.toString`, which identifies their backing fields as `canGet`
and `canSet`. The source-entity and management-parameter `toBytes` methods
corroborate their fields; the conclusion is not based on names alone.
`SourceMajorType` names camera, radar, PSDK, other, and unknown sources.
Neither `OTHER` nor an arbitrary numeric source ID is evidence that PC video
will be accepted.

JADX's using-node search reports only the shared key class and generated
parcel helper as references to the inspected legacy `LiveVideoSourceInfo`
and `ManageSourceParams` classes. That is coverage of the provider's Java
reference inventory. Native code, reflection, and other API generations can
use equivalent values without appearing in that result.

The Wi-Fi capability appears in shared app navigation as well. The inspected
homepage logic treats screen-mirror or Wi-Fi-control capability as a reason
to proceed toward an FPV view. This does not provide a sender for PC media or
an N3 receiver. No direction-of-video claim is inferred from the word
"mirror" alone.

### Native tracing and limits

The corrected native dynamic table contains 80,770 symbol entries, 80,769 with
names. It identifies specific follow-up locations in `libsdk_jni.so`:

| Native symbol | ELF virtual address | Coverage this pass |
| --- | --- | --- |
| `GLS135GlassAbs::CreateCharacteristics` | `0x380a720` | Exported identity and location; requested body analysis did not return a completed result. |
| `GlassAbstraction::SetHdvtMode` | `0x2a22e04` | Exported identity and location only. |
| `MasterScreenLogic::SetupMasterScreen` | `0x2603a58` | Exported identity and location only. |

These addresses are analysis locations, not device commands. Ghidra's import
uses an additional `0x100000` base; the attempted N3 registration query was
`0x390a720`. The first import exceeded its 330,000 ms startup limit. One retry
used 900,000 ms, but the client call failed while the analysis process was
still running. Its log also contains analysis errors. No complete SDK handler
body was available from either request at that boundary. This is a tooling
and coverage limit, not evidence that the handlers are absent or unusable.
The analysis session is now closed, its Ghidra process is gone, and the
temporary startup-deadline override has been restored to the default.

No candidate reached a verified external-input command and payload. Therefore
no new command was promoted into the archived 0600 firmware trace, and the
earlier 213-row registry ledger, including 84 unresolved rows, is unchanged.
Source-selection controls could work alongside a separate data transport;
their lack of a frame payload alone cannot rule that possibility out. That
transport and its N3/0600 receiver have not been established.

## Decision and next useful work

The approved bounded pass stops here with the protected DEX recovery complete
and the native SDK boundary explicit. It establishes no safe stock-PC-video
experiment, Windows sender integration, or reason to power on the goggles.
It also does not prove that root is necessary.

If investigation continues, the remaining focused target is the N3 native
source-registration and source-selection implementation at the locations above.
A targeted native analysis that avoids repeating whole-library auto-analysis
could determine which source IDs the N3 accepts and whether any refers to an
external data transport. Only a concrete transport, payload, N3 model gate,
and matching 0600 receiver would justify progressing to a device-test plan.
Without that evidence, another USB identity probe or speculative video send
would not resolve the missing link.

## Validation

Validation covers original and derived artifact hashes, all 22 original DEX
checksums, the exact ELF metadata edits, model-resource mappings, and retained
analysis-record references. The report and metadata index are the deliverable;
no application code changed. Device tests and Windows streaming tests were
not run because this pass did not establish a receiver to test.
