// SPDX-License-Identifier: AGPL-3.0-or-later
// Feed packed NV12 from FFmpeg. Only the PC model touches these buffers.
#include <assert.h>
#include <stdio.h>
#include "n3_omx_copy.h"

static uint8_t packed[NV12_WIDTH * NV12_ROWS], decoded[NV12_BYTES];

// The packed reference belongs to the test, never to the simulated renderer.
static struct slot {
    uint8_t expected[sizeof packed], pixels[NV12_BYTES + 1];
    int reading, awaiting_return;
} pool[3];

static void finish_read(struct slot *s)
{
    assert(s->reading);
    for (int row = 0; row < NV12_ROWS; ++row) {
        const uint8_t *line = s->pixels + row * NV12_STRIDE;
        assert(!memcmp(line, s->expected + row * NV12_WIDTH, NV12_WIDTH));
        for (int x = NV12_WIDTH; x < NV12_STRIDE; ++x)
            assert(line[x] == (row < NV12_Y_ROWS ? 0 : 128));
    }
    assert(s->pixels[NV12_BYTES] == 0x5a);
    s->reading = 0;
}

int main(int argc, char **argv)
{
    int hold_reader = argc == 2 && !strcmp(argv[1], "--hold-reader");
    int hold_return = argc == 2 && !strcmp(argv[1], "--hold-return");
    if (argc != 1 && !hold_reader && !hold_return) return 1;
    uint8_t *display = pool[0].pixels;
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
    for (size_t i = 0; i < sizeof pool[0].pixels; ++i) assert(display[i] == 0);

    unsigned count = 0;
    size_t n;
    while ((n = fread(packed, 1, sizeof packed, stdin))) {
        if (n != sizeof packed) return 2;
        // Keep the first picture until drain. Alternate the remaining two.
        struct slot *s = &pool[count ? 1 + (count - 1) % 2 : 0];
        if (s->reading || s->awaiting_return) {
            fprintf(stderr, "blocked before picture %u\n", count + 1);
            return 3;
        }
        memcpy(s->expected, packed, sizeof packed);
        for (int row = 0; row < NV12_ROWS; ++row)
            memcpy(decoded + row * NV12_STRIDE, packed + row * NV12_WIDTH, NV12_WIDTH);
        memset(s->pixels, 0x5a, sizeof s->pixels);
        assert(copy_nv12(s->pixels, NV12_BYTES, decoded, NV12_BYTES));
        s->reading = s->awaiting_return = 1;
        memset(decoded, 0xa5, sizeof decoded);  // recycle the source before the simulated display read
        if (count >= 2) {
            struct slot *prev = &pool[1 + count % 2];
            if (!hold_return) prev->awaiting_return = 0;
            if (!hold_reader) finish_read(prev);
        }
        ++count;
    }
    if (ferror(stdin) || !count) return 1;
    for (int i = 2; i >= 0; --i) {
        if (pool[i].reading && !hold_reader) finish_read(&pool[i]);
        if (!hold_return) pool[i].awaiting_return = 0;
        if (pool[i].reading || pool[i].awaiting_return) return 4;
    }
    printf("%u\n", count);
    return 0;
}
