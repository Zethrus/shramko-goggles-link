# Goggles N3: MasterScreenSource / ManageSDRSource

Investigation baseline: `74d35e6`, 2026-11-30.

**The separate source-management lead did not establish an N3 video input.**
The native registrations found for `MasterScreenSource` and `ManageSDRSource`
are shared value converters. They explain how the SDK represents source
selection; they do not register a device receiver. This pass found no concrete
N3 source ID, model-specific handler, or mapping to a PC-accessible transport.
There is consequently no justified hardware test or Windows streaming backend
from this lead. This does not prove all stock routes impossible or root necessary.

The target remains Windows application video from Windows/RTX 3060 over USB to
an unmodified Goggles N3 on owner-reported `01.00.06.00`, with head tracking
deferred. This approved follow-up used retained files only. No DJI application
or target binary was executed, and no device access, setting change, root/ADB,
installation, or firmware operation occurred. **The goggles can stay off.**

## What the separate implementation actually registers

The [previous native pass](N3_NATIVE_SOURCE_SELECTION.md) distinguished the
literal `MasterScreen` from `MasterScreenSource`. This pass follows the latter
and the `ManageSDRSource` action rather than treating them as aliases.

All 210 `lib/arm64-v8a/*.so` members of the retained DJI Fly APK were screened
for five ASCII byte substrings: the two target names, `ManageSourceParams`,
`AvailableVideoSource`, and `LiveVideoSource`. Only `libsdk_key_value.so` and
the protected Java payload `libdatajar.so` contained matches. In particular,
the screen found no target-name literal in `libsdk_jni.so`. This is complete
coverage of those members for those byte patterns, **not proof that indirectly
named, encoded, downloaded, or numeric implementations are absent**.

In `libsdk_key_value.so`, both exact key literals feed three large registration
functions. Their boundaries were recovered from matching GNU unwind-table
entries. Each function spans 71,900 bytes, and the relevant argument-register
chains and GOT relocations were checked against the original file.

| Registry entry, ELF address | Input to the registered converter | `MasterScreenSource` result | `ManageSDRSource` result |
| --- | --- | --- | --- |
| `0x7fbae4` | SDK `Buffer` | `IntMsg` | `ManageSourceParams` |
| `0x80d53c` | JSON string | `IntMsg` | `ManageSourceParams` |
| `0x81ef94` | Byte pointer and length | `IntMsg` | `ManageSourceParams` |

The insertion helpers at `0x80d3c0`, `0x81ee18`, and `0x830870` construct string
keys and insert callable converters into maps. Their resolved template types
return `shared_ptr<const UavValue>`; they are not device command bindings.
The buffer overload of `GetUavValue` at `0x7fb760` prepares the first registry's
address in a `std::__call_once` context, looks up the supplied key, and invokes
the selected converter. A miss returns an empty shared pointer. This also
explains why a direct-branch-only caller screen did not locate that registry's
initialization: its address is passed as data.

These three registrations are alternative value encodings. They are not three
video transports, and the presence of related available/live-source keys in
the same maps does not establish a receiver.

## The parameters contain selection data, not a video endpoint

The recovered Java declarations and native bindings agree:

- `MasterScreenSource` uses an integer converter and native `IntMsg`. No
  N3-specific meaning or supported value for that integer was established.
- `ManageSDRSource` takes `ManageSourceParams`, containing a list of
  `ManageSourceParam` items. Each item has `sourceId` and an action. Java names
  the actions `OPEN` (0), `CLOSE` (1), and `UNKNOWN` (65535).
- Native `ManageSourceParams::Deserialization` at `0x99c4d0` delegates to the
  vector decoder. The item decoder at `0x99c038` reads two successive
  **32-bit fields**, with bounds checks. The Java serializer writes the source
  ID followed by the action value. The action is not a one-byte wire field at
  this SDK serialization boundary.

There is no URI, host/port, or encoded-frame field in these inspected parameter
types. An implementation could still select a transport configured elsewhere;
these findings do not exclude that. The missing evidence is precisely the
source-ID-to-receiver mapping and its availability for N3.

## Java/JNI dispatch is separate from device support

The Java `UAVKeyManager` set/action wrappers convert values and call
`JNIKeyValue.set` / `doAction`. Those wrappers pass five key metadata integers,
a key-derived string, serialized bytes, and a callback to native methods.
The inspected wrappers contain no N3 capability decision or video transport.

`JNI_LoadKeyValue` at SDK ELF `0x1dc7ae4` registers seven methods. The table at
`0x561d410` maps `native_set` to `0x1dc910c` and `native_do_action` to
`0x1dc985c`. Both use `GetUavValue(key, Buffer)` to turn the byte representation
into an SDK value when a parameter is supplied. They then call the shared
`set_value` / `do_action` functions at `0x1e41e4c` / `0x1e42028`, which forward
to `ModuleMediator::SetValue` / `DoAction`.

The separate generic capability machinery was also inspected:

| SDK function, ELF address | Observed behavior |
| --- | --- |
| `BaseAbstraction::GetCharacteristics(string)`, `0x2721170` | Supports proxy/delegate routes; otherwise looks up the string in a characteristics map and uses `Characteristics::Invalid` on a miss. |
| `BaseAbstraction::SetValue`, `0x271e190` | Supports a proxy route; the local path checks the characteristic's validity byte and returns `-6` when invalid before invoking a setter. |
| `BaseAbstraction::PerformAction`, `0x271f148` | Has the corresponding validity check and `-6` result before local action dispatch. |

Thus, having a converter does not establish a valid device characteristic.
However, **this is not a demonstrated N3 rejection**: the intervening mediator,
proxy, virtual routing, and actual N3 runtime characteristic selection have not
been fully resolved. The complete call chain from these two keys to an N3
handler remains unproven. Nor is the previously inspected six-entry N3 glass
table a complete N3 capability list; inherited and other component behavior
must not be excluded by looking only at that table.

## Firmware and experiment decision

No concrete command identifier, receive socket, USB video endpoint, or
source-ID mapping emerged to carry into the retained public `01.00.0600`
firmware. This pass therefore did not promote a new firmware handler or
reclassify any of the previous 213 command-registry rows; 84 remain unresolved.
It does not claim a new exhaustive firmware search.

The earlier established local player/source-setter path still lacks a stock
PC-facing bridge. The prior latency and fixed live-view control packets do not
fill that gap. Sending guessed source IDs or open/close actions would test
state-changing control behavior without establishing where PC frames go.

**Close this bounded lead at the available-artifact boundary.** Reopen it only
with evidence that supplies at least one missing connection: an N3 handler
registration for these keys, a source-ID mapping to an enabled external receiver,
or a reproducible stock application operation that feeds PC video to N3.
The next useful work depends on that new evidence; repeating generic key,
identity, or latency probes is not an input-path test. No power-on is requested.

## Provenance, verification, and limits

The retained APK is DJI Fly `1.21.18`, version code `3132440`, SHA-256
`a4d0bcfb6be9731bcc07dc66b67a3492c770ceda9d0fa94ec247df2889be8a0d`.
The owner device was not dumped. The existing
[archive authentication and version limits](N3_FIRMWARE_0600.md) continue to
apply; application declarations alone do not prove installed-firmware support.

Installed Ghidra 12.1.4 performed selected static disassembly with whole-program
auto-analysis disabled. The key/value library needed nine ELF metadata byte
repairs in a separate analysis copy; the SDK reused its earlier ten-byte
metadata repair. Selected instruction bytes match both original files.
Unwind boundaries were checked using the encoded table and matching FDEs,
following the [LSB exception-frame format](https://refspecs.linuxfoundation.org/LSB_4.1.0/LSB-Core-generic/LSB-Core-generic/ehframechpt.html).

The [evidence index](n3-source-management-evidence.json) records hashes,
addresses, 19 unique function spans, six converter bindings, Java evidence,
and validation results. Verification rechecked all 210 native APK member hashes
and match offsets, 12 literal reference pairs, six register-definition chains,
56,380 decoded instructions, and 10,104 direct branch targets. These counts
describe the selected analysis, not whole-program coverage or runtime success.

Assembly and relocation data are primary for the registration claims. The
large table pseudocode has PIC warnings; two insertion-helper decompilations
and `GetUavValue` timed out on the final attempts. Earlier helper pseudocode
had false fallthrough and is not used as proof. Selected JNI and generic
dispatcher decompilations completed, but virtual routes remain unresolved.
Eight new REA Java records were exported and the session closed with no cleanup
pending. Proprietary bytes, decompiled bodies, and local helpers remain in
ignored `work/n3/source-management/`; this change publishes findings and
metadata only. Application/device tests were not run because they do not
validate this documentation-only static investigation.
