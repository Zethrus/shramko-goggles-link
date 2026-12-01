# Goggles N3: Assistant shared-controller trace

Investigated 2026-11-30 after approval to continue the focused Assistant lead.

**The shared controller does not establish a stock PC-video input for N3.** Its
parameter route resolves to numeric parameter operations and named commands that
select table IDs. The shared base class does not forward unknown commands to the
goggles: it returns the registered command list. No adapter into the previously
traced stock player's source setter was found in this path.

This closes the question of an unexamined generic WebSocket fallback in this
handler. It does **not** prove every stock route impossible or that root is
required. Actual N3 table contents and their firmware effects remain unresolved.

All work was offline. No Assistant executable, installer, or firmware code was
run. No device access, packets, settings changes, root/ADB operation, or goggles
modification occurred. **The N3 can remain powered off.** Stages 4–6 still have
no qualifying live control experiment or streaming implementation.

Subsequent approved work [recovered the embedded definitions](N3_TABLE_DEFINITIONS.md):
four templates and a 1,038-entry alias map. The command-template parser labels
existing table items, and the compiled ZV300 profile enables the shared manager.
No qualifying media operation emerged. That follow-up closes this Assistant-table
lead without a device test; runtime N3 table contents and effects remain unverified.

## Scope and provenance

The target remains live Windows application video over USB to an unmodified
Goggles N3, reported firmware `01.00.06.00`. The Windows host with its RTX 3060 12GB is the
intended sender; Ubuntu is the research host. Head tracking is deferred.

This pass reused the recovered official Assistant **2.1.42** package and exact
source slices from the [preceding extraction report](N3_ASSISTANT_CONTROL.md).
It analyzed two Windows x86 libraries:

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `DJIGlsService.dll` | 6,875,136 | `2dff0ad378e623d9ec5c8f1b6508b3750a0cd40628a9db571301b3904f80a808` |
| `DJIDevice.dll` | 311,296 | `98d2228b5a173130145845b1ae5f975c83ccedb770984441c627ffcad8e08070` |

Both hashes match the prior installer extraction inventory. Package provenance,
ASAR recovery limits, and the lack of installed-device firmware verification
remain as previously documented. The [evidence index](n3-shared-controller-evidence.json)
records source bounds, callback mappings, binary hashes, and 92 retained REA
records. Raw binaries, decompilation, and validation helpers stay in ignored
`work/n3/shared-controller/` and `work/n3/assistant-control/`.

All addresses below are preferred PE virtual addresses. Each DLL independently
uses image base `0x10000000`; addresses must be read with their named artifact.
They are not runtime observations or goggles firmware addresses.

## The shared wrapper overstates what this handler registers

The goggles page initializes `ws.controller`, whose URL is the PC-local
`/controller/config/user/` route with the active device identifier appended.
The recovered `build/ws.js` controller property declares **33 named commands**
and five generic operations: `read`, `write`, `reset`, `book`, and `command`.
This wrapper is shared with other DJI products.

The goggles plugin's route factory at `0x1005e0c0` constructs
`DJIParameterTableView` at `0x10067d80`. Its constructor registers exactly these
13 text commands:

| Kind | Registered commands |
| --- | --- |
| Indexed operations | `read`, `write`, `reset`, `book`, `command` |
| Reset and information | `reset_all_params`, `get_info`, `GetControllerVer`, `GetControllerType` |
| Storage-mode operations | `EnterFcSdcard`, `LeaveFcSdcard`, `EnterRtkSdcard` |
| Parameter-module selection | `switch_module_pt` |

Assembly identifies each callable's vtable; the callback pointer at slot `+8`
was verified against the original DLL bytes for all 13 registrations. Shared
frontend declarations such as `SetParamTable`, `GetParamTable`, `SetParam`, and
`GetParam` are absent from this constructor's command map. Their presence in
JavaScript is not evidence that the N3 handler accepts them.

Registration does not prove successful execution on N3 or on firmware 0600.
Explicit maintenance callbacks were inspected at their registration/adapter
boundaries; their complete device effects were not audited or exercised.

## What the generic operations actually carry

### `write` carries a number, not a playback URI

The registered callback (`0x10069780`) delegates to `0x100687b0`. It copies
`INDEX` into the internal `index` field and handles `VALUE` as follows:

- Numeric input goes through `QJsonValue::toDouble`.
- String input goes through `QJsonValue::toString` followed by
  `QString::toDouble`.
- The resulting numeric value goes into the internal `value` field and on to
  the dynamic-table write adapter (`0x100de260`).

A supplied URL is not preserved as a source string through this adapter.
The downstream name check (`0x100db630`, identified by its
`CheckHashMapPreList` diagnostic) rejects missing names and entries marked with
its restricted level before passing a resolved name to the callback. This is a
parameter-table interface, not an established way to supply a player's URL.
The effect of every possible numeric parameter has not been determined.

### `command` selects a registered table ID

The command path is concrete:

```mermaid
flowchart LR
    J[PC JSON command + INDEX] --> A[Parameter-view adapter]
    A --> H[Name-map and level check]
    H --> T[Dynamic command-table lookup]
    T --> I[16-bit command ID]
    I --> R[Fixed request builder]
    R -. "No established link" .-> P[0600 stock player source setter]
```

The adapter (`0x10068e10`) copies only `INDEX` into its internal command object.
The manager (`0x100dbc40`) passes that name through `0x100db630`. On success,
the resolved callback reaches `0x100db190`, selects `DJIDynamicCmdTable`, and
calls `0x102b58c0`. That function checks the name map and looks up the table item.

Assembly at `0x102b5c17` reads a **16-bit ID** from the selected item before
calling `0x10338440`. That builder places the ID in a two-byte argument and calls
the common request sender with fixed operation value **`0xe9`**. The common
sender is `0x1033dc90`. This establishes a table-command request, with no arbitrary
URL or encoded-video payload field in the examined adapter/builder chain.

`0xe9` is a host-builder value whose complete wire namespace and destination
were not resolved here. It must not be confused with an equally numbered
firmware command, the UI's `0x1f0` request, or Binder transaction 2. No packet was
constructed from this value.

### Module switching and table contents remain distinct questions

`switch_module_pt` accepts an object, but its adapter (`0x10069390`) leads to
`0x100dda90`, which reads integer `module_index` and `module_type`, clears and
rebuilds table objects and starts further table handling. It is not an identified
media-source selector and has not been qualified as a passive capability query.

The constructor connects the table manager's outgoing JSON signal and invokes
its status/initial-data path (`0x100dc5c0`). Command enumeration (`0x102b6590`)
filters known table names into a `COMMAND` array. The template-loading routine
(`0x100dcbe0`) reads an embedded resource under `:/template/Resources/`, decodes
its contents, and supplies lines to the table objects.

At the end of this pass, the encrypted template contents had **not been decoded**,
and runtime N3 `LIST`/`COMMAND` values had **not been obtained**. The subsequent
[definition report](N3_TABLE_DEFINITIONS.md) resolves the template decoding, but
does not establish those runtime values. A table command could have an
unexamined device-specific effect; numeric values alone do not rule that out.
No such effect has been linked to playback or shown available on 0600. A full
startup-side-effect review would be needed before treating live table discovery
as a read-only diagnostic. Nothing was connected to the PC WebSocket service.

## The base class does not supply a hidden pass-through

`DJIParameterTableView` inherits `DJIWebSocketHandler` from `DJIDevice.dll`.
The plugin's virtual slots at `+0x2c` and `+0x30` point to the imported base
`DoJson` and `InitDeviceInfo` functions. Those pointers were checked against
original PE bytes.

| Base behavior | Export → implementation address | Finding |
| --- | --- | --- |
| Constructor | `0x10001028` → `0x100102e0` | Initializes text and binary handler maps and connects WebSocket signals. It registers no command or binary receiver. |
| Text messages | `0x100015f5` → `0x10011570` | Parses the decoded JSON, requires `CMD` and `SEQ`, and searches the instance's registered-command map. A callable is invoked only when found and the handler is valid. |
| Unknown/unavailable command | `0x10001645` → `0x10010eb0` | Returns `EXIST_COMMANDS` from the local map. There is no generic forwarding call in this branch. |
| Missing command/sequence fields | `0x10001767` → `0x10010b80` | The inherited `DoJson` returns a JSON-format failure. |
| Binary messages | `0x100010cd` → `0x100110c0` | Dispatches only through a separately registered `binary_data` callable. Neither inspected constructor registers one. |
| Base device initialization | `0x100015c8` → `0x1000ec10` | Empty implementation. |

The six exports are five-byte jump thunks. Their implementation targets were
verified from assembly and original PE bytes, rather than treating the exported
addresses as full function bodies. This closes the examined handler's fallback
question; it is not an exhaustive audit of every service's URL routing or all
possible runtime registrations.

## Comparison with the stock player and decision

The archived 0600 [UI-to-player trace](N3_UI_IPC.md) still establishes local
source selection through a GUI queue, `PlayerManager`, and Binder. Its source
wrapper can recognize network URIs. This Assistant trace supplies no external
adapter that creates that request with a PC-selected source, and no PC-video
receiver to pair with it.

**Recommendation: keep hardware testing paused and deprioritize this Assistant
route as a ready-made video solution.** Repeating identity or ARP checks, trying
unknown WebSocket commands, or writing guessed numeric parameters would not
resolve the missing player connection. No sender/backend implementation is
justified by the evidence from this lead.

If this specific lead is revisited, the remaining offline question is the actual
command/parameter definitions and their matching N3 firmware handlers. Continue
only if that work identifies a concrete media operation and its availability,
input format, side effects, and stop/cleanup behavior. This is a narrower residual
question, not evidence that such an operation exists. Other unexamined services,
Fly's protected code, and most firmware registry handlers remain outside this pass.

The owner needs to do nothing for this completed investigation. If a device test
later becomes justified, request power-on and wait for explicit confirmation of
the normal interface before any device-dependent work.

## Validation

The retained-input validator passed: two native artifact hashes, the exact
controller source slice, 13 callback pointers, six export jumps, four captured
byte ranges against original PE bytes, and 92 unique evidence records. Native
analysis sessions were exported and closed. Ghidra's imperfect C++ argument
recovery is a limitation; key indirect-call and payload claims were checked with
assembly and bytes.

JSON, document links, publication redaction, and the Git diff were checked.
This pass changes documentation and evidence only. Application tests were not
rerun; no Windows runtime or live N3 video result is claimed.
