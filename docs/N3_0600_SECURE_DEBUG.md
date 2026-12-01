# Goggles N3 / 0600: native secure-debug investigation

Completed 2026-12-01. **Decision: inconclusive at the encrypted authorization
component; no live access test is justified.** The normal-world success path is
now resolved, including USB changes, a SELinux policy-reload request, and ADB
permission/network behavior. Authorization, its state lifetime, and complete
removal remain unestablished. This is not a finding that all N3 access or PC
video methods are impossible.

This completes the approved bounded offline investigation. No goggles access,
packet, target execution, firmware change, external contact, download, commit,
or push occurred. No receiver or Windows streaming implementation was started.
The goggles can remain powered off and unplugged.

Later follow-up, 2026-12-01: the
[authorization/policy review](N3_0600_AUTHORIZATION_POLICY.md) decoded the
retained normal and debug policy candidates and established their permission
differences. Neither declares permissive domains. The encrypted verifier and
native reload handler remain unavailable, so no hardware proposal follows.
The report below preserves the evidence boundary of this earlier pass.

## Evidence and applicability

The owner reports `01.00.06.00`; the retained archive is labeled `01.00.0600`.
Its build text matched the previously observed `E3T ZV300 AC Oct 24
2025|12:45:48` identity reply. Archive SHA-256:
`2b6091f730f9e002e5dcabb92dea8b2e3a79ad867da6352ded72e3ba94c668ef`.
The archive is mirrored, not manufacturer-signature authenticated or matched
to installed device files. This pass rechecked selected local hashes; it did
not establish hardware compatibility independently of that provenance.

The [evidence index](n3-0600-secure-debug-evidence.json) records artifact hashes,
native evidence IDs, addresses, configuration references, claim classifications,
and the effect ledger. Raw REA snapshots and the complete input manifest are
retained locally under ignored `work/n3/secure-debug-followup/`; earlier matching
snapshots were reused. Local firmware links require this research workspace and
are not distributed firmware downloads.

Six of the seven permitted native targets were analyzed: `dji_sec`,
`libdji_secure.so`, `libamt_util.so`, `adbd`, `tee-supplicant`, and
`check_secure_debug`. `libteec.so` was inventoried and hashed but did not require
additional native analysis. Only the UUID-matched trusted application was
extracted from the vendor image. Other native targets were not opened.

## Resolved initialization and callback

The archived normal product configuration enables `dji.sec_service`, whose init
stanza runs `dji_sec` as root. `main` creates the `sec_service` / `SEC` route
and registers a 230-entry event table at analysis address `0x119ad0`. Its
24-byte slots `0xe0`, `0xe1`, and `0xe2` point to the misc, request, and auth
handlers respectively. These are table observations, not a complete wire
protocol or proof of live USB forwarding.

`sec_dbg_entry` obtains the product serial and registers an operations table.
The archived project data enables this debug component and selects the master
role. Operations-table offset `+8` resolves to `hook_after_debug_on`; that hook
rechecks TEE state and iterates the following three callbacks in order:

| Callback | Result in the inspected N3 path |
| --- | --- |
| `dev_info_enable_adb` | Appends ADB to the current USB configuration through an intermediate `none` state. |
| `dev_info_enable_uart` | Returns without a hardware-register write for the `e3t` product branch; the archive declares `e3t_zv300`. Writes in other product branches are not N3 findings. |
| `dev_info_reload_sepolicy` | Requests `selinux.reload_policy=1`; the effective policy change is unresolved. |

```mermaid
flowchart TD
  A[Registered auth handler] --> B[TEE verifies authorization message]
  B -->|Rejected| C[Failure reply; no success callback]
  B -->|Accepted| D[hook_after_debug_on]
  D --> E[Recheck TEE debug state]
  E -->|Open| F[Enable ADB USB composition]
  F -->|Hook returns success| G[UART hook: e3t no-op]
  G --> H[Request SELinux policy reload]
```

The indirect-call conclusion is supported by raw table bytes, imported symbol
entries, the operations setter, and disassembly of registration and the auth
branch. Relevant addresses are `0x11b060` (operations), `0x10ab30` (success
hook), `0x11b080` (hook array), and `0x11b0e0` (hook count, three).
Evidence groups `registration`, `auth_callback`, and `hook_effects` in the
[index](n3-0600-secure-debug-evidence.json) contain the full IDs.

The route JSON declares the security endpoint as `glass`, index `4`, and PC
routes through local `glass`, index `1`. This supports an intended routing
relationship. USB forwarding, intermediate filtering, serial acquisition,
initialization success, and installed configuration remain runtime unknowns.
[Service init](../work/n3/endpoint-topology/stock/system/etc/init/dji_sec.rc),
[route declarations](../work/n3/endpoint-topology/stock/system/etc/dji.json)

## Exact authorization boundary

The request handler builds a response containing a product serial and a
four-byte nonce. The auth handler requires at least `0xb4` bytes; the TEE
wrapper copies 180 bytes into shared memory and invokes command `2`. The
normal-world interface identifies these operations on the same TEE UUID:

| Operation observed in this build | TEE command |
| --- | --- |
| Authorization-message verification | `2` |
| Nonce retrieval | `5` |
| Secure-debug state query | `0x20` |

The UUID is `e91c9402-64a0-470f-88e7-bf5d3c606b6a`. Tracing the
`tee-supplicant` loader and its filename formatting located the exact member
`/vendor/ta/e91c9402-64a0-470f-88e7bf5d3c606b6a.ta`. The on-disk filename
omits one separator from the canonical UUID. Loader formatting was checked in
assembly because the decompiler's variadic call signature was incomplete.

Read-only extraction from the retained `vendor.img` produced a 284,384-byte
IMaH container with SHA-256
`71159733cb2faffb7050d8d0a76192ad1b2bc46ef840536f3dd2647088ca8c89`.
Its header declares a `TZTA` payload and encryption tag `TBIE`; no decoded
verifier is available. The container's `PRAK` authentication tag is metadata,
not proof that its signature was validated or that debug tokens use that key.
No decryption or credential acquisition was attempted. The previously noted
vendor-image inode-bitmap padding inconsistency was not repaired; the exact
member was readable, but that does not establish whole-image integrity.

This is the plan's explicit encrypted-component stop condition. The remaining
unknowns are the authorization format and issuer, signature/secret requirements,
freshness checks, counters, storage backend, expiration, and clearing operation.
A serial and nonce show challenge inputs; they do **not** establish that only
DJI can issue authorization, that any existing credential is usable, or that
the word “one-time” means removal on reboot. No accepted authorization message
is available in our evidence. [TEE and extraction evidence](n3-0600-secure-debug-evidence.json)

## ADB privileges, authentication, and network effects

The archived daemon differs from a simple assumption that `ro.secure=1` forces
an unprivileged shell. In `adbd_main`, the inspected privilege-drop branch runs
only when `service.adb.root` equals the string `0`. It changes UID and primary
GID to `2000`; otherwise the daemon retains its startup privileges and attempts
the supplied root security label. The assembly corroborates this branch.

The init stanza has no user/group override, sets the initial `adbd` domain,
and passes `u:r:su:s0` as the root label. A normal root init launch therefore
predicts retained UID/GID `0` unless the explicit drop property applies.
`StartSubprocess` forks and executes `/system/bin/sh` without an explicit
UID/GID change in its inspected body. This predicts inherited Unix credentials,
not unrestricted effective access: installed properties, SELinux, and shell
startup remain separate gates.

The retained platform policy allows `adbd` to dynamically transition to `su`
and permits `su` to execute `shell_exec` without a domain transition. The
ordinary `adbd`-to-shell transition is also present. These are policy-source
observations; they do not identify the effective post-reload policy or prove
permission to control the media/display service.
[ADB init](../work/n3/endpoint-topology/stock/system/etc/init/init.e3t.usb.rc#L1),
[policy](../work/n3/endpoint-topology/stock/system/etc/selinux/plat_sepolicy.cil#L11702)

Three more findings prevent treating this as a USB-only root switch:

- `adbd_main` reads `ro.adb.secure` with default `false`. A false result clears
  the host-authentication requirement, and `handle_packet` then accepts the
  connection without the authentication challenge. The selected retained
  startup/property files do not establish this property's installed value.
- The `init_usb2` action sets `service.adb.tcp.port=5555`. The daemon consumes
  that setting and its normal TCP server calls `socket_inaddr_any_server`,
  which attempts an IPv6 wildcard bind. IPv4-mapped behavior, actual interface
  reachability, firewall rules, bind success, and an active listener were not
  observed. This is a **conditional privileged network-exposure risk**, not a
  claim that a root port is currently open on the owner's N3.
- On production boot, the inspected interactive shell startup file repeatedly
  runs `check_secure_debug` until it succeeds. That executable returns success
  only when the TEE query succeeds with a nonzero state. The misleading nearby
  comment does not remove the executable check. Coverage of noninteractive
  shell invocation was not established and was not investigated as a bypass.

[Daemon evidence groups](n3-0600-secure-debug-evidence.json),
[TCP startup](../work/n3/endpoint-topology/stock/system/etc/init/init.e3t.usb.rc#L79),
[shell gate](../work/n3/endpoint-topology/stock/system/etc/mkshrc#L79)

## Effects and removal ledger

These are static expectations and unresolved dependencies, not commands to
execute or a validated cleanup procedure. The machine-readable ledger includes
the observations a separately approved future test would need.

| Transition | Observed effect | Persistence, inverse, and recovery limitation |
| --- | --- | --- |
| Service initialization | Registers callbacks, sets an init-sync property, queries debug state; if already open, runs the hooks. | Restarting the security service can reapply effects while TEE state remains open. No clearing operation is present in this initialization path. |
| Request / rejected authorization | Request returns serial/nonce; verification rejection skips the success hook. | Nonce generation and failed attempts enter the TEE. Their storage, counter, and logging effects are unknown; these are not established as harmless probes. |
| Accepted authorization | Success reply is selected, then the callback rechecks state and runs hooks. | TEE state lifetime is unknown. Callback success is not an acknowledgement of completed USB setup or effective policy reload. |
| USB change | Hook checks the property up to eight times, sleeping one second when it contains `none`; it then writes `none` followed by a configuration containing ADB. | No prior-value record, property-write error handling, or transition acknowledgement. The `none` action unbinds USB and stops ADB, removing the host control channel. |
| Hook failure | Exhausted USB wait or unsuitable buffer length returns failure; hook iteration stops. | No TEE rollback is shown. The enclosing success hook still returns zero and attempts notification; partial enablement is possible. |
| ADB startup / TCP | Init starts ADB for the matching composition; daemon behavior depends on root/auth/port properties. | Daemon exit removes its sockets, but a service restart may recreate them. A runtime port change alone is not proved to close an existing listener. |
| UART hook | Archived `e3t` branch returns without the writes used on other products. | No UART change identified for this product branch. |
| Policy reload | Hook invokes a property-setting shell command for `selinux.reload_policy=1`, then returns zero regardless of its result. | Effective handler, loaded policy, failure behavior, and inverse are unresolved. `security_prop` labels the property; no matching action was found in the scanned retained init rules. The native init implementation is outside this pass. |
| Normal disable / unroot | Inspected misc-debug dispatcher has no clear/disable case. ADB's unroot operation sets `service.adb.root=0`. | Absence is limited to inspected handlers. Unroot does not clear TEE state, remove USB ADB, or undo policy reload. No complete inverse is established. |
| Host loss / daemon exit | No host-disconnect cleanup or TEE clearing was identified in the traced entry/effect chain. | Loss of the cable cannot be treated as revocation. Recovery dependent solely on ADB would fail when that channel disappears. |
| Ordinary reboot | USB startup selects composition from production/secure-debug boot flags; security initialization queries TEE state again. | The source/lifetime of those secure flags is unresolved. Reboot is not proved to restore security state. Returning to the normal UI is insufficient verification. |
| Stock startup trace/log work | `setup_usb.sh` can change `persist.adb.trace_mask` and delete `/blackbox/system/adb/*` in its production no-ADB branch. | This is a startup effect reached from `init_usb2`, not an established call from successful authorization. Persistent trace settings and deleted logs must be distinguished from security-state rollback. |

The USB hook and init rules establish re-enumeration as an expected effect,
with a five-second endpoint wait in the ADB composition action. They do not
establish that back-to-back property writes complete in the intended order on
the owner's unit. Setting a no-ADB composition directly is also not a proven
inverse: the explicit `stop adbd` is in the intermediate `none` action.
[USB rules](../work/n3/endpoint-topology/stock/system/etc/init/init.e3t.usb.rc#L90)

The security-policy hook is an additional effect beyond the earlier USB-only
description. It requests a reload, not explicitly `setenforce 0`; no claim of
permissive mode or successful policy replacement follows. No safe cleanup order
can currently be specified because the TEE inverse and policy restoration are
missing, and USB restoration can remove the control channel needed to finish.
[Policy hook and ledger](n3-0600-secure-debug-evidence.json)

## Decision and evidence that would change it

The callback gap in the [earlier access review](N3_0600_TEMPORARY_ACCESS.md) is
resolved. Its caution about authorization and rollback remains valid. Its
phrase “credential unavailable” means no usable message was established by the
investigation; it is not proof of a manufacturer-only credential requirement.

This pass does not meet the threshold for an access-only hardware proposal.
The decisive missing evidence is:

1. A decoded, provenance-matched implementation or authoritative specification
   for the exact UUID's verifier and state lifecycle, including the valid input
   source and a supported clear/expiration operation.
2. The actual `selinux.reload_policy` handler and both policy states, with a
   supported inverse. Opening native init or another dependency would require
   a revised investigation scope; it would not alone solve authorization.
3. A complete pre-access identity and recovery design that handles USB loss
   and constrains the potential privileged TCP listener before exposure.

Another USB identity probe, rejected token, or generic Goggles 3 enable command
would not answer these missing questions. The next useful progress requires
new evidence at the identified boundaries. No unreviewed loader, policy change,
firmware downgrade, or live root attempt follows from this report. A working
video receiver and Windows integration remain later work even if access becomes
available.

## Validation

Selected input hashes and the parent archive/vendor image were rechecked.
Registration targets were checked against raw table bytes; critical callback,
TEE invocation, privilege, and property-default branches were checked against
disassembly. Evidence references resolve to retained snapshots with matching
binary hashes. The JSON, ledger references, local document links, and patch
whitespace were validated. All six new REA sessions were closed with snapshots
retained. No target executable, device test, Windows runtime test, or successful
root/video session is claimed.
