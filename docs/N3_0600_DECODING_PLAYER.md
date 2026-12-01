# Goggles N3 / 0600: decoding compatibility and stock-player client

Completed 2026-12-01. **Neither study establishes a live test to run.** Six
published TBIE candidates failed validation against both retained encrypted
inputs. The player study found a usable-looking local interface, but also a
shared backend and unresolved cleanup behavior. No temporary-access procedure,
independent receiver, or N3 video result is established.

These are the two approved offline follow-ups to the
[authorization/policy review](N3_0600_AUTHORIZATION_POLICY.md). They used retained
0600 files and a pinned public format implementation. No goggles were accessed,
no archived executable was run, no dependency was installed, and no external
message was sent. The goggles can remain powered off and unplugged.

## Scope and evidence

The owner reports firmware `01.00.06.00`. The retained archive has SHA-256
`2b6091f730f9e002e5dcabb92dea8b2e3a79ad867da6352ded72e3ba94c668ef`.
Its build association is documented in the [0600 investigation](N3_FIRMWARE_0600.md);
neither manufacturer authenticity nor equality with the installed files has
been verified. Findings below describe that archive, not observed live state.

The [evidence index](n3-0600-decoding-player-evidence.json) records input hashes,
candidate results, selected policy rules, procedure locations, and retained
analysis references. Raw firmware, decompiler output, and host research helpers
remain in ignored `work/n3/`; the index does not make those files public.

## 1. Published TBIE compatibility

The reviewed format source is
[`dji_imah_fwsig.py` at commit `962a13c13c202f38ce3ca63f752c6db81429ed60`](https://github.com/o-gs/dji-firmware-tools/blob/962a13c13c202f38ce3ca63f752c6db81429ed60/dji_imah_fwsig.py)
from `o-gs/dji-firmware-tools`. Its exact Git blob and SHA-256 were verified.
A small host helper reads its published constants as AST literals; it does
not import or execute that upstream script. The check uses existing Python
`cryptography` and OpenSSL installations.

Only two exact copies were tested:

| Input | SHA-256 | Payload described by the header |
| --- | --- | --- |
| `e91c9402-64a0-470f-88e7bf5d3c606b6a.ta` | `71159733cb2faffb7050d8d0a76192ad1b2bc46ef840536f3dd2647088ca8c89` | One `TZTA` chunk; the secure-debug component identified earlier. |
| `normal.img` | `1d3f93d7205ff5fcf926bc0b895d3eb3660876073720def7b24fb4a1e6080ac7` | 23 chunks including kernel, filesystem and device-tree labels; actual contents remain encrypted. |

Both containers pass length, chunk-boundary, ciphertext SHA-256, and encrypted
checksum checks. These establish internal consistency, not authenticity.
The trial follows the reviewed IMaH-v2 scheme: AES-ECB unwrap of `scram_key`,
continuous AES-CTR with an initial zero counter over padded encrypted chunks,
and the little-endian plaintext word checksum.

All six published TBIE candidates fail the expected plaintext checksum on
both inputs:

| Published candidate | TA computed checksum | Boot computed checksum |
| --- | --- | --- |
| `TBIE-2021-08` | `0xd65a55ef` | `0x14582427` |
| `TBIE-2021-06` | `0x3be2eca5` | `0xb5692e20` |
| `TBIE-2020-04` | `0x9ebd6cfc` | `0x8332c898` |
| `TBIE-2020-02` | `0xdf32b1cf` | `0x33c96504` |
| `TBIE-2019-11` | `0xbe553e8e` | `0x4025ffd1` |
| `TBIE-2018-07` | `0x6a1c4493` | `0x7310a2aa` |

The expected values are `0x3d519b1f` for the TA and `0xc617ea1a` for boot.
None of the tested chunk outputs has the screened ELF, ARM64 Image, DTB,
gzip or cpio signature. No output qualified for retention as a plaintext
candidate. No generated key, keyspace search or authorization-token trial
was involved.

Of eight published PRAK public keys, only `PRAK-2021-09` has the containers'
384-byte signature width; it does not verify either header under the reviewed
scheme. The other seven have a different width. **This is a failure to match
those published keys, not proof of corruption or inauthenticity.**

Both headers contain reserved bytes `00009500`, which the reviewed source
does not interpret. The result is therefore bounded: these six constants
under that scheme did not recover readable content. Missing key material
or a format variation remains possible. No readable verifier or native init
was recovered; even successful firmware decoding would not itself grant
secure-debug authorization.

## 2. Local player interface and permissions

`libmedia_player_remote.so` exports the C names `player_create`,
`player_set_data_source`, `player_prepare_async`, `player_start`, `player_stop`,
`player_reset`, `player_release`, and `player_destroy`. The earlier
[UI/IPC trace](N3_UI_IPC.md) reaches these wrappers and the local
`dji.media.player` Binder service. The selected service transaction and create
bodies do not show an explicit caller-UID allowlist; this is not a complete
authorization audit or a PC-accessible endpoint.

The wrapper creates a listener and a type-1 `DjiMediaPlayer`. Its listener
dispatch is consistent with a callback receiving context, event, two integer
arguments and a data pointer. Some decompiler return-type declarations conflict
with callers that consume status values. Exact prototypes, event values,
callback lifetimes and ownership must be resolved before compiling a client.
No callable header or client binary was produced in this pass.

Archived service contexts label `dji.media.player` as `dji_service`; executable
contexts associate the media daemons with `dji_services_exec`. Selected
unconditional rules, including type-attribute expansion, show the following
in **both** the normal and debug policy candidates:

| Selected operation | Allowed at this rule layer |
| --- | --- |
| `shell` discovers `dji_service` | `service_manager find` |
| `su` discovers `dji_service` | `service_manager find` (also `add`) |
| `shell` or `su` calls `dji_services` | Binder `call`, `transfer` |
| `dji_services` calls `shell` or `su` | Binder `call`, `transfer` |

These rules give no basis for making SELinux permissive merely to perform
those selected IPC operations. They do not supply a way to start a process.
The selected normal-policy file query permits execution of `shell_data_file`
from `shell`, but returns no such file allow for `su`. Root UID alone does not
resolve this distinction. Loaded policy, actual labels, MLS constraints,
Unix permissions, capabilities, linker namespaces and network permissions
remain outside this result. A future client might need only a suitably
authorized shell context; this has not been demonstrated on the device.

## 3. A new client may share the stock UI's backend

The service reads `dji.player.instances`. When it is `1` and an existing
backend is available, `DjiMediaPlayerService::create` registers the new client's
callback and returns the **existing backend**. Both decompilation and assembly
support this branch. A separate process therefore does not guarantee an
independent player or independent display ownership.

The archived `player_cfg.json` declares `MaxInstances: 1`, and `readCfg`
propagates this setting to `dji.player.instances`. However, `loadCfg` first
tries `/data/player_cfg.data`, then falls back to firmware/default configuration.
The live configuration is unknown. A separate `saveCfg` implementation writes
that data file; its existence does not establish that creating a client always
calls it. No configuration was read from or changed on the goggles.

The inspected stock `PlayerManager::init` calls `player_create` itself. Combined
with the singleton branch, this creates a concrete risk of controlling an
already shared player. It does not establish that this branch is active in
the goggles' current state. Changing instance-count properties to evade the
sharing would itself be an untested change and is not part of this proposal.

## 4. Cleanup is not an isolated inverse

The names of the cleanup functions do not provide a recovery contract:

| Inspected path | Observed behavior and consequence |
| --- | --- |
| C `player_destroy` | Checks service state, logs, and flushes Binder commands. Its inspected body does not delete or disconnect the player; assembly confirms the absent calls. It is not sufficient evidence of cleanup. |
| C `player_release` / client release | Reaches a release operation on the service-side player. In singleton mode this affects the shared backend, rather than an isolated helper resource. |
| Service `Client::disconnect` / `destroy` | Can tear down the backend connection and clear the entire registered callback list. Calling it is not proved to preserve the stock UI's client. |
| Service `binderDied` / unregister | Attempts to remove a deceased callback in the singleton path. No complete source, decoder or display restoration was established from this path. |
| `OmxPlayerDriver::release` | Uses state-dependent waits, reset and close paths. One timeout branch does not prove a bound for the full operation. |
| Player graph/node cleanup | Releases graph resources and includes a playback-mode transition to `none`; it does not demonstrate restoration of an arbitrary previous UI/source state. |

The stock UI has its own stop/release and mode coordination. A new helper's
exit, wrapper destroy, or Binder death cannot yet be presented as a reliable
inverse. No forced service restart, process kill, mode change or reboot was
tested as recovery. The analysis has identified a missing requirement, not
proven that every cleanup path fails.

## 5. Network demuxing exists; a stream contract is still missing

The selected `FFNetDemuxer::setParameter` path copies the source URI into owned
string state. `openStream` passes it to `avformat_open_input`, requests stream
information with `avformat_find_stream_info`, and contains H.264/HEVC
MP4-to-Annex-B filter references. The library depends on `libffmpeg4.so`.
These are native local player operations, not USB commands.

This supports a demuxed network-source design, but does not establish the
supported live protocols/containers, usable latency, decoder dimensions,
frame rate, display mode or an end-to-end transport. In particular, the
Goggles 3 Eyepiece framing cannot be assumed compatible. The network-open path
has retry and interrupt logic; the literal timeout option and callback alone
do not prove a reliable connection or shutdown bound.

The archived AVC/HEVC declarations and `1920x1080` LCD output configuration
are configuration evidence, not validated sender settings. No stream was
encoded or delivered to the goggles during this study.

## Decision and next evidence

The two approved studies are complete. The access and restoration prerequisites
from the [0600 temporary-access review](N3_0600_TEMPORARY_ACCESS.md) remain
unmet, so conditional client/transport implementation has not begun. There is
no justified new hardware test, firmware change or root command to run from
these findings. This does not prove that all N3 PC-video routes are impossible.

The most useful new evidence would be an applicable, verifiable way to decode
the matched authorization/boot components, or a separately documented access
mechanism with known state removal. Repeating these same key trials or USB
identity probes would not resolve the blockers. If access becomes qualified,
the player work now has concrete prerequisites: verify the installed interface
and effective permissions; establish current ownership; resolve callback and
cleanup semantics; then define one stream format and a bounded restoration test.

## Validation and publication

The host check passed AES known-answer and checksum tests and rejected
truncated/corrupted versions of both inputs. For one candidate per input,
OpenSSL independently reproduced the key unwrap, decrypted chunk bytes and
separately calculated checksum. That checks implementation agreement, not
N3 format applicability. All original input hashes were rechecked.

The native study retained 41 new evidence records across five closed analysis
sessions. Their subject hashes were checked against the input binaries; selected
earlier UI/IPC records were also matched. Assembly corroborates the two central
cleanup/sharing observations. Selected policy queries preserve matching rules
and line numbers, and explicitly exclude effective runtime authorization.

Public artifacts contain the report and evidence index, with generic host
descriptions and relative evidence paths. Firmware, raw snapshots, local home
paths, hostnames, serials and MAC addresses are excluded. Application code and
the N3 launcher guards are unchanged. No Windows, hardware, root, restoration
or video test is claimed.
