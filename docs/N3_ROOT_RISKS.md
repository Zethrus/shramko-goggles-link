# Goggles N3: risks of a rooted video route

Research date: 2026-11-30. **Do not run the published rooted streamer on the owner's
`01.00.06.00` firmware as-is.** This is a source/static review, not a rooting attempt,
device recovery test, or approval to change the goggles.

The reviewed project is
[E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/tree/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9),
pinned to `1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9`. That remained current `main` during
the review. It reports testing on **0900**, not 0600. Its reported PC-streaming success
has not been reproduced here.

Root is an access level. The risk depends on the commands, files, and processes used after
obtaining it. A temporary privileged session does not itself imply a firmware flash, and
an installed receiver is not automatically removed when temporary root ends. The findings
below distinguish this implementation's behavior from possible failure outcomes.

## 1. A concrete 0600 loader mismatch

The required `n3mods` loader directly dereferences two fixed offsets relative to
`libew_gls.so`: `0x6316bf0` and `0x6319460`.
[Loader source](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/modloader/n3mods.c#L33-L53).

Both offsets fall **outside every `PT_LOAD` segment** of `libew_gls.so` extracted from the
matching 0600 archive. This is more than an untested version label: those offsets cannot
identify the intended slots within that archived library. The actual process memory map
was not observed; an invalid read might fault or read some unrelated mapping. Either outcome
makes the loader unsafe to reuse unchanged. File hashes, all segment ranges, and the offset
check are in [n3-stock-followup-evidence.json](n3-stock-followup-evidence.json).

The host's streaming start path checks root and installed files but has no exact 0600
compatibility gate before remounting `/vendor` and starting the patched UI.
[Start path](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/app/n3live.py#L128-L192).

**Consequence:** a UI crash or black screen is plausible before the first video frame.
A future 0600 design must verify or eliminate these dependencies before any device trial.

## 2. Temporary runtime changes and persistent file changes differ

The streamer remounts `/vendor` read-write, copies receiver/overlay modules there, and
starts a patched UI. Its stop path kills streaming processes and restarts the stock UI;
it does not delete the installed modules. A reboot can end the running modified session
without returning the filesystem to its original state.
[Installation and stop paths](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/app/n3live.py#L165-L239).

The streaming start sequence does not protect its read-only remount with a `finally` block,
and its shell helper suppresses command failures. An interrupted or failed operation may
leave files partially installed or `/vendor` writable. Recovery would require explicit
cleanup and verification; reboot alone is not an uninstall procedure.

**Consequence:** adopting this project changes the goggles on disk and violates the current
unmodified-device requirement. A future implementation should minimize writes, preserve
original files, verify hashes, and guarantee and verify cleanup after failures.

## 3. Loss of the normal UI and USB recovery channel

The hardware-video module forks, closes inherited display descriptors, and kills its stock
UI parent to release the display plane. Decoder/sink failure afterward can leave the display
black or frozen. Recovery depends on restarting the original UI through retained control
access or power-cycling.
[Display takeover](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/mods/h264/h264live.c#L835-L870).

Changing the USB composition for ADB also disconnects/re-enumerates the device. Upstream
reports a sequence in which stopping `adbd` while the ADB FunctionFS function remained
composed removed all USB interfaces until reboot.
[USB recovery observation](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/docs/ADB-ROOT.md#L84-L97).

**Consequence:** even a recoverable runtime failure can remove the software control channel.
These recovery observations are from the upstream environment; recovery on 0600 is untested.
A future trial would be a bench-only session with a verified recovery procedure, followed by
a stock restart and normal-interface check before any return to flight use.

## 4. Network exposure and hangs

The root bootstrap starts an unauthenticated TCP shell on port 4444. Any peer that can reach
that device port can obtain the same privileged shell. A PC application crash does not
necessarily stop the listener on the goggles.
[Shell bootstrap](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/app/tools/spawn_shell.py#L19-L32).

The video module binds port 5572 on all IPv4 interfaces and accepts a client without
authentication. It checks a maximum access-unit size of 1 MiB, but socket reads have no
deadline and the wait for decoder input buffers has no timeout. Stalled clients or decoder
failures can hang the display session. This is exposure to reachable peers, not evidence
that the goggles are reachable from the public Internet.
[Receiver and waits](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/mods/h264/h264live.c#L1043-L1115).

Compressed input reaches proprietary OMX/decoder code after framing checks. Decoder crashes
or driver hangs are plausible; a decoder vulnerability or exploit was not demonstrated.
A future port should restrict reachable listeners, close the bootstrap shell promptly,
validate its stream parameters, impose timeouts, and restore the stock UI on failure.

## 5. System corruption is the severe failure category

The reviewed streaming path does not intentionally write `/system`. That distinction matters:
using temporary root is not the same action as flashing or overwriting system files.
However, root makes such mistakes possible. Upstream reports dm-verity configured with
`restart_on_corruption` and no known recovery for an unmatched system-partition modification.
The likely mechanism is boot/runtime verification failure; permanent unrecoverability on
the owner's device has not been independently established.
[Upstream safety findings](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/docs/SAFETY.md#L8-L20).

**Consequence:** a wrong privileged command or partition write can be much more serious than
a frozen UI. A PC-video experiment should never involve `/system`, boot/verity partitions,
firmware flashing, or unreviewed general-purpose privileged commands. No reliable failure
probability can be assigned from this source review.

The original [Goggles 3 deployer](../orchestrator/deploy_goggles3.py) also modifies SELinux
state through `/dev/mem`. That is a different mechanism and must not be carried into an N3
port. E420Z's documented route keeps SELinux enforcing; it does not require that kernel-memory
patch. Wrong kernel addresses would add an avoidable crash/corruption risk.

## 6. Source provenance, updates, and support

The receiver and loader have source and a build path. Build reviewed, pinned sources locally
and record hashes instead of trusting an opaque prebuilt privileged module. This reduces
binary-provenance uncertainty; it does not fix incompatible firmware addresses or vendor ABI
assumptions. The upstream build disables stack protection, another detail to reassess for
native code receiving network data.
[Build script](https://github.com/E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP/blob/1bc71d635751c0cbd0bba0b5bf85bbfda88c15e9/sdk/build.ps1#L28-L39).

Future firmware changes may invalidate offsets, component assumptions, or the access method;
compatibility must be gated by the actual build. No update or downgrade is recommended here.
DJI's published warranty policy excludes damage caused by unauthorized modifications.
That creates a potential repair/support cost; it is not a determination that all of the
owner's coverage or statutory rights automatically disappear.
[DJI policy](https://m.dji.com/warranty_policies).

## What a future approval would need to cover

The current package is not ready for a 0600 device trial. If the owner chooses to consider
privileged execution, prepare a separate concrete proposal that:

1. Verifies the access method and every required ABI/address against 0600, with a fail-closed
   build/hash gate before any mutation.
2. Compares calling the existing stock player against installing a minimal custom receiver,
   aiming to avoid the unrelated menu loader and unnecessary filesystem writes.
3. Lists every device-side change, what persists after reboot, and the exact rollback path.
4. Builds and hashes any injected code from source; prohibits system/boot/verity writes and
   the Goggles 3 kernel-memory SELinux method.
5. Adds timeouts, verified cleanup, restricted listeners, and a documented UI/USB recovery
   procedure before proposing one bounded video test.

This follow-up implements none of those on-device actions. The original stock-only constraint
continues to apply until the owner explicitly changes it.
