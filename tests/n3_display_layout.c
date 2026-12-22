// SPDX-License-Identifier: AGPL-3.0-or-later
/* Compare the 0600 display headers with the request used by libduml_hal.so. */
#include <stddef.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <video/dji_display.h>
#include <linux/dma-buf.h>
#include <linux/sync_file.h>

_Static_assert(sizeof(struct dji_disp_parm) == 0x420, "HAL request size");
_Static_assert(DISP_VOP_PUSH_FRAME == 0xc4204462U, "push ioctl");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.user_ctx) == 0x90, "descriptor");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.ion_handle) == 0x98, "ION token");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.fd) == 0xa8, "frame fd");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer_iq.iq_update) == 0xb0, "IQ data");

#if !defined(DMA_BUF_IOCTL_SYNC) || !defined(SYNC_IOC_FILE_INFO) || !defined(SYNC_IOC_MERGE)
#error Missing expected 0600 DMA-BUF and sync-file interfaces
#endif
#if defined(DMA_BUF_IOCTL_EXPORT_SYNC_FILE) || defined(DMA_BUF_IOCTL_IMPORT_SYNC_FILE)
#error Recheck explicit fence support for these headers
#endif
