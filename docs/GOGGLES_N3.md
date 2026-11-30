# Goggles N3: stock USB investigation

Updated 2026-11-30. **Video input is unproven.** The first milestone is live Windows application
video over USB on an unmodified N3. Head tracking is deferred. The target host is EDISON
(Windows, RTX 3060 12GB); the investigation machine is the owner's Ubuntu laptop (RTX 4060).
The owner's firmware reading is **`01.00.06.00`**. No device command has independently confirmed
or normalized that version.

## What is implemented

- `scripts/probe_n3.py` reads cached Linux sysfs descriptors with Python's standard library.
  It does not open `/dev/bus/usb`, claim interfaces, send USB requests, invoke ADB, install
  drivers, or change settings. Its separate `--request-plan` option only prints proposed bytes.
- Model checks protect the launcher's stock and existing-ADB paths, the lower-level USB
  enable operation, the elevated driver-binding entry point, and direct receiver deployment.
  They require explicit Goggles 3 evidence. Generic DJI names, `e3t` alone, a `dji_glasses`
  process, a shared VID/PID, conflicting model fields, and partial `zv902` matches do not qualify.
- ADB selection uses its device list without shell probes. A selected serial stays pinned and
  is checked again before deployment. Multiple DJI candidates stop selection. The USB path
  also stops when multiple physical devices share its VID/PID, including a drone alongside
  goggles: the existing libusb0 backend cannot reliably pin its links to one physical device.

The capture/encoder and Goggles 3 receiver code are unchanged. Goggles 3's former unknown-model
fallback is intentionally removed. A real Goggles 3 whose cached product name or ADB identity
cannot be recognized will now stop; a live Windows/Goggles 3 regression run is still required.
`Goggles.open()` on Linux/macOS may query standard USB descriptors; only the dedicated sysfs
collector is the passive inventory tool.

## Observed on the connected N3

The powered-on goggles were connected directly from laptop USB-A to goggles USB-C. Collection
read cached attributes only. The redacted fixture is [n3_usb_cache.json](../tests/fixtures/n3_usb_cache.json).
Its binary descriptor data contains string indexes, not the string values or serial number.

| Field | Observed value |
| --- | --- |
| USB product, serial suffix removed | `Goggles_N3` |
| VID:PID | `2ca3:0020` |
| USB descriptor version / device revision | `2.10` / `0504` |
| Enumerated speed | 480 Mbit/s; throughput was not measured |
| Configuration | 1, eight interfaces, alternate setting 0 |
| Interfaces 0–1 | RNDIS, `rndis_host` |
| Interface 2 | Mass storage, `usb-storage` |
| Interfaces 3–7 | Vendor bulk `ff/43/01`, no kernel driver bound |
| Interface 4 | Bulk OUT `0x04`, IN `0x85`, 512-byte packets |
| Descriptor size | 231 bytes |
| Descriptor SHA-256 | `467f73edfc4665762ab3c3633aff7cd25a03483d3ae7d340e4a51098147f9ee0` |

No ADB-class interface appears in this configuration. `0504` is a USB device revision, not
an independently established goggles firmware version. Unbound vendor interfaces are not by
themselves a driver problem. Enumeration establishes that the cable carries data; it does not
establish a video receiver, sustained throughput, or Windows driver compatibility.

Run the collector from the repository root on Linux:

```bash
python3 scripts/probe_n3.py
python3 scripts/probe_n3.py --output /tmp/n3-usb-report.json
python3 scripts/probe_n3.py --request-plan
```

Exit codes for inventory are 0 for one fully read DJI device, 1 for none, and 2 for incomplete
reads or multiple DJI devices. These codes never indicate streaming support. Unknown product
names are redacted rather than guessed. `--sysfs-root` accepts a saved cache directory for tests.
Windows collection is still pending on EDISON; the script does not fall back to libusb or ADB
when a sysfs cache is unavailable.

## What the stock protocol evidence establishes

The pinned [goggles-bridge protocol](https://github.com/Ammaar-Alam/goggles-bridge/blob/b307f4d08f3c361a5b823094d487328dd7d08738/docs/PROTOCOL.md)
uses this interface layout for stock Goggles 2 video. Its
[control serializer](https://github.com/Ammaar-Alam/goggles-bridge/blob/b307f4d08f3c361a5b823094d487328dd7d08738/goggles_bridge/control.py)
defines the heartbeat and identity requests proposed below. This is transport evidence, not
an N3 compatibility claim. The same project's
[retail Goggles 3 experiment](https://github.com/Ammaar-Alam/goggles-bridge/blob/b307f4d08f3c361a5b823094d487328dd7d08738/docs/research/GOGGLES3.md)
got valid identity replies and successful video transfers without any picture on that firmware.

The upstream [session implementation](https://github.com/Ammaar-Alam/goggles-bridge/blob/b307f4d08f3c361a5b823094d487328dd7d08738/goggles_bridge/session.py)
rejects unfamiliar identities even with simulator activation disabled. Therefore, its ordinary
probe cannot be treated as an authoritative N3 compatibility test. A diagnostic must record an
unknown identity without assigning it Goggles 3 capabilities.

[N3 mobile protocol research](https://github.com/samuelsadok/dji_protocol/blob/50c71b65fdb6825783f724e5cd3c1f09c2aa88ce/usb_mobile_protocol.md)
demonstrates video leaving the goggles. It does not demonstrate the reverse path.
[DJI's FAQ](https://www.dji.com/goggles-n3/faq) does not support flight simulators or HDMI input.
The existing project's Eyepiece receiver requires goggles-side installation; it cannot satisfy
the unmodified-device requirement. No suitable stock N3 video receiver has been established.

## Proposed next experiment — not executed

Purpose: determine whether this N3 firmware answers the known PC heartbeat and identity requests.
These are active protocol messages, not passive reads. They do not request root, simulator mode,
firmware changes, file writes, or video playback. Their N3 behavior is not yet verified.

Preconditions: one N3 with the recorded interface layout; interface 4 alternate setting 0
already active; access allowed by the host; no bound driver requiring detachment. Stop on
ambiguity, missing permissions, a busy interface, or a descriptor mismatch. Do not reset the
device, change configuration/alternate setting, detach a driver, or install a host rule to
make the test proceed automatically.

Use source type/ID `10/1`, DUML V1, acknowledgment requested (`0x40`), bulk OUT `0x04`, IN `0x85`:

| Order | Command | Destination type/ID | Sequence | Payload | Entire packet, including CRCs |
| --- | --- | --- | --- | --- | --- |
| 1 | Heartbeat `00/00` | `28/0` | 0 | `000020000000` | `551304032a1c0000400000000020000000b5b2` |
| 2, only after successful heartbeat | Identity `00/ff` | `28/1` | 1 | `00` | `550e04662a3c01004000ff002b4b` |

Maximum **two outgoing packets**, one attempt per request. Each write has a 500 ms timeout;
each reply has a 1,000 ms deadline, read in intervals of at most 50 ms. The entire experiment
has a 3,000 ms deadline and a 65,536-byte receive limit. No periodic heartbeat, retries, route
scan, firmware-manifest query, simulator activation, or forced video. Release the interface
and close the handle at the end, including on failure.

Before accepting a reply, validate its V1 header, declared length, CRC8, CRC16, response flag,
unencrypted framing, reversed source/destination, command, sequence, and leading success byte
`00`. Reassemble split/coalesced frames within the receive bound. Unrelated advertisements
do not count as replies. A timeout, rejection, malformed reply, or disconnect ends the test.
Record any returned identity as data; do not assume its model code or interpret a build date
as the firmware version. Review diagnostic strings before sharing them publicly.

The offline packet plan is implemented; the active transport and reply parser are not. They
must be built and tested with fake transfers before this experiment is run. Current approval
covers host changes and preparation, **not sending these packets**.

## Decision gates after identity

1. A valid identity reply establishes the control route only. Compare the resulting identity
   with primary-source stock-receiver evidence. Lack of a reply establishes only that this
   bounded exchange failed.
2. A simulator or video experiment needs specific receiver evidence and a separately reviewed
   procedure. If no candidate is established, stop the port as unproven under the stock-only
   constraint; do not infer hardware impossibility or substitute a rooted solution.
3. If a candidate is established, prove a known picture and moving counter through the lenses.
   Then integrate a separate stock backend with EDISON's capture/NVENC path. Keep head tracking
   deferred and discover N3 decoder limits independently of Goggles 3's encoder constraints.
4. Validate a real application for five minutes, three cable reconnects, and a power cycle
   returning to the ordinary stock UI. Measure displayed cadence and latency separately from
   sent frames. Windows version/driver inventory and a live Goggles 3 regression remain pending.

## Checks for this phase

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python3 orchestrator/duml.py
git diff --check
```

Tests use the captured descriptors and fake USB/ADB operations. They cover malformed/truncated
descriptors, redaction, ambiguous selection, blocked modification calls, exact identity matching,
and the supported Goggles 3 branch. Validation passed: 26 tests, the DUML self-check, AST parsing
of all 17 Python files, and the seven existing waiting simulations with a fake clock and USB
inventory. The real N3 has only been used for cached descriptor reads.
Neither Windows streaming nor live Goggles 3 regression has been run. The pre-existing sender
loopback harness has a stale argument Namespace (missing `encoder`) and remains a separate
repair before streaming work; this phase does not claim a passing FFmpeg end-to-end test.
