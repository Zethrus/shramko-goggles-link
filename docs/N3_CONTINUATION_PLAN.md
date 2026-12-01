# Goggles N3: continuation plan after the stock-control blocker

Prepared 2026-11-30 against repository commit `67937f4`.
**Status: approved; bounded offline pass completed 2026-11-30 with explicit
host-code coverage gaps. No new receiver, device test, or video result.**

The [execution report](N3_HOST_CONTROL.md), [evidence index](n3-host-control-evidence.json),
and [213-row coverage ledger](n3-command-coverage.csv) record the outcome. A1
reached protected-code/container boundaries; A2 examined three candidates without
establishing PC video input; A3 closed the pass with no qualifying live operation.
Stages 4–6 remain conditional. The approved scope below is retained for reference.

A separately approved [Assistant application follow-up](N3_ASSISTANT_CONTROL.md)
has since resolved the installer boundary and traced selected N3/host-service
paths, without identifying a qualifying stock video input. It does not advance
the hardware stages below.

Recommend one bounded investigation from the companion-software side, followed
by a decision. The immediate deliverable is an evidence-backed answer about an
external playback operation. Working video remains conditional on finding one.
The N3 can stay connected and powered off throughout the offline phase.

## Requirements and evidence baseline

The target remains Windows application video over USB from the Windows host (RTX 3060 12GB)
to the owner's N3, firmware reported as `01.00.06.00`. Ubuntu 24/RTX 4060 is the
research host; head tracking is deferred. Keep the goggles unmodified: no root,
ADB enablement, receiver installation, injection, firmware update, partition or
file writes, security/configuration changes, or forced disabled-feature activation.
These requirements are unchanged. [Recorded requirements, lines 3–7](GOGGLES_N3.md)

The owner has already authorized continuing within this scope. The blocker is
technical, not missing general permission. Preparing this plan does not execute
an unspecified device operation. [Current stage status, lines 90–104](N3_STAGE4_GATE.md#stage-status-and-next-decision)

The evidence supports these boundaries:

- The archived UI, local queues, Binder client, native player, and network-source
  setter form a traced local chain. No external PC command supplies its source.
  [UI trace, lines 43–101](N3_UI_IPC.md#the-resolved-playback-chain)
- The preceding pass examined selected external UI commands, not every handler
  behind the 213 configured entries across 23 command sets. Those counts describe
  one registry, not all firmware interfaces. [Coverage limit, lines 105–132](N3_UI_IPC.md#stock-duss-ui-commands)
- Simulator/DMP and the optional liveview controller have concrete availability
  obstacles in the inspected artifacts. Repeating their probes would not resolve
  the missing input operation. [Earlier comparison](N3_STOCK_FOLLOWUP.md#decision),
  [controller gate, lines 21–52](N3_STAGE4_GATE.md#optional-liveview-controller-is-not-enabled-by-the-inspected-configuration)
- Static evidence comes from a reconstructed archive matching the observed build
  string, not a dump of the installed device. Runtime availability is still a
  separate question. [Provenance limits](N3_FIRMWARE_0600.md#method-and-verification-limits)

DJI's current FAQ describes USB sharing from the goggles to DJI Fly on a phone,
memory-card playback, and no flight-simulator support. Its RC Pro HDMI example
also sends the goggles' picture outward. None establishes PC-to-N3 video input.
[DJI FAQ, checked 2026-11-30](https://www.dji.com/goggles-n3/faq)

DJI lists Fly and Assistant 2 on the N3 download page. Assistant's release history
lists N3 activation, firmware updating, and log export; it does not document a
desktop-video receiver there. These applications are possible protocol evidence,
not known streaming solutions. [Official downloads](https://www.dji.com/goggles-n3/downloads),
[Assistant release history, page 8](https://dl.djicdn.com/downloads/dji_assistant/20260423/DJI%20Assistant%202%20%28Consumer%20Drones%20Series%29%20Release%20Notes%282.1.40%29.pdf#page=8)

## A. Bounded offline investigation

### A1. Identify relevant host commands

Inspect one official DJI Fly Android package first. Record its source URL,
version, retrieval date, SHA-256, and any available signature verification.
Prefer a release with evidence of N3/0600 applicability; if only a newer package
is available, keep its firmware compatibility unresolved until matched to 0600.
A hash identifies the inspected file; it does not authenticate its publisher.

Trace N3 model selection and USB command construction around playback, media
source selection, and liveview session control. Separate outgoing goggles video,
phone-side playback, aircraft commands, and other goggles models from commands
that could make the N3 consume PC-supplied media. A URL string or command name
alone is insufficient: retain its caller, serialized fields, destination, and
device-model conditions.

Record which side is the USB host and which interface carries each command. A
phone-session command is not assumed reachable through the PC connection's USB
role. Any required goggles setting change would disqualify that procedure under
the present constraints.

Screen at most one official Windows Assistant 2 package as the secondary lead.
Inspect its N3 transport/model routing; continue into media handling only if an
actual playback/input command is found. Activation/update/log-transfer code is
not a reason to connect the device or invoke those functions.

Use static extraction/analysis on Ubuntu with existing tools. Do not install or
launch either application against the connected goggles. Record inaccessible,
packed, or unresolved code as a coverage gap; do not substitute random command
probes. Keep downloaded packages and analysis under ignored `work/n3/host-control/`.

**A1 output:** a package manifest and command list with direction, model/version
applicability, payload evidence, and exclusions. Zero relevant commands is a valid
result. Limit this pass to two application packages in total; do not drift into
a survey of every DJI app or version.

### A2. Match host evidence to the unexamined firmware boundary

Build a coverage ledger for the existing `commands.json` registry. Reuse earlier
handler evidence and classify every entry as previously traced, newly examined,
excluded with evidence, or unresolved. Reconcile the baseline count of 213 entries;
do not call an entry excluded solely because its name looks unrelated.

Rank new candidates using the host command list and firmware registration/caller
evidence. Follow at most three distinct candidate chains in depth. For each, trace:

1. USB/network ingress and actual command registration.
2. Destination routing, peer/authentication checks, and normal-boot availability.
3. Payload decoding and how a PC-selected source or encoded video reaches an
   enabled player. Include a different stock player only if concrete evidence
   points to it; the known URI player is not assumed to be the only architecture.
4. Start, stop, error handling, and return to the normal UI.
5. Media direction, framing, and any host network requirements.

Resolve indirect calls or dispatch tables where needed; distinguish unresolved
edges from proven absence. Reuse the retained local-player trace instead of
decompiling that chain again. Do not reinterpret its GUI/Binder identifiers as
USB commands. [Identifier boundaries, lines 77–101](N3_UI_IPC.md#why-the-gui-message-cannot-be-sent-directly-over-usb)

**A2 output:** the coverage ledger and up to three evidence chains, each ending at
a concrete input operation or a named blocker. No firmware change or runtime
feature activation is part of this work.

### A3. Make the decision before preparing hardware work

A candidate qualifies only when all of the following can be documented:

- An N3/0600-relevant stock command and its endpoint, payload, routing, and
  availability conditions; any remaining runtime availability question must be
  answerable by the proposed bounded test.
- A concrete relationship to media input/source selection, not just connectivity,
  a status reply, file transfer, or video output from the goggles.
- Understood effects, expected response, useful failure interpretation, and a
  stop/cleanup procedure that respects the unmodified-device requirement.
- A reason the specific live test would settle a remaining uncertainty.

If one qualifies, prepare the exact diagnostic and tests locally before requesting
device participation. If none qualifies, publish the negative result and remaining
coverage gaps, then stop this research pass. Do not automatically add more app
versions, deeper firmware branches, scans, or repeated identity/ARP tests.

Deliverables are [the report](N3_HOST_CONTROL.md),
[evidence index](n3-host-control-evidence.json), and
[command-coverage ledger](n3-command-coverage.csv), with updates to project status.
These were produced by the approved offline pass. Raw proprietary artifacts stay
local; the fork contains findings, hashes, relevant addresses, and redacted
evidence references.

**Offline completion criterion:** a reproducible candidate dossier meeting the
criteria above, or a bounded negative report naming the exact unexamined edges.
Neither outcome alone proves live video or that root is necessary.

## B. Conditional return to the existing stages 4–6

### Stage 4: one relevant stock control test

This stage remains blocked until A3 identifies a qualifying operation. Prepare
the endpoint/request, expected reply, transient UI effects, timeout, receive cap,
request limit, and cleanup before execution. If host addressing or firewall
changes are necessary, specify their exact USB-only scope and restoration steps.
Do not invent a port, PC address, or packet format in advance.

Implement a dedicated diagnostic only when justified. Preserve the existing
default of no device access without explicit execution. Use fake transports to
test identity mismatch, malformed replies, timeouts, cancellation, disconnects,
and cleanup before the live session. Existing references are
[the bounded ARP tool](../scripts/probe_n3_arp.py) and
[its tests](../tests/test_probe_n3_arp.py); its packet format is not a media protocol.

Present the concrete operation and material effects to the owner, consistent with
the earlier test-specific review requirement. Do not ask again for general research
permission. Then request power-on and confirmation that the normal interface is
visible, and pause device-dependent work until the owner explicitly confirms it.
Re-identify the device; cached enumeration cannot confirm operating state.
Execute only the specified test, clean up, record the result, and promptly say
when the goggles can be powered off.

Success requires the relevant protocol response and expected UI behavior, where
applicable. A connection or generic acknowledgment is insufficient. A failure
returns to analysis of that result; it does not authorize alternative commands.
[Existing stage gates, lines 164–174](N3_UI_IPC.md#decision-and-remaining-stages)

An observation of an official application session is optional, not a prerequisite
or promised shortcut. Propose it only if a specific action can answer a named
protocol question and its capture method is feasible. Capturing USB traffic on
this laptop does not observe a separate phone-to-goggles cable. Do not require a
phone modification, new hardware purchase, settings change, or firmware update
to obtain such a capture under this plan.

### Stage 5: visible synthetic video

After useful control and source/start/stop behavior are established, prepare a
session of at most 30 seconds with a moving test pattern and visible counter.
Derive codec, dimensions, cadence, container, and transport from the N3 evidence;
the Goggles 3 Eyepiece profile is not assumed compatible.

The owner must see the recognizable image and advancing counter inside the N3.
Confirm stop, return to the normal UI, and cleanup of temporary host state.
Transmitted bytes or successful PC-side decoding do not pass this milestone.
No image means stop and inspect the evidence, without trying a series of guessed
formats or activation commands. [Prior video gate](N3_UI_IPC.md#decision-and-remaining-stages)

### Stage 6: Windows application integration

Only after repeatable N3 video, obtain the target PC's Windows version/build, relevant
USB/network driver state, and the first real application to validate. Reuse the
existing capture/NVENC code where compatible, with an explicit N3 stock backend
and no head-tracking dependency. N3 must never fall into the Goggles 3 root or
deployment path. Preserve ambiguous-device rejection.
[Model gate](../orchestrator/device_profiles.py),
[guard coverage](../tests/test_device_guards.py),
[sender](../eyepiece-pc/eyepiece_pc.py)

Validate encoding/framing with a host mock before hardware. Recheck and repair the
previously identified stale argument construction in the sender self-test when
sender work begins; do not cite the old harness as passing.
[Harness](../eyepiece-pc/selftest.py), [sender options](../eyepiece-pc/eyepiece_pc.py)

Carry forward the proposed acceptance checks: one selected application displayed
and updating for five minutes; three successful cable disconnect/reconnect cycles;
clean exit and restoration of temporary host state; ordinary stock UI after a
power cycle; no root, install, firmware/configuration change, or head-tracking
requirement. Record performance measurements without promising a frame rate or
latency in advance. Physical Goggles 3 regression testing remains pending until
that hardware is available. [Existing hardware-validation limit](GOGGLES_N3.md#what-is-implemented)

## What is needed from the owner

- **Now:** nothing additional. The goggles can remain powered off. The supplied
  firmware, host preference, and unmodified-device constraint are enough to plan
  and perform the offline investigation.
- **If a specific stock test qualifies:** a short powered-on session with the
  existing USB cable, normal-interface confirmation, and the owner's observation
  of the result. Review the actual test's effects first.
- **Only if official-app observation is justified:** the phone platform/app
  version or the Windows host's existing Assistant version, as relevant to that exact test.
  No phone availability, installed app, or capture setup is assumed now.
- **After visible video:** the target PC's Windows version/build and the application to
  use for the Windows milestone. Technical inventory can be collected when access
  is available; no manual command-running handoff is required now.

## Stop conditions and alternative decision

Stop a candidate when it requires disabled-feature activation, storage writes,
privileged execution, an unknown side effect, an incompatible build, or an
unestablished launch/control path. Do not send a command merely because its name
looks read-only: the previous ability-report handler changed media state.
[Concrete example, lines 54–62](N3_STAGE4_GATE.md#a-misleading-capability-query-name)

If this bounded pass produces no qualifying input route, recommend pausing stock
hardware experiments until new evidence appears. Continuing to request power-on
would not fix the missing protocol. The owner may separately choose a feasibility
plan for a privileged route, but this plan neither selects nor authorizes it.

That separate design would need 0600-specific compatibility and recovery work:
the previously reviewed N3 loader's fixed offsets do not fit the inspected 0600
library, and temporary root does not imply installed files disappear on reboot.
[Root-risk review, lines 18–53](N3_ROOT_RISKS.md#1-a-concrete-0600-loader-mismatch)
No automatic firmware update, root attempt, or reuse of that loader follows a
negative stock result. Root is still not proven necessary.

## Verification and record keeping

For the offline phase, validate package/artifact hashes, evidence references,
command-ledger counts, model/version applicability, and each candidate's complete
or explicitly incomplete control chain. Close analysis sessions after exporting
their evidence. Validate JSON, document links, and the Git diff before publishing.

If diagnostic or sender code is later changed, run the affected tests and relevant
existing guard/DUML checks; use mocks before any approved live session. Do not run
the Goggles 3 deployment walkthrough on the N3. Record separately what was proven
statically, in host simulation, on the N3, and on the Windows host.

This planning change itself requires document/link/diff checks. It makes no
application-test, new firmware-analysis, or hardware-validation claim.
