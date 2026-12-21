# Can the bundled N3 receiver run on firmware 01.00.0600?

**Keep the H.264 sender. Leave live video disabled on 0600.** The archived firmware
contains records for both DJI libraries the receiver loads. The records do not tell us
whether those libraries implement the functions, memory layouts and display behavior
the receiver expects. There is no confirmed incompatibility at that boundary either.

This offline review covers the [OpenN3Display v0.4.2 receiver](../goggles-mods/dist-n3-video0/README.md)
in Linux branch revision `ee9cc617` on 2026-12-21. The owner reported `01.00.0600`.
The [archive study](../docs/research/n3/N3_FIRMWARE_0600.md) describes a matching version
label. It did not authenticate the archive or compare its files with this headset.

## What matches and what remains open

| Dependency | Receiver targeting 0900 | Evidence for 0600 | What still needs verification |
|---|---|---|---|
| Android runtime | AArch64 ELF, `/system/bin/linker64`, `libc.so` and `libdl.so`. The [0900 readiness report](../docs/research/n3/N3_0900_READINESS_REPORT.md) found the loader. | [64-bit player components](../docs/research/n3/n3-0600-decoding-player-evidence.json) reference both runtime libraries. | The loader can resolve the receiver's imports and load both DJI libraries. |
| DJI hardware abstraction library | `libduml_hal.so` provides initialization, memory allocation, mapping and display functions. | [Archive inventory](../docs/research/n3/n3-stock-followup-evidence.json) records 944,976 bytes, SHA-256 prefix `0e3e489bbb69`. | Exported functions, argument layouts and callback behavior. |
| DJI decoder library | `libduml_vcodec.so` attaches the decoder and submits buffers. | [Library inventory](../docs/research/n3/n3-stage4-gate-evidence.json) records 302,080 bytes, SHA-256 prefix `1ea128023f42`. | Decoder initialization, H.264 output and buffer return. |
| Shared memory | The receiver opens `/dev/ion0` and maps stream and NV12 frame pools. | The retained indexes contain no device or buffer layout confirmation. | Availability, allocation limits, alignment and descriptor compatibility. |
| Presentation | It requests VIDEO0 plane 4 on display controller 0 through `/dev/dji_display`, then registers a frame return callback. | The [player study](../docs/research/n3/N3_0600_DECODING_PLAYER.md) records a 1920×1080 LCD configuration. | Plane availability, blending, frame ownership and return timing. Resolution alone settles none of these. |
| H.264 decoding | The receiver opens `/dev/vdec0` with reordering disabled. | The player study records AVC and HEVC declarations. The separate [0600 community report](README.md#how-to-interpret-the-community-reports) describes a different player. | A moving picture through this specific H.264 receiver. |
| Stop and recovery | The [host controller](../orchestrator/n3_video0.py) coordinates the stock display and receiver. The receiver also handles loss of its client. | The archived stock player may share a backend with the DJI interface. No end-to-end recovery result exists here. | Return to the normal DJI display after stop, USB loss and restart. |

The [stock comparison](../docs/research/n3/N3_STOCK_FOLLOWUP.md) found simulator mode
disabled on both releases. Remote playback was enabled on 0900 only. Neither finding
establishes a stock USB input for a live PC simulator. A [community comparison](https://github.com/AndriiShramko/shramko-goggles-link/pull/70#issuecomment-7371273186)
reported different hashes for the UI and two other decoder components. It did not compare
the two DJI libraries above, so those differences cannot establish a change in their interfaces.

## What the receiver actually checks

The [receiver source](../goggles-mods/dist-n3-video0/src/n3_video0_rx.c) loads the DJI
libraries at runtime in `load_hal`. Looking at the ELF's linked libraries alone misses
both. The bundled binary passed its checksum check and contains all 17 function names
looked up in the source. The startup condition checks 14 for non-null addresses.

The following names omit the common `duss_hal_` prefix and preserve the spelling
`aquire` used in the source. The last column lists exact names present in a
[0900 community string search](https://github.com/AndriiShramko/shramko-goggles-link/issues/7#issuecomment-7531728774).
A string match cannot prove a function is exported or that its arguments match.

| Library and role | Explicit startup checks | Names seen in that 0900 report |
|---|---|---|
| HAL initialization | `initialize`, `device_open`, `device_start` | `initialize` |
| HAL memory | `attach_ion_mem`, `mem_alloc`, `mem_map` | `attach_ion_mem` |
| HAL display | `attach_disp`, `display_open`, `display_aquire_plane`, `display_plane_blending_set`, `display_register_frame_cycle_callback`, `display_push_frame` | `attach_disp`, `display_open`, `display_aquire_plane`, `display_push_frame` |
| Video codec | `attach_vdec`, `vdec_decstrm` | Both |

The receiver also looks up `detach_ion_mem`, `detach_disp` and `detach_vdec` and passes
them to the hardware library. Its initial check omits those three. Their absence could
still affect later behavior. None of the 17 exact names appears in the 20 checked-in
N3 research JSON files. Those files contain selected observations, not full export lists.

Even a match on every name leaves the binary interface to check. For the
[default 1080p configuration](../orchestrator/n3_video0.py), `init_pipeline` assumes
80-byte decoder-open and 48-byte decoder-start structures, 456-byte stream descriptors
and 816-byte frame descriptors. It aligns each NV12 row to 2,048 bytes at this width.
Eight 1 MiB input buffers and eight 3,346,432-byte output buffers total about 33.5 MiB
before driver overhead. These are requirements calculated from the pinned source.
The [PC frame-reader test](README.md#test-the-bundled-receivers-frame-reader) replaces
the decoder and skips memory and display initialization.

## Evidence from the earlier N3 branches

The [import manifest](../docs/research/n3/IMPORT_MANIFEST.json) points to
[`explore-goggles-n3-video-port` at `28df4753`](https://github.com/Zethrus/shramko-goggles-link/tree/28df4753e1e0a771385e2c4a7077c837ecce08ed).
All 40 source hashes matched that revision. All 40 published hashes matched
`docs/n3-knowledge-pack` at `d4288911`, an ancestor of the Linux branch. The current
research folder retains 35 byte-identical copies. The remaining five include two
reports and three JSON indexes. Changes to the indexes since publication concern
download locations only. Comparing the original and current reports found no omitted
decoder or display results.

Across the 19 commits unique to the exploration branch, the 129 changed file versions
include the same two library references and no matching function inventories or DJI
library files. The extra Python tools concern device identification and networking.
The branch supplies provenance for the current evidence, not an independent video test.

## Next decision

The most useful additional material is a matched pair of firmware-specific library
inventories with exported symbols and version information for both DJI libraries.
Where available, matching interface definitions or a reproducible 0600 receiver build
would help verify the structure layouts. The goggles can stay off for this comparison.

| Work | Rough estimate for one developer | Starting assumption |
|---|---|---|
| Compare the two releases' exports and linked dependencies | Half a day to one day | Versioned library files or complete export and dependency lists are available. |
| Connect the existing Linux capture, temporary addressing, session and stop logic | 3–5 days | A supported receiver and session interface already work on the target firmware. |
| Verify playback and recovery on the N3 with Liftoff and Uncrashed | 2–4 days | A working integration and safe recovery procedure are available. |

These are planning estimates. The time to obtain or adapt a compatible 0600 receiver
is still unknown. A new decoder or display implementation would require a fresh estimate.
