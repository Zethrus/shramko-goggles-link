// SPDX-License-Identifier: AGPL-3.0-or-later
// PC model only. Callers own distinct, idle allocations with the reviewed plain NV12 layout.
#include <stdint.h>
#include <string.h>

enum { NV12_WIDTH = 1920, NV12_STRIDE = 2048, NV12_Y_ROWS = 1080, NV12_ROWS = 1620,
       NV12_BYTES = NV12_STRIDE * NV12_ROWS };

static int copy_nv12(uint8_t *display, size_t capacity, const uint8_t *decoded, size_t filled)
{
    if (!display || !decoded || capacity < NV12_BYTES || filled != NV12_BYTES) return 0;
    uintptr_t a = (uintptr_t)display, b = (uintptr_t)decoded;
    if ((a > b ? a - b : b - a) < NV12_BYTES) return 0;

    for (int row = 0; row < NV12_ROWS; ++row) {
        memcpy(display, decoded, NV12_WIDTH);
        // Never send stale decoder padding to the display allocation.
        memset(display + NV12_WIDTH, row < NV12_Y_ROWS ? 0 : 128, NV12_STRIDE - NV12_WIDTH);
        display += NV12_STRIDE;
        decoded += NV12_STRIDE;
    }
    return 1;
}
