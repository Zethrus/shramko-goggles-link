# Goggles N3: Assistant table-definition decision

Completed 2026-11-30 against baseline `476b45f`.

**The embedded resources were recovered, but they provide no qualifying stock
PC-video operation for Goggles N3. Close this Assistant-table lead without a
device experiment.** The files supply names, display labels, and access levels
for shared parameter tables. They are not a list of commands demonstrated to
exist on the owner's N3.

The compiled ZV300 profile enables the shared table manager. That resolves a
model-gating question, but does not establish a connection from a table command
to the stock player's source setter. No candidate survived the host-side screen
with enough evidence to justify a new firmware-handler trace or USB request.
This is a bounded negative result, not proof that every unmodified route is
impossible or that root is necessary.

All work was offline. The goggles can remain powered off. No DJI executable,
installer, or firmware code was executed; no device access, packets, root/ADB,
settings changes, or receiver installation occurred. Application code is
unchanged. Stages 4–6 remain without a qualifying control experiment, displayed
test image, or Windows streaming backend.

## Scope and inputs

This pass completes the approved follow-up to the
[shared-controller investigation](N3_SHARED_CONTROLLER.md): recover the embedded
definitions, establish their model restrictions, examine at most three credible
media candidates, and return a feasibility decision. It does not start a wider
firmware search or another hardware session.

The target remains live Windows application video over USB to an unmodified N3
on reported firmware `01.00.06.00`. Windows/RTX 3060 12GB is the intended sender;
Ubuntu is the research host. Head tracking remains deferred.

The same retained official Assistant **2.1.42** installer and extracted files
were used. Their provenance and authenticity limits are in the
[extraction report](N3_ASSISTANT_CONTROL.md).

| Native input | Bytes | SHA-256 |
| --- | ---: | --- |
| `DJIService.exe` | 7,055,872 | `d1087c83b13c9f56685ac65466e276c30be4f87651c51c0eb4ebaa3dce2b4383` |
| `DJIGlsService.dll` | 6,875,136 | `2dff0ad378e623d9ec5c8f1b6508b3750a0cd40628a9db571301b3904f80a808` |

The [evidence index](n3-table-definitions-evidence.json) contains input/resource
hashes, source bounds, model-gate evidence, the exact firmware comparison corpus,
and 41 retained REA records. Raw resources, decoded tables, proprietary source
bodies, and local analysis helpers remain under ignored
`work/n3/table-definitions/`. Recovered keys are not published.

## The resources are now readable

The goggles plugin reads `:/template/Resources/...`, but the resource data lives
in `DJIService.exe`. Two calls to Qt's resource registrar use the same version-3
tree, name, and data arrays. Original PE bytes verify both argument sequences and
the imported-function thunk. A bounded parser recovered **11 tree nodes and all
six files** in that registration: four templates, `map.json`, and `device.xml`.
The parser follows the primary Qt implementation's node layout and payload
format. [Qt resource reader](https://raw.githubusercontent.com/qt/qtbase/5.15/src/corelib/io/qresource.cpp),
[Qt resource compiler](https://raw.githubusercontent.com/qt/qtbase/5.15/src/tools/rcc/rcc.cpp).

The plugin's template and map loaders construct the same decoder key. Their
wrapper at `0x1035f600` reaches a 32-byte-key cipher setup and independent
16-byte-block decryption, followed by a final-block length trailer. Reproducing
that observed AES-256-ECB operation on retained copies yielded valid UTF-8
templates and a valid JSON map. All five outputs passed structural checks, and
re-encryption of the padded plaintext matched every original ciphertext byte.
These are consistency checks, not publisher-signature verification.

| Decoded resource | Plaintext bytes | Type 0 rows | Type 1 rows | Type 2 rows |
| --- | ---: | ---: | ---: | ---: |
| `Template.cfg` | 198,783 | 927 | 497 | 68 |
| `Template v3.2.7.0.cfg` | 228,009 | 943 | 704 | 77 |
| `Template v3.2.14.0.cfg` | 234,451 | 949 | 743 | 77 |
| `Template xw0607.cfg` | 224,116 | 949 | 684 | 77 |

Type 0 rows name configuration parameters; type 1 rows describe status items;
type 2 rows name commands. The four files contain **77 distinct type-2 command
names**. The map contains **1,038 alias records**, each with only `old_alias` and
`limit_level`: 893 at level 0 and 145 at level 1. It has no per-entry N3 model or
firmware compatibility field. The previously traced name check rejects level 1;
level 0 alone establishes neither device support nor a harmless operation.

The sixth resource, `device.xml`, was extracted and hashed but not decoded. It
was not needed to identify the compiled table-manager gate described below.

## A template labels commands; it does not install them

The command table's vtable is `0x104fde50`. Its slot at `+0x34`, checked against
the original DLL bytes, resolves to `0x102b6850`. This parser:

1. Skips empty/comment lines and reads the row type and raw name.
2. Accepts a command row only when its type is 2.
3. Looks up that name in the existing table map.
4. Changes the matching item's display string when a replacement is provided.

It does not assign a firmware command ID or create a video receiver from a
template row. The manager invokes the template loader after its table-item read
completion path (`0x100d9af0`). The command-table read path (`0x102b61e0`) reaches
the request builder separately. The prior trace already established that command
execution uses the existing item's 16-bit ID.

Consequently, **the owner's runtime `LIST`/`COMMAND` contents and IDs remain
unknown**. Decoding the templates does not resolve those values. Starting
Assistant or switching modules has not been qualified as a passive way to obtain
them; no such startup, unlock, query, or write was attempted.

## What the model conditions establish

The shared goggles constructor (`0x1004e650`) initially clears its table-manager
pointer. At `0x10054ee2`, it calls `0x1001c820`, which reads byte `+9` from the
selected product configuration. If that byte is nonzero, the constructor creates
`DJIDynamicTableMgr` and stores it at the device object's `+0x2c` field.

The `ZV300ProductConfig` factory (`0x100293f0`) calls `0x100360d0`. That profile
constructor sets bytes `+8` and `+9` to 1. The gate instruction, profile write,
call, and manager assignment were checked with assembly and original bytes.
This supplies static evidence that the compiled ZV300 profile enables the shared
table manager; it is not evidence that any particular table command works on
the owner's 0600 device. Runtime profile selection and successful communication
were not observed.

The template loader (`0x100dcbe0`, retained in the prior trace) starts with
`Template.cfg`. Under an internal device-type condition it selects variants at
controller-version thresholds `3.2.7.0` and `3.2.14.0`; the board string `xw0607`
overrides that selection. These are shared loader conditions. They were not
mapped to the owner's N3 firmware, and must not be interpreted as N3 firmware
compatibility ranges. No decoded template is explicitly an N3 video definition.

Addresses in these sections are preferred Windows PE virtual addresses, with
base `0x10000000` for the DLL and `0x400000` for the executable. They are not
goggles ARM64 addresses or values to send over USB.

## Bounded media-candidate screen

All recovered template rows and alias records were screened for media, transport,
source-selection, camera, and simulator terms. All 77 distinct command names
were inspected; they describe shared calibration, motor, configuration, storage,
locking, logging, and radio-binding operations, plus a greeting and test names.
None names a PC-video input or player-source setter. Names alone cannot exclude
an undocumented effect of every numeric operation.

Three groups of potentially relevant names were checked:

| Group | Evidence and interpretation | Decision |
| --- | --- | --- |
| `F_CHL_VIDEO_ACTIVE_OUTPUT`, `F_CHL_VIDEO_DEFAULT_OUTPUT`, `F_CHL_VIDEO_FREQ` | Map entries have level 0. Exact translation properties in the recovered goggles bundle label these as triggering bandwidth, default pulse bandwidth, and frequency; neighboring F-channel settings explicitly concern PWM. This is consistent with peripheral control settings, not evidence of encoded-video input. The shared write adapter carries a number. | No identified source URI, frame payload, N3 handler, or safe playback operation. Do not probe these settings. |
| Simulator/VO source parameters, including `g_config_sim_model_source` | These are type-0 configuration names, alongside simulator GPS/IMU/motor settings. No path from their numeric values to the N3 player was established. The previously examined stock simulator media path remains disabled/stubbed. | A promising word in a shared parameter name does not qualify as a media control operation. Downstream effects remain unresolved. |
| RC camera/status names | `RC_CAMERA` and its variants are alias entries; `g_status_camera_status_data_all` is a type-1 status entry. The recovered records provide no arbitrary-source field or video-input operation. | No candidate promoted. This is a screen, not a complete audit of every camera-related parameter. |

A focused literal comparison checked the three `F_CHL_VIDEO_*` names and
`g_config_sim_model_source` in ASCII/UTF-8 and both UTF-16 byte orders against
**29 original ELF files, totaling 104,221,888 bytes**, previously extracted from
the archived 0600 firmware. There were no matches. The index lists every file
and hash, including the examined player/UI/media libraries.

That comparison covers a selected corpus, not the whole firmware image. Hashed
names, numeric dispatch, and stripped implementations can evade literal search.
It therefore does not prove absence of a firmware handler. **No new firmware
function trace was started:** no concrete media operation survived the host-side
screen, and no numeric namespace was guessed from a name or the old `0xe9`
host-builder value.

## Feasibility decision and stop condition

The extraction obstacle is resolved. The functional obstacle remains: there is
no demonstrated stock PC command that supplies a media source to the N3 player,
and no usable PC-video receiver identified by this Assistant path. The
[local UI/Binder source-setter chain](N3_UI_IPC.md) remains valid evidence of an
internal player, but these tables provide no external adapter into it.

**Stop this Assistant-table investigation here.** Do not repeat USB identity or
ARP checks, guess parameter values, launch Assistant for table enumeration, or
implement a Windows sender against this interface. Those actions would not
resolve the missing control path with the present evidence.

Under the unmodified-device requirement, resume this lead only if new evidence
identifies a specific stock input operation or a reproducible stock PC-to-N3
video workflow. It would need a model/firmware match, a known input format and
transport, a demonstrated player connection, and understood start/stop effects
before a bounded device test could be proposed. A separate rooted-port study
would be a scope decision; this result neither authorizes nor proves the need
for root. The [existing root-risk assessment](N3_ROOT_RISKS.md) still applies.

No owner action or power-on is needed for this completed pass. If future
device-dependent work becomes justified, request power-on and wait for the
owner's explicit confirmation of the normal interface before proceeding.

## Validation and limits

The retained-artifact checks passed: two native input hashes against the
installer extraction inventory; six exact resource ranges; five reproducible
decodes with byte-for-byte re-encryption and valid structure; four template row
counts; all 1,038 map records; six source-bound translation properties; 29
firmware file hashes and literal comparisons; the original-byte model gate and
command-parser vtable; and 41 unique REA evidence records. The native analysis
bundle was exported and its session closed.

The 0600 archive is not a dump of the owner's goggles. Its provenance and
manufacturer-signature limits remain in the [firmware report](N3_FIRMWARE_0600.md).
Ghidra's C++ argument recovery is imperfect; key pointer and flag claims were
checked with assembly and bytes. Runtime device table values, all numeric
command effects, other services, and Fly's protected implementation remain
outside this result.

JSON, evidence references, local document links, publication redaction, and the
Git diff were checked. This pass changes documentation/evidence only, so
application tests were not rerun. No Windows runtime or live N3 video result is
claimed.
