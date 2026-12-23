// SPDX-License-Identifier: AGPL-3.0-or-later
// Feed packed NV12 from FFmpeg. Only the PC model touches these buffers.
#include <assert.h>
#include <stdio.h>
#include "n3_omx_copy.h"

static uint8_t packed[NV12_WIDTH * NV12_ROWS], decoded[NV12_BYTES], display[NV12_BYTES + 1];

int main(void)
{
    memset(decoded, 0xa5, sizeof decoded);
    assert(!copy_nv12(NULL, NV12_BYTES, decoded, NV12_BYTES));
    assert(!copy_nv12(display, NV12_BYTES, NULL, NV12_BYTES));
    assert(!copy_nv12(display, NV12_BYTES, decoded, 0));
    assert(!copy_nv12(display, NV12_BYTES, decoded, NV12_BYTES - 1));
    assert(!copy_nv12(display, NV12_BYTES, decoded, NV12_BYTES + 1));
    assert(!copy_nv12(display, NV12_BYTES - 1, decoded, NV12_BYTES));
    assert(!copy_nv12(display, NV12_BYTES, display, NV12_BYTES));
    assert(!copy_nv12(display + 1, NV12_BYTES, display, NV12_BYTES));
    assert(!copy_nv12(display, NV12_BYTES, display + 1, NV12_BYTES));
    for (size_t i = 0; i < sizeof display; ++i) assert(display[i] == 0);

    unsigned count = 0;
    size_t n;
    while ((n = fread(packed, 1, sizeof packed, stdin))) {
        if (n != sizeof packed) return 2;
        for (int row = 0; row < NV12_ROWS; ++row)
            memcpy(decoded + row * NV12_STRIDE, packed + row * NV12_WIDTH, NV12_WIDTH);
        memset(display, 0x5a, sizeof display);
        assert(copy_nv12(display, NV12_BYTES, decoded, NV12_BYTES));
        memset(decoded, 0xa5, sizeof decoded);  // recycle the source before the simulated display read
        for (int row = 0; row < NV12_ROWS; ++row) {
            const uint8_t *line = display + row * NV12_STRIDE;
            assert(!memcmp(line, packed + row * NV12_WIDTH, NV12_WIDTH));
            for (int x = NV12_WIDTH; x < NV12_STRIDE; ++x)
                assert(line[x] == (row < NV12_Y_ROWS ? 0 : 128));
        }
        assert(display[NV12_BYTES] == 0x5a);
        ++count;
    }
    printf("%u\n", count);
    return ferror(stdin) || !count;
}
