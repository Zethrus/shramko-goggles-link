// SPDX-License-Identifier: AGPL-3.0-or-later
#include <assert.h>
#include "v0_link.h"

int main(void)
{
    const uint8_t p[] = {0, 0, 1, 0x41, 0x80};
    const uint8_t idr[] = {0, 0, 0, 1, 9, 0xf0, 0, 0, 1, 0x65, 0x80};
    const int delta = v0_au_kind(p, sizeof p);
    const int key = v0_au_kind(idr, sizeof idr);
    const uint64_t interval = 500000;
    v0_gate_t gate;
    v0_gate_reset(&gate, 0);
    assert(!v0_gate_admit(&gate, delta));
    assert(v0_gate_admit(&gate, key));
    assert(v0_gate_admit(&gate, delta));

    v0_gate_on_loss(&gate, V0_IDR_REASON_DROP, interval, interval);
    assert(!v0_gate_admit(&gate, delta));
    assert(v0_gate_want_request(&gate, interval, interval) == V0_IDR_REASON_DROP);
    assert(!v0_gate_want_request(&gate, interval + 1, interval));
    assert(v0_gate_admit(&gate, key));
    assert(v0_gate_admit(&gate, delta));
    v0_gate_on_decode_error(&gate);
    assert(v0_gate_want_request(&gate, 2 * interval, interval) == V0_IDR_REASON_DECODE_ERR);

    v0_gate_reset(&gate, 3 * interval);
    assert(!v0_gate_admit(&gate, delta));
    assert(v0_gate_admit(&gate, key));
    return 0;
}
