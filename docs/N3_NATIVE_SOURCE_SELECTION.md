# Goggles N3: targeted native source-selection analysis

Investigation baseline: `fe5c595`, 2026-11-30.

Follow-up: the separate `MasterScreenSource` / `ManageSDRSource` lead is now
covered by [the source-management report](N3_SOURCE_MANAGEMENT.md). Its native
registrations are value converters; no N3 receiver/transport mapping emerged.

**The three native targets from the Fly recovery report are now analyzable.**
The trace identifies a latency command and a matching archived 0600 handler,
an inactive default start condition in the master-screen logic, and N3-specific
routing for a fixed live-view control packet. It does **not** establish a stock
transport for PC video or a justified hardware experiment.

The target remains Windows application video from Windows/RTX 3060 over USB to
an unmodified Goggles N3 on reported firmware `01.00.06.00`. Head tracking is
deferred. This pass used retained files only. No DJI program was executed and
no device access, root/ADB, installation, setting change, or firmware operation
occurred. The goggles can remain powered off.

## Scope, method, and provenance

This is the approved follow-up to [the Fly recovery pass](N3_FLY_RECOVERY.md).
It starts with `GLS135GlassAbs::CreateCharacteristics`,
`GlassAbstraction::SetHdvtMode`, and `MasterScreenLogic::SetupMasterScreen`,
then follows their relevant registration, routing, and activation dependencies.

Instead of repeating whole-library auto-analysis, installed Ghidra 12.1.4 was
run headlessly with automatic analysis disabled. A local script restricted
disassembly to selected address spans and requested individual decompilations.
PLT calls and data references were resolved against ELF dynamic relocations.
Known non-returning unwind/stack-failure imports were annotated to prevent
false fallthrough into adjacent functions. These annotations affect the local
analysis database, not the input files.
[Ghidra restricted disassembly API](https://ghidra.re/ghidra_docs/api/ghidra/app/cmd/disassemble/DisassembleCommand.html),
[Ghidra decompiler API](https://ghidra.re/ghidra_docs/api/ghidra/app/decompiler/DecompInterface.html).

The retained source is DJI Fly `1.21.18` / code `3132440`. The original
`libsdk_jni.so` SHA-256 is
`314422188a0c6d8754c02ed9dc4bbd7c7c2760536acb7a839424e72122509f27`.
Its analysis copy is the previous pass's metadata repair, SHA-256
`39a21fbe1a5eff451755048d795db7d28855ab3603a638cd0e9e52ec830ac65c`.
Only ten ELF metadata bytes differ; selected native instruction spans match
the original file. The firmware comparison uses the retained public 0600
archive, not a dump of the owner's device. The earlier
[provenance and authentication limits](N3_FIRMWARE_0600.md) still apply.

The [evidence index](n3-native-source-selection-evidence.json) records source
hashes, 23 unique SDK function spans and two firmware spans, output hashes,
relocation checks, reused REA evidence, and coverage limits. The native results
are **Ghidra CLI artifacts**, not REA Evidence IDs. Three Java routing records
were separately exported from REA and its session closed. Proprietary binaries,
decompiled bodies, and local analysis helpers remain in ignored
`work/n3/native-source-selection/`; only findings and metadata are published.

SDK addresses below are **ELF virtual addresses** unless explicitly marked
Ghidra. Add `0x100000` for this import's Ghidra addresses. Addresses identify
offline analysis locations and are not ready-to-send device requests.

## N3 registration includes inherited goggles behavior

`GLS135GlassAbs::CreateCharacteristics` at `0x380a720` explicitly adds six
named entries: `IsCEC1Support`, `IsCEC2Support`, `ChargeRemainingInfo`,
`GNSSCloudControlData`, `SpecialCommandReceiver`, and
`FetchLogExportDynamicConfig`. It also incorporates base characteristics.

Crucially, the N3 mix registration at `0x2856c84` combines this table with
`GlassAbstraction::CreateCharacteristics` at `0x2a177c0`. The six entries are
therefore **not a complete N3 capability list**. The shared table registers
`HdvtMode`, including its setter. This is stronger evidence than finding an
unconnected setter symbol, but it does not prove the owner's runtime accepts
every inherited operation.

The N3-specific `SpecialCommandReceiver` initializer points to
`SpecialCommandReceiverMediaServerInit` at `0x37dec04`. That function constructs
`UavComponentParam(0x1c, 7)` and supplies it to the key handler. The related Java
value type names its fields `componentType` and `componentIndex`. These values
must not be interpreted through the unrelated Java key-component enum merely
because some numeric values overlap.

## HdvtMode: a concrete app-to-firmware control match

The shared setter at `0x2a22e04` checks for an `HdvtModeMsg`, takes the low byte
of its integer value, and assigns **one byte** to the request buffer. The request
constructor at `0x2a2eea0` and its symbol identify **command set `0x09`, command
ID `0x4e`**. The recovered Java values are normal latency (0) and low latency
(1). The constructor's native header fields are not a complete USB wire packet.

There is a matching callback in archived 0600 `dji_media_server`:

| Boundary | Observed behavior |
| --- | --- |
| `media_service_start_event`, Ghidra `0x116fd0` | Installs the set-9 table at Ghidra `0x12b840`. The request callback for index `0x4e` is at `0x12bf90`, pointing to `0x11ae50`. |
| `_on_event_hdvt_set_sdr_liveview_mode`, Ghidra `0x11ae50` | Rejects zero-length input; otherwise reads the first payload byte and constructs media message `0x45` with that value and no data-buffer pointer. It submits the message through a service virtual call and replies success/error. |

The entry calculation is `0x12b840 + 0x4e * 24 = 0x12bf90`. Both the table
assignment and handler instructions were checked in the retained binary.
Despite a log message saying "expect 1", the observed length check rejects
zero, rather than enforcing exactly one byte. No oversized input was sent.

The earlier `libapp_util.so` registry has a null request callback for this
command. That is a different registry: **it does not mean the command is absent
from the firmware**. The media-server match resolves that distinction.

This is a mode-control path, with no URI or encoded-frame input in the inspected
setter or callback. The downstream handling of message `0x45`, external routing
to this callback, and acceptance on the installed device were not established.
Sending a latency change would not test whether PC frames can reach the display.

## MasterScreen: camera identity and a false default start condition

`SetupMasterScreen` at `0x2603a58` constructs the exact key `MasterScreen` for
key component 8 (`AIRLINK`) and passes a `CameraTypeMsg` through the framework's
virtual setter. `PostStart` at `0x26033b8` observes
`PrimaryVideoFeedCameraType`, reads its cached camera value, and arranges a
worker timer. Neither inspected method takes a URI or frame buffer.

The activation trace adds a concrete limitation:

1. `PostRegister` at `0x2603088` subscribes to `ProductType`.
2. Its callback at `0x2603e20` stores the product value, then calls
   `BaseLogic::UpdateStartStop` at `0x2276e68`.
3. That method checks the object's virtual `ShouldStart`/`ShouldStop` methods.
   The MasterScreen vtable resolves those slots to `0x260338c` and `0x2603394`.
4. `ShouldStart` is exactly a zero return. `ShouldStop` returns the negation
   of that virtual start predicate. Thus this default lifecycle path will not
   start the inspected MasterScreen logic.

That is **not proof of global unreachability**. Explicit starts, different
implementations, and other native modules were not exhaustively audited. It
does mean this shared symbol cannot be treated as an enabled N3 feature.

The downstream implementation of the `MasterScreen` key setter remains
unresolved. The earlier Java key `MasterScreenSource` is a different literal;
their relationship was not established. The inspected Airlink/OcuSync
registration bodies and an ADRP-plus-ADD reference screen did not identify
the missing setter. Those screens do not cover every construction pattern,
inherited registration, indirect reference, or other library.

## SpecialCommandReceiver: routing for a fixed live-view control packet

The N3-specific receiver entry leads into shared
`SpecialCommandManager::SpecialCommandOneDeviceImpl` code:

| Function, ELF address | Observed role |
| --- | --- |
| `ObserverGlassReceiver`, `0x4999b4c` | Subscribes to the GLASS `SpecialCommandReceiver` key. |
| `UpdateReceiver`, `0x4999d44` | Reads the key value, casts it to `UavComponentParam`, and stores its two fields in the control sender's receiver fields. |
| `SendSpecialControllPack`, `0x499b300` | Builds command set `0x01`, ID `0x01`, applies that recipient, and copies a fixed **11-byte** control structure into the outgoing buffer before `send_data`. |
| `RequestIFrameForLiveView`, `0x49993e8` | Sets bit `0x20` in control byte 5 and updates a counter/state field. This requests a keyframe; it does not supply one. |

The sender also computes a control checksum from the first nine bytes. The
receiver parameter is therefore a destination for this control traffic, not
a video URL, socket, decoder, or selectable PC source. This does not rule out
a separate video transport elsewhere in the product.

In the inspected 0600 media-server event setup, command-table slot 1 and its
count remain zero after initialization. No handler for this special `1/1`
command is installed by that routine. This is a scoped mismatch between the
newer Fly implementation and this firmware registration, not proof that all
firmware processes reject it. The existing UI registry's special group only
lists command `0x02`; that separate table is not exhaustive either. No device
request was prepared to resolve this mismatch, because the identified packet
still supplies no PC video input.

## Validation and remaining boundary

All 25 selected spans have completed decompilation outputs and matching raw-byte
hashes. SDK spans match both original and repaired files; firmware spans match
the retained media-server executable. Direct branch/PLT bindings and the relevant
vtable/initializer relocations were checked against the files. These checks
validate the inspected bytes and associations, **not full-program coverage**.
Uncertain decompiler prototypes, exception paths, inferred callback extents,
and unresolved virtual calls are recorded in the evidence index. Assembly
supports the concrete payload lengths, constants, table entries, and zero return.

This change contains research documentation only. Application, encoder, receiver,
and device tests were not run; they would not validate these static findings.
The prior 213-row UI command ledger is unchanged because these results do not
complete one of its unresolved request-handler implementations.

The native startup/tooling obstacle is resolved. The substantive missing link
remains **an enabled N3/0600 source registration tied to a PC-accessible video
transport and display path**. This pass does not justify USB video probes,
forcing the false start predicate, changing feature flags, or a Windows sender
backend. It also does not prove that root is necessary.

The next target identified at this boundary was the separate implementation
behind `MasterScreenSource` / `ManageSDRSource`, including its source-ID mapping
and N3 model gate. The approved [follow-up](N3_SOURCE_MANAGEMENT.md) is complete:
it resolved shared value-converter registration and generic dispatch, without
establishing an N3 handler or PC video transport. A concrete receiver match is
still required before proposing hardware work. Repeating latency, identity,
or keyframe requests would not answer that question.
