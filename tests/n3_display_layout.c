// SPDX-License-Identifier: AGPL-3.0-or-later
/* Compare the 0600 display headers with the request used by libduml_hal.so. */
#include <stddef.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <video/dji_display.h>
#include <dji_lcdc_e3t.h>
#include <linux/dma-buf.h>
#include <linux/sync_file.h>
#define __user /* The archived DRM header still has kernel pointer annotations. */
#include <drm/dji_drm.h>
#undef __user

_Static_assert(DRM_IOCTL_MODE_PAGE_FLIP == 0xc01864b0U, "updater DRM flip");
_Static_assert(DRM_MODE_PAGE_FLIP_EVENT == 1 && DRM_EVENT_FLIP_COMPLETE == 2, "optional flip event");
_Static_assert(DRM_IOCTL_DRM_DJI_GET_VSYNC == 0xc0046443U, "output ID only");

/* E3T interrupt status bits describe events, not which submitted buffer has retired. */
_Static_assert(DJI_DISP_PLANE_VIDEO == 4 && DJI_DISP_PLANE_BLD_MAX == 8, "video plane");
_Static_assert(DJI_LCDC_IRQ_RD_DONE == LCDC_V4_INT_STATUS_ALL_READ_DONE, "aggregate read completion");
_Static_assert(DJI_LCDC_IRQ_RD_DONE == 0x4 && LCDC_V4_INT_STATUS_VIDEO_READ_DONE == 0x200, "distinct reads");
_Static_assert(DJI_LCDC_IRQ_VSYNC == 0x1 && DJI_LCDC_IRQ_CONFIG == 0x8 && DJI_LCDC_IRQ_WR_DONE == 0x400,
               "refresh, configuration and writeback");
_Static_assert(LCDC_V4_AXI_IDLE_READMASK == 1 && LCDC_V4_AXI_IDLE_WRITEMASK == 0 &&
               LCDC_V4_AXI_IDLE_VOLATILEMASK == 1, "one volatile controller idle bit");

/* The stock display tests control an output port separately from the three planes. */
_Static_assert(DJI_DISP_TYPE_DSI2DSI == 7 && DJI_DISP_PLANE_GRAPHIC0 == 5 && DJI_DISP_PLANE_GRAPHIC1 == 6,
               "0600 display test IDs");
_Static_assert(DISP_VOP_PORT_ENABLE == 0xc4204430U && DISP_VOP_PORT_DISABLE == 0xc4204431U, "port requests");
_Static_assert(offsetof(struct dji_disp_parm, port_id) == 0x10, "output selector");

_Static_assert(sizeof(struct dji_disp_parm) == 0x420, "HAL request size");
_Static_assert(DISP_CLOSE == 0xc4204401U, "device close ioctl");
_Static_assert(DISP_VOP_CLOSE == 0xc4204411U, "controller close ioctl");
_Static_assert(DISP_VOP_RELEASE_PLANE == 0xc4204461U, "plane release ioctl");
_Static_assert(DISP_VOP_PUSH_FRAME == 0xc4204462U, "push ioctl");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.user_ctx) == 0x90, "descriptor");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.ion_handle) == 0x98, "ION token");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer.fd) == 0xa8, "frame fd");
_Static_assert(offsetof(struct dji_disp_parm, frame_buffer_iq.iq_update) == 0xb0, "IQ data");

/* Output controls share request storage with the return list. Each has its own command. */
_Static_assert(DISP_VOP_SET_BKG == 0xc4204416U, "background");
_Static_assert(DISP_VOP_SET_OUTPUT_SRC == 0xc4204452U, "output source");
_Static_assert(DISP_VOP_SET_OUT_PATTERN == 0xc4204456U, "output pattern");
_Static_assert(DISP_VOP_SET_PLANE_SRC == 0xc4204464U, "plane source");
_Static_assert(DISP_VOP_SET_COLOR == 0xc4204471U, "OSD color");
_Static_assert(DISP_VOP_SET_FCOLOR == 0xc420447aU, "false color");
_Static_assert(DJI_DISP_PATTERN_FIX_COLOR == 2, "fixed RGB pattern");
_Static_assert(offsetof(struct dji_disp_parm, disp_pattern) == 0x18, "pattern enable");
_Static_assert(offsetof(struct dji_disp_parm, disp_pattern.color_b) == 0x28, "pattern blue");
_Static_assert(offsetof(struct dji_disp_parm, recycle_group) == 0x18, "return list");
_Static_assert(sizeof(struct dji_display_recycle_group) == 56 &&
               offsetof(struct dji_display_recycle_group, frame_info) == 8, "0600 return batch");

/* The drop-frame flag is part of the timecode supplied to SET_MD. */
_Static_assert(DISP_VOP_SET_MD == 0xc4204417U && DJI_DISP_TC_DROP_FRAME == 1, "timecode metadata");
_Static_assert(offsetof(struct dji_disp_parm, metadata.tc.tc_flags) == 0x2a &&
               offsetof(struct dji_disp_parm, metadata.tc.frames) == 0x2e, "timecode fields");
_Static_assert(DISP_VOP_SET_QSYNC == 0xc4204426U && sizeof(struct dji_display_qsync) == 8, "timing control");

#if !defined(DMA_BUF_IOCTL_SYNC) || !defined(SYNC_IOC_FILE_INFO) || !defined(SYNC_IOC_MERGE)
#error Missing expected 0600 DMA-BUF and sync-file interfaces
#endif
#if defined(DMA_BUF_IOCTL_EXPORT_SYNC_FILE) || defined(DMA_BUF_IOCTL_IMPORT_SYNC_FILE)
#error Recheck explicit fence support for these headers
#endif
