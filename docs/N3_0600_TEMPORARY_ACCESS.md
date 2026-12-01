# Goggles N3 / 0600: temporary-access gate

Completed 2026-12-01. **Stage 1 ended in a no-go for the two bounded access
candidates. Stages 2–3 were not started because the approved plan makes them
conditional on a usable access method.** No command was sent to the goggles, and
no device, USB, host-network, or firmware state was changed. The N3 can remain
powered off and unplugged.

This is a decision about the inspected candidates, not proof that temporary
access or PC video is impossible. It does not authorize either existing loader
or a hardware experiment.

Later follow-up, 2026-12-01: the
[bounded secure-debug investigation](N3_0600_SECURE_DEBUG.md) resolved the
success callback, including an additional policy-reload request, and located
the UUID-matched encrypted authorization component. Authorization and removal
remain unresolved. The findings below retain the scope and knowledge boundary
of this earlier review; its unresolved callback is superseded by that report.

## Identity and evidence limits

The owner reports N3 firmware `01.00.06.00`. DJI's
[N3 release notes](https://dl.djicdn.com/downloads/DJI_Goggles_N3/20260326/DJI_Goggles_N3_Release_Notes_EN.pdf#page=2)
list `v01.00.0600` for 2025-10-30. The retained archive's release metadata has
that version; its `dji_sys` build text matches the earlier live `E3T ZV300 AC
Oct 24 2025|12:45:48` identity reply. The archive SHA-256 is
`2b6091f730f9e002e5dcabb92dea8b2e3a79ad867da6352ded72e3ba94c668ef`.
All 13 previously listed archive/artifact hashes were rechecked, and the new
security-service artifacts are listed in the
[access evidence index](n3-0600-access-evidence.json).

The archive is mirrored, not manufacturer-signature authenticated or dumped
from the owner's device. The live identity reply did not independently read the
installed firmware version or installed file hashes. A future **pre-access**
gate can use the observed model/build string and the owner's displayed version;
exact installed-library hashes would only be available **after** a suitable
access method exists. They cannot protect an incompatible access attempt
retroactively. [Earlier provenance analysis](N3_FIRMWARE_0600.md#artifact-identity-and-applicability)

## Candidate A: reuse the Goggles 3 ADB-enable command

The existing Goggles 3 code prepares a DUML request for host `0x1b`, command
set `0x07`, command `0x64`, and payload `01`. It also contains a command-ID scan
and treats USB disappearance as a useful signal. Neither behavior qualifies as
proof of N3 access. [Existing packet plan](../orchestrator/duml.py#L78)

The inspected N3 route configuration associates the `0x1b` host with
`wifi_gnd` and its `network_service` section. Normal product startup sets
`dji.network_service` to `0`. The retained 213-row `commands.json` registry
does not contain command `0x64`, although that registry is not a complete
enumeration of every dynamic handler. No 0600 handler mapping from this packet
to local ADB enablement was established.
[Route configuration](../work/n3/endpoint-topology/stock/system/etc/dji.json),
[startup setting](../work/n3/endpoint-topology/stock/system/bin/product_config.sh#L171)

The separate `sysmode` debug-USB code defaults both
`is_detect_usb_event` and `is_debug_usb_enable` to false when their entries
are absent; neither entry appears in the retained ZV300 configuration. Its
initialization also checks the secure-debug boot flag before enabling debug
USB. This is another configuration gate, not a way to turn on ADB from the PC.
[Parser `ev_8c85af92`](n3-0600-access-evidence.json),
[initialization `ev_a1c7aae6`](n3-0600-access-evidence.json)

The tempting `ac103_gui_sm_wifi` routine in `dji_sys` does set an ADB USB
configuration, but its own source label and name identify the **AC103** product
path. That is not an N3/ZV300 compatibility finding. Another name,
`wlm_receive_debug_control`, only forwards a debug-control event toward the
LTE host in the inspected body; it does not enable local ADB. These two
observations do not resolve the missing N3 handler.
[REA evidence `ev_35413a79`](n3-0600-access-evidence.json),
[REA evidence `ev_5ebcc2b2`](n3-0600-access-evidence.json)

**Gate result:** no exact N3 entry handler, authorization condition, effect
chain, or reliable inverse operation. The Goggles 3 packet and scan must remain
blocked for N3.

## Candidate B: the N3 secure-debug service

The stock startup script sets `dji.sec_service=1` in normal boot, and the init
rule starts `dji_sec` as root. This establishes a service presence in the
archived configuration, not an accessible root session.
[Startup](../work/n3/endpoint-topology/stock/system/bin/product_config.sh#L162),
[init rule](../work/n3/endpoint-topology/stock/system/etc/init/dji_sec.rc)

In `dji_sec`, `sec_dbg_command_auth_handler` delegates the authorization message
to `sec_cmd_dbg_auth_event_handler`. That library routine requires at least
`0xb4` bytes and calls `sec_tee_amt_check_securedebug_auth_msg`, which reaches
`check_onetime_auth_msg`. That function opens a TEE session and invokes
secure-world command `2` with the message. A successful verification branch
then invokes a callback; its target was not fully resolved in this review.
The authorization mechanism and credential availability for this owner are
not established, and the TEE's state lifetime and reversal are not visible
from the normal-world code.
[Handler `ev_081d6b2a`](n3-0600-access-evidence.json),
[library `ev_34c408dc`](n3-0600-access-evidence.json),
[TEE wrapper `ev_300d1d69`](n3-0600-access-evidence.json)

The archived debug-on path references a library function named
`dev_info_enable_adb`. That function reads `sys.usb.config`, waits while it is `none`,
then, when ADB is absent, writes `none` followed by the original configuration
with `,adb` appended. The init rule stops `adbd` on `none` and starts it in the
ADB configuration, so a USB disconnect/re-enumeration is expected. This
function does not record the prior configuration or implement a restore.
The archived init file also contains a `service.adb.tcp.port=5555` setting;
the actual network listener state was not observed.
[USB change `ev_99e3ab52`](n3-0600-access-evidence.json),
[init rules](../work/n3/endpoint-topology/stock/system/etc/init/init.e3t.usb.rc#L79)

The separate stock `setup_usb.sh` startup path can set the **persistent**
`persist.adb.trace_mask` property and delete `/blackbox/system/adb/*` while
selecting the production USB composition. This is a startup effect, not proof
that the authorization handler itself calls that script. It shows why reboot
and a return to the normal UI are insufficient evidence that all prior state
was restored. [USB setup](../work/n3/endpoint-topology/stock/system/bin/setup_usb.sh#L133)

| Change or dependency | Observed scope | Persistence and rollback status |
| --- | --- | --- |
| Secure-debug authorization | TEE command `2` processes a one-time message | State lifetime and inverse are unknown; no authorized message is available in this investigation. |
| ADB USB composition | `sys.usb.config` is rewritten through `none` to a value containing `adb` | Runtime change is visible in code; exact prior value is not saved by the hook, and control may disappear during re-enumeration. |
| ADB service and TCP setting | Init starts/stops `adbd`; a separate init action sets port `5555` | Whether TCP is bound/reachable on the owner's unit is unknown; it is not safe to assume USB-only access. |
| Stock USB startup trace/log action | `persist.adb.trace_mask` and `/blackbox/system/adb/*` | The property is persistent and deleted logs cannot be restored from a reboot; trigger relationship to this auth path is unproven. |
| Firmware-generated logs or crash records | Stock services may write them | Exact changes and cleanup on the owner's unit are unknown. |

**Gate result:** the credential/authorization input is unavailable, secure-world
state rollback is unproven, and the USB/network effect contract is incomplete.
It fails the approved requirement for a fully specified, reversible access
attempt. `ro.debuggable=1` in the archived properties does not bypass these
access and cleanup gaps.

## Decision

Neither candidate satisfies the Stage 1 acceptance criteria in the approved
six-stage development plan (`.omx/plans/n3-0600-temporary-access-development.md`
in this workspace).
Therefore no N3 controller, receiver, player client, build output, or Stage 4
hardware package was created. The existing Goggles 3 guards remain intact.

The next useful input would be a **concrete 0600 access mechanism** with an
understood pre-access identity gate, authorization requirements, all state
changes, a verified inverse for any persistent effect, and a recovery path
that does not depend on a possibly lost USB session. A future access proposal
would still need separate review of its exact operations and residual risks.
The stock-player idea remains an untested design hypothesis.

## Validation

The archived files listed in the evidence index were hashed on this checkout.
The cited native functions were decompiled statically; no archived target binary
was executed. REA sessions were closed and snapshots retained under ignored
`work/n3/temporary-access/`. The JSON evidence index and documentation links
were checked locally. No device or Windows runtime test is claimed.
