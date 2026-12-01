# Goggles N3 / 0600: authorization feasibility and debug policy

Completed 2026-12-01. **No live access test qualifies.** The existing local
material did not yield a readable authorization verifier or native policy-reload
handler. The policy comparison did produce a concrete result: the archived
debug policy expands permissions for ADB, shell, and `su`, including permission
for `su` to change SELinux enforcement. Neither inspected policy marks any
domain permissive. Loading a policy and subsequently changing enforcement are
separate actions.

This pass completes the approved offline follow-up to the
[secure-debug investigation](N3_0600_SECURE_DEBUG.md). It also reviews the
upstream issue and diagnostic log supplied as new pointers. No goggles were
accessed, no target executable was run, and no firmware or tooling was installed.
No external message was sent. The goggles can remain off and unplugged.

Subsequent approved work tested published decoding candidates and examined
the stock-player client contract. See the
[decoding/player follow-up](N3_0600_DECODING_PLAYER.md); the earlier local-only
tool search below is a historical result, not the final decoding coverage.

## Authorization decoding feasibility

The exact trusted application remains
`/vendor/ta/e91c9402-64a0-470f-88e7bf5d3c606b6a.ta`, matched to UUID
`e91c9402-64a0-470f-88e7-bf5d3c606b6a`. Its existing hash still matches:
`71159733cb2faffb7050d8d0a76192ad1b2bc46ef840536f3dd2647088ca8c89`.
The IMaH header declares `TBIE` encryption and a `TZTA` payload. Header and
payload-boundary checks were repeated; they do not authenticate the signature.

Existing research helpers, executable lookup, and selected local tool/temp
directories did not reveal an applicable IMaH/TBIE decoder or key configuration.
Some temporary directories were unreadable, so this is not a claim about every
file on the host. OpenSSL and Python's `cryptography` library are available,
but a generic cryptographic library does not supply the missing key/configuration.
No key guessing, token generation, or decryption trial was performed.

**Boundary reached:** no plaintext verifier was recovered from the available
inputs. Authorization format, valid-message source, secure storage, expiration,
and clearing remain unknown. This does not establish that authorization must
come from the manufacturer, nor that decoding is universally impossible.
Further progress on this branch needs applicable decoding material or a
provenance-matched specification; more USB probes do not supply that evidence.

## Policy content now established

Two retained binary policies were read using the already installed host
`libsepol` development library (`3.5-2build1`). A small host-only reader used
`sepol_policydb_read` and `sepol_kernel_policydb_to_cil`; it never loaded a policy
into either the host or goggles kernel. Its source, build, decoded text, and
comparison outputs remain in ignored `work/n3/authorization-policy/`.

The normal-policy **candidate** is
`/vendor/etc/selinux/precompiled_sepolicy`; the debug candidate is
`/system/etc/sepolicy.dbg`. Their retained platform/mapping hash files agree,
supporting their association with the same extracted build. This does not prove
which policy the installed goggles currently use.

Both parse as kernel policy version 30 with MLS enabled, 1,382 types, 98 classes,
and zero domains in their permissive bitmaps. The decoded CIL independently
contains zero `typepermissive` declarations. Consequently, the debug file is not
an instruction to make every domain permissive.

Selected unconditional allow-rule queries, including type-attribute membership,
show these additions in the debug candidate:

| Source / target | Added permission examples | Interpretation limit |
| --- | --- | --- |
| `su` / `kernel`, security class | `setenforce` | Permits an enforcement-changing operation at the SELinux rule layer; loading the file does not itself perform that operation. |
| `su` / itself, capability class | `net_admin`, `net_raw`, `sys_module`, `setgid`, among others | An allow rule does not itself grant a Linux capability to a process. |
| `su` / `rootfs`, filesystem class | `remount` | Filesystem, capability, and mount-state requirements still apply. |
| `shell` / `init`, process class | `ptrace`, `getsched` | Additional process-access permissions; runtime credentials and other restrictions remain relevant. |
| `shell` / `system_file`, file class | `write`, `create`, `unlink`, `rename`, among others | Does not make a read-only partition writable or authorize this project to write `/system`. |
| `adbd` / `system_data_file`, file class | File read/write/create permissions | Does not establish successful ADB enablement or media-service access. |

The canonical CIL line sets have 577 additions and 49 removals. Many removals are
replaced by broader permission lists, so these counts are not numbers of newly
accessible operations. Most changes are allow rules; one adds `su` to the
`module_load_violators` attribute. The selected queries are not a complete
effective-access calculation: conditional/extended permissions, constraints,
Unix credentials, capabilities, and runtime state remain separate.

Artifact hashes, before/after permission sets, parser evidence, and limitations
are recorded in the
[authorization/policy evidence index](n3-0600-authorization-policy-evidence.json).

## Reload and recovery remain unresolved

Read-only filesystem lookup found no native init executable at `/bin/init` or
`/init` in the reconstructed system image; none was present in the retained
selected extraction. The retained `normal.img` boot container also declares
`TBIE` encryption. Its interior was not decoded, so treating it as a possible
source of init remains an inference rather than an observed file location.

The selected `libselinux.so` exports generic load/enforcement operations, but
the targeted symbol/string check did not reveal the Android policy-reload
handler or a `sepolicy.dbg` reference. This does not establish that the handler
is absent elsewhere in firmware. No broader native-target search followed.

The earlier observed callback still only proves a request to set
`selinux.reload_policy=1`, with no checked result. This pass establishes what
the retained debug policy contains, but cannot prove that the property loads
that file, whether the load succeeds, what additional actions accompany it,
or how to restore the previous state. The native handler and the TEE clear
operation are still required before a complete recovery sequence can be proposed.

The policy result therefore sharpens the risk assessment; it does not remove
the authorization or restoration blockers. The existing concern about a
potential privileged ADB TCP listener also remains.

## What the upstream pointers add

The public reports are useful corroboration, with different firmware and
separate hardware. They do not establish a new 0600 access mechanism:

- The [0500 issue report](https://github.com/AndriiShramko/shramko-goggles-link/issues/7)
  describes a working identity handshake and no ADB enablement from the Goggles
  3 service-mode command.
- A [follow-up comment](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7306603697)
  identifies USB Client mode in the About settings as a connection prerequisite.
  Our earlier 0600 session already obtained USB identity replies, so this tip
  does not explain the missing authorization/receiver path. Its command-scan
  anecdote is not evidence that such scans are safe.
- The [1100 diagnostic log](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7311770022)
  was read locally. It reports a `zv300` handshake, attempted service-mode
  enablement, candidate scanning, and an unsuccessful outcome. The application's
  refusal message is not a decoded TEE authorization response. The raw external
  log is retained privately and is not included in the public research files.
- The [maintainer's statement](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7312129863)
  describes a planned 1.3 model-safety release and advises against running 1.2.0
  on N3. This is a dated statement, not verification that 1.3 has shipped. The
  fork's existing N3 refusal guards remain in place.

No settings change, command scan, firmware update, or contact with reporters is
needed to incorporate these observations.

## Decision and validation

The approved work ends with a more specific policy-risk finding and the same
access decision: **no controlled, reversible temporary-root procedure has been
established for 0600**. Windows video development still depends on a qualified
access path and a separate receiver proof.

The next evidence that could change this decision is a readable matched
authorization/state implementation and the native reload/restore handler.
Without that material, this route should remain paused rather than generating
more speculative device tests. This is not proof that every N3 video route is
impossible.

Validation rechecked input hashes, container boundaries, policy parsing, direct
permissive bitmaps against decoded declarations, and selected permission queries.
The host reader was compiled with warnings treated as errors; invalid input
was rejected without creating a decoded output. JSON and publication links were
checked. No device behavior, restoration, root session, or video result is claimed.

Public notes use generic host descriptions and repository-relative evidence
paths. Device serials, hardware MAC addresses, raw captures, firmware binaries,
and local account paths are excluded. This publication cleanup changes current
files; it does not rewrite previously published Git history.
