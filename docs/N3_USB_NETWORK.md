# Goggles N3: USB networking and stock service investigation

Investigated 2026-11-30 on the owner's N3, firmware reported as `01.00.06.00`.
**A peer on the stock N3 USB link answered ARP for `192.168.60.2`.** The approved check
succeeded on its first request and stopped immediately. No IP application traffic, listening
service, player-control command, or live PC video has been demonstrated.

The earlier passive check found a working USB network link but no traffic. Offline analysis
then recovered `192.168.60.2` as the stock `rndis0` address. The subsequent active result
below verifies address resolution on the live link without modifying the goggles.

The subsequent approved [offline service investigation](N3_STOCK_SERVICES.md) traced
an actual FTP listener implementation, system transports, and media/player dispatch.
It found no suitable service experiment: the stock network player still lacks a traced
external source-selection operation. No additional device traffic or host configuration
change occurred. The goggles can remain powered off.

## Completed live check

The owner connected the powered-on goggles using the same USB-A to USB-C cable and
authorized inspection of cached host state and passive network observation.

- Cached product `Goggles_N3`, VID:PID `2ca3:0020`, configuration 1, and 480 Mbit/s
  enumeration matched the previous observation. Throughput was not measured.
- The USB network interface was mapped through sysfs to N3 interface 0, with `rndis_host`.
  Linux reported `UP`, `LOWER_UP`, and carrier 1. Its displayed operational state was
  `UNKNOWN`; that field did not negate the carrier indication.
- The **Ubuntu-side interface** had no IPv4 or IPv6 address, routes, or cached neighbors.
  NetworkManager reported it managed but disconnected, with no active connection profile.
  These observations do not reveal the goggles' own IP address.
- Interface counters were zero for transmitted/received packets, bytes, and errors at
  the first network snapshot (20:06:48 UTC) and the final snapshot (20:10:18 UTC).
- Incoming Ethernet capture was restricted to this interface, without promiscuous mode,
  with a 2,048-byte snapshot limit and a 256-packet cap. The final pcap is a valid 24-byte
  Ethernet capture header with **zero packet records**.
- The full cached USB report matched before and after the observation.

No test packets, DHCP request, address assignment, route change, interface activation,
USB control probe, ADB command, or video payload was sent by this diagnostic. No goggles
files, firmware, software, or settings were changed. The zero host counters also provide
evidence that the interface carried no ordinary host network traffic during the snapshots.
They do not measure USB enumeration/control traffic.

### Capture cleanup limitation

The intended 45-second capture deadline did **not** cleanly terminate the capture.
Ubuntu's tcpdump AppArmor profile rejected its initial output path inside the hidden
worktree directory; output was then redirected through the host shell. The capture
started, but the profile also rejected termination signals from the application's profile.
The timeout wrapper exited while tcpdump remained alive. A process-specific termination
helper using the existing unconfined profile stopped that verified capture process.
No AppArmor policy was edited or disabled.

The final pcap was flushed at 20:10:34 UTC, and a process inventory confirmed that no
tcpdump remained. Exact capture-start timing and final tcpdump packet/drop statistics
were not retained; this must not be reported as a successfully enforced 45-second window.
The valid empty pcap and separate kernel-counter snapshots support the limited finding
of no observed traffic. Raw local records are ignored under `work/n3/`; MAC-derived
interface names, host MAC addresses, and credentials are not published.

**Interpretation:** passive silence does not demonstrate a missing network stack, closed
ports, or the absence of a receiver. In particular, a static-address endpoint need not
advertise itself to an unconfigured host.

## Offline address evidence

The same reconstructed 0600 system image from the [firmware investigation](N3_FIRMWARE_0600.md)
was inspected read-only. It is a third-party archive matching the observed E3T build string,
not a dump of the owner's device, and DJI signatures were not authenticated.
The [evidence index](n3-usb-network-evidence.json) records hashes and function references.
No extracted script or firmware executable was run.

1. `/system/etc/device_table.json` identifies `E3T_ZV300` and declares
   `host_info.rndis0_ip = "192.168.60.2"`.
2. `dji_sys::sys_load_config_from_json` (`0x179720`) reads this file and its
   `rndis%d_ip` entries. `sys_device_read_rndis_ipconfig` (`0x199260`) retains each value.
3. `sys_uevent_init` (`0x1add90`) triggers existing RNDIS network discovery. The event
   listener (`0x1ae6c0`) classifies `rndis` network events as type 1 and queues them.
4. `device_sm_net_connect` (`0x195930`) handles that type. For interface index 0 it
   prefers an existing `dji.sys.ip` property, then the retained configuration, then
   the fallback `192.168.42.2` if neither exists.
5. `sys_device_set_ip_for_general_net` (`0x193080`) calls
   `sys_set_interface_ip` (`0x186cd0`), whose implementation constructs the interface
   address-setting command. This is evidence of shipped behavior, not a command we ran.

Addresses include Ghidra's `0x100000` load base. The function evidence establishes more
than a disconnected IP-address string, but the actual live property, interface state,
firewall rules, and successful execution of this exact internal path remain unobserved.
The subsequent ARP response confirms an answering peer at the candidate address, without
revealing the runtime property or proving how the address was configured.

`product_config.sh` sets `dji.network_service` to 0 during normal boot. This does **not**
by itself disable the separate `dji_sys` RNDIS setup traced above. The script also enables
`dji.ftpd_service`. The later [service trace](N3_STOCK_SERVICES.md#ftp-transport-and-side-effects)
established an implemented wildcard TCP listener on port 21, login, and file-transfer
dispatch. Live reachability remains unknown, and no playback operation was identified.
A banner or port scan would not resolve the missing player-control path.

## Approved ARP experiment — completed once

The owner approved the procedure below. Before running it, the owner clarified that the
enumerated goggles were only charging. **No ARP request was sent in charging mode.** The
owner then powered on the goggles and confirmed the normal interface was visible. Fresh
cached inventory identified the new USB instance and its network interface before execution.

The run started at **2026-11-30 20:32:15.789400 UTC**:

- One 60-byte Ethernet ARP request was sent for `192.168.60.2`, with sender IP `0.0.0.0`.
- One 42-byte Ethernet frame was received: ARP reply opcode 2, sender IP `192.168.60.2`,
  and target IP `0.0.0.0`. Ethernet and ARP source MACs agreed; the target MAC matched
  the selected host interface. The reply arrived on that bound interface.
- The first matching reply stopped the exchange. No second request or follow-up command
  was sent. The transfer phase, including socket setup, took 2.334 ms; the full tool run,
  including cached preflight and postflight, took 18.093 ms. **Neither is video latency.**
- The socket closed without error. Cached USB/network identity matched afterward. Host
  addresses, routes, and neighbors were unchanged; the host interface still had no IP address.
- Kernel interface counters increased by one transmitted and one received packet, with no
  error increments. The driver-reported byte deltas were 104 TX / 28 RX; these differ from
  the raw Ethernet frame lengths and are not used to infer throughput or extra packets.

The source and private report hashes, reply fields, and validation results are retained in
[the public metadata index](n3-usb-network-evidence.json). Full reports and MAC addresses
remain under ignored `work/n3/arp-001/`. The raw-socket permission check used an unbound,
protocol-zero socket and sent/received nothing. No tcpdump process or external timeout
wrapper was used for this experiment.

### Tool and offline validation

[`scripts/probe_n3_arp.py`](../scripts/probe_n3_arp.py) uses Python's standard library and
the existing exact N3 descriptor guard. Its default prints the fixed plan without USB,
network inventory, or socket access. Execution requires both `--execute` and a new
`--output` file; existing evidence is never overwritten. It opens a nonblocking packet
socket with receiving disabled, then binds only the selected interface and ARP EtherType.
It does not enable promiscuous mode or alter interface configuration. This follows the
[Linux packet-socket interface](https://man7.org/linux/man-pages/man7/packet.7.html) and
[Python socket address/API conventions](https://docs.python.org/3/library/socket.html).

Before the live run, 16 new tests passed with fake sockets, cached fixtures, and fake time.
They cover the fixed wire format, wrong/malformed replies, interface changes, deadline and
rate limits, receive budgets, failed/partial sends, cleanup, default nonexecution, and report
preservation. All **64 repository unit tests** and the existing DUML self-check passed.
No Windows video or live Goggles 3 regression is claimed by these checks.

### Approved bounds

Question: does the connected stock N3 answer address resolution for `192.168.60.2`?

- Re-identify one N3 from cached USB data and map only its RNDIS network interface.
  Require the known descriptor fingerprint, the existing link-up state, no bridge/master,
  and an unchanged mapping immediately before transmission. Stop on ambiguity or change.
- Send at most **three Ethernet ARP requests**, no faster than one per second, with an
  overall five-second transfer deadline. Stop on the first valid matching response.
  Limit received data to 64 frames / 65,536 bytes and close the socket in all outcomes.
- Use the current interface MAC, Ethernet destination broadcast, EtherType `0x0806`,
  Ethernet/IPv4 ARP request opcode 1, sender IP `0.0.0.0`, zero target hardware address,
  and target IP `192.168.60.2`. This follows the probe packet format in
  [RFC 5227 section 1.1](https://www.rfc-editor.org/rfc/rfc5227.html#section-1.1).
  It does not claim or assign the target address to the PC; no ARP announcement follows.
- Accept a reply only on the selected interface with Ethernet/IPv4 ARP fields of the
  expected lengths, opcode 2, sender IP `192.168.60.2`, consistent nonzero unicast sender
  MAC fields, and target fields matching the request's sender. Ignore outgoing copies.
- Use a bounded host socket operation; do not reuse the failed external timeout wrapper.
  Validate the packet/parser and cleanup path offline before an approved run.
  Host administrator access is needed for the raw network socket, not goggles root.
- Do not assign a host IP, start DHCP, scan ports, contact ADB, send a proprietary command,
  switch modes, or transmit video as part of this check. No automatic follow-up requests.

A reply establishes a reachable peer answering for that address on this USB link; proxy
ARP or routing can affect ownership, so it is not proof of a local video listener. A timeout
remains inconclusive. Any application-level test still needs a specific identified stock
service, a reviewed request, and separate authorization.

The one approved run is complete; it does not authorize repeat probing or application-level
requests. The subsequent approved offline service/player-control pass is now complete;
its [negative result and remaining gaps](N3_STOCK_SERVICES.md#remaining-evidence-gaps-and-next-decision)
do not justify a new live experiment. The working ARP path does not bypass the previously
established simulator/DLNA activation obstacles. Further hardware testing needs a specific,
understood operation that advances the video investigation. The goggles can remain powered off.
