// SPDX-License-Identifier: AGPL-3.0-or-later
// Single-threaded PC model. Keep the receiver's mailbox, held slots and return worker.
#define main n3_device_main
#include "n3_video0_rx.c"
#undef main
#include <assert.h>
#include "n3_receiver_completion.h"

enum { FRAMES = 8, ALL_FREE = (1 << FRAMES) - 1, LIMIT_TICKS = 5, SUBMISSIONS = 60 * 300 };
typedef struct {
    rx_ctx_t rx;
    uint32_t frames[FRAMES][FRM_DESC_SZ / sizeof(uint32_t)];
    display_desc_t *copies;
    unsigned free_mask;
    int now, deadline[FRAMES];
    enum { RUNNING, DRAINING, STOPPED, TIMED_OUT } state;
} display_t;

static int complete(void *inst, int8_t plane, void *desc, void *user)
{
    display_t *d = user;
    if (d && d->state != TIMED_OUT && d->state != STOPPED)
        complete_frame(&d->rx, inst, plane, desc, d->copies ? COPY_RETURN : ORIGINAL_RETURN);
    return 0;
}

static int submit(void *inst, int8_t plane, void *desc)
{
    display_t *d = inst;
    int i = find_frm_idx(&d->rx, desc);
    assert(i >= 0 && plane == 4 && d->state == RUNNING);
    if (d->copies) {
        // The pinned queue has published the decoder address but no copy is bound yet.
        int queued = d->rx.ret_count;
        complete(d, plane, desc, d);
        assert(d->rx.ret_count == queued);
        void *copy = display_copy(&d->rx, desc, d->copies, SUBMISSIONS, 0);
        if (!copy) return -1;
        assert(!complete_frame(&d->rx, inst, plane, copy, PUSH_OK));
    }
    d->deadline[i] = d->now + LIMIT_TICKS;
    return 0;
}

static int recycle(void *dev, void *req[2])
{
    display_t *d = dev;
    int i = find_frm_idx(&d->rx, req[0]);
    assert(i >= 0 && !req[1] && !(d->free_mask & (1u << i)));
    d->free_mask |= 1u << i;
    return 0;
}

static void start(display_t *d)
{
    rx_ctx_t *c = &d->rx;
    c->disp_inst = c->vdec = d;
    c->plane = 4;
    c->sym.disp_push = submit;
    c->sym.vdec_decstrm = recycle;
    c->max_queued = 3;
    c->nframes = FRAMES;
    pthread_mutex_init(&c->held_mtx, NULL);
    pthread_mutex_init(&c->present_mtx, NULL);
    pthread_mutex_init(&c->ret_mtx, NULL);
    pthread_cond_init(&c->ret_cv, NULL);
    v0_mbox_init(&c->mbox);
    d->free_mask = ALL_FREE;
    for (int i = 0; i < FRAMES; i++) {
        c->frm_desc[i] = d->frames[i];
        PUT_U32(d->frames[i], 0x50, 2048 * 1080);
        PUT_U32(d->frames[i], 0x6c, 2048 * 540);
    }
}

static int offer(display_t *d, int i)
{
    if (d->state != RUNNING || !(d->free_mask & (1u << i))) return 0;
    d->free_mask &= ~(1u << i);
    cb_frame_full(&d->rx, d->frames[i]);
    return 1;
}

static void service(display_t *d, int now, int stop)
{
    rx_ctx_t *c = &d->rx;
    assert(now >= d->now);
    d->now = now;
    if (stop && d->state == RUNNING) d->state = DRAINING;
    for (int i = 0; i < MAX_HELD_SLOTS; i++) {
        held_slot_t *slot = &c->held[i];
        if (slot->in_use && now >= d->deadline[slot->frm_idx]) d->state = TIMED_OUT;
    }
    // The parked frame never reached the display. Keep unconfirmed slots quarantined.
    if (d->state != RUNNING && v0_mbox_has(&c->mbox))
        enqueue_return(c, v0_mbox_take(&c->mbox));
    g_stop = 1; // Run the real worker synchronously until its queue is empty.
    return_worker(c);
    g_stop = 0;
    if (d->state == DRAINING && d->free_mask == ALL_FREE) d->state = STOPPED;
    assert(!c->st_reclaimed && !c->ret_count);
}

static void pop(display_t *d, int i)
{
    complete(d, 4, d->frames[i], d);
}

static int inline_or_reject(void *inst, int8_t plane, void *desc)
{
    display_t *d = inst;
    if (desc == d->frames[0]) return -1;
    submit(inst, plane, desc);
    return complete(inst, plane, desc, d);
}

static void check_inline(void)
{
    display_t d = {0};
    start(&d);
    d.rx.sym.disp_push = inline_or_reject;
    for (int tick = 1; tick <= MAX_HELD_SLOTS; tick++) {
        for (int i = 0; i < FRAMES; i++) assert(offer(&d, i));
        pop(&d, 0); // A rejected push already queued its own return.
        assert(!d.free_mask && d.rx.ret_count == FRAMES);
        service(&d, tick, tick == MAX_HELD_SLOTS);
        assert(d.free_mask == ALL_FREE);
    }
    assert(d.state == STOPPED && d.rx.st_errors == MAX_HELD_SLOTS);
    assert(d.rx.st_popped == (FRAMES - 1) * MAX_HELD_SLOTS);
}

static int guarded_push(void *inst, int8_t plane, void *desc)
{
    display_t *d = inst;
    rx_ctx_t *c = &d->rx;
    void *copy = display_copy(c, desc, d->copies, FRAMES, 1);
    assert(copy);
    // Exercise all orders of successful submission, callback and reader completion.
    static const enum frame_event orders[][3] = {
        {PUSH_OK, COPY_RETURN, READER_DONE}, {PUSH_OK, READER_DONE, COPY_RETURN},
        {COPY_RETURN, PUSH_OK, READER_DONE}, {COPY_RETURN, READER_DONE, PUSH_OK},
        {READER_DONE, PUSH_OK, COPY_RETURN}, {READER_DONE, COPY_RETURN, PUSH_OK},
        {COPY_RETURN, READER_DONE, PUSH_ERROR}, {READER_DONE, COPY_RETURN, PUSH_ERROR},
    };
    const enum frame_event *events = orders[find_frm_idx(c, desc)];
    for (int i = 0; i < 3; i++) {
        int queued = complete_frame(c, inst, plane, copy, events[i]);
        assert(queued == (i == 2 && events[i] != PUSH_ERROR));
        if (events[i] == COPY_RETURN) complete(inst, plane, copy, d);
    }
    complete(inst, plane, copy, d);
    return events[2] == PUSH_ERROR ? -1 : 0;
}

static void check_guarded_push(void)
{
    display_desc_t copies[FRAMES] = {0};
    display_t d = {.copies = copies};
    start(&d);
    d.rx.sym.disp_push = guarded_push;
    for (int i = 0; i < FRAMES; i++) {
        assert(offer(&d, i));
        assert(d.rx.ret_count == i + 1 && d.rx.ret_q[i] == i);
    }
    assert(d.rx.st_popped == 6 && d.rx.st_pushed == 6 && d.rx.st_errors == 2);
    service(&d, 1, 1);
    assert(d.state == STOPPED && d.free_mask == ALL_FREE);
}

static void check_reordering(void)
{
    display_t d = {0};
    start(&d);
    assert(offer(&d, 0) && offer(&d, 1));
    complete(NULL, 4, d.frames[0], &d);
    complete(&d, 3, d.frames[0], &d);
    pop(&d, 2);
    pop(&d, 1);
    pop(&d, 1);
    assert(d.rx.ret_count == 1 && d.rx.ret_q[0] == 1);
    service(&d, LIMIT_TICKS - 1, 0);
    assert(!offer(&d, 0) && offer(&d, 1));
    pop(&d, 0);
    service(&d, LIMIT_TICKS, 0);
    assert(offer(&d, 0) && !offer(&d, 1));
    service(&d, LIMIT_TICKS, 1);
    assert(d.state == DRAINING && !offer(&d, 2));
    pop(&d, 1);
    pop(&d, 0);
    service(&d, LIMIT_TICKS + 1, 0);
    assert(d.state == STOPPED && d.rx.st_popped == 4 && d.free_mask == ALL_FREE);
}

static void check_reused_address(int depth, int bundled)
{
    display_t control = {0};
    start(&control);
    control.rx.max_queued = depth;
    int (*callback)(void *, int8_t, void *, void *) = bundled ? on_disp_pop : complete;
    void *user = bundled ? (void *)&control.rx : (void *)&control;
    assert(offer(&control, 0));
    void *old = control.frames[0];
    callback(&control, 4, old, user);
    service(&control, 1, 0);
    assert(offer(&control, 0));
    callback(&control, 4, old, user);
    // A stale callback fools either handler. Never drain this premature return into a decoder.
    assert(control.rx.ret_count == 1 && control.rx.ret_q[control.rx.ret_head] == 0);
}

static void check_duplicate_after_reuse(int depth)
{
    check_reused_address(depth, 0);
    check_reused_address(depth, 1);
    display_t d = {0};
    start(&d);
    d.rx.max_queued = depth;
    d.copies = calloc(SUBMISSIONS, sizeof *d.copies);
    assert(d.copies);
    // A fixed mock allocation per slot gives old and new submissions the same address in a HAL log.
    uint64_t buffers[FRAMES] = {0};
    for (int i = 0; i < FRAMES; i++) {
        void *handle = &buffers[i];
        memcpy((uint8_t *)d.frames[i] + 0x20, &handle, sizeof handle);
    }
    for (int n = 0; n < SUBMISSIONS; n += depth) {
        for (int k = n; k < n + depth; k++) {
            int i = k % FRAMES;
            assert(offer(&d, i));
            assert(!memcmp(d.copies[k].bytes, d.frames[i], FRM_DESC_SZ));
            if (k >= FRAMES) {
                assert(!memcmp(d.copies[k].bytes, d.copies[k - FRAMES].bytes, FRM_DESC_SZ));
                complete(&d, 4, d.copies[k - FRAMES].bytes, &d);
                complete(&d, 4, d.copies[i].bytes, &d);
            }
            pop(&d, i); // Even the original decoder address cannot acknowledge the copy.
            assert(!d.rx.ret_count);
        }
        for (int k = n + depth - 1; k >= n; k--) {
            complete(&d, 4, d.copies[k].bytes, &d);
            assert(d.rx.ret_count == n + depth - k);
        }
        service(&d, n / depth + 1, 0);
        assert(d.free_mask == ALL_FREE);
    }
    // A full pool refuses a new push before it can reach the simulated display.
    assert(offer(&d, 0) && d.rx.st_errors == 1);
    assert(d.rx.st_pushed == SUBMISSIONS && d.rx.st_popped == SUBMISSIONS);
    service(&d, d.now, 1);
    assert(d.state == STOPPED && d.free_mask == ALL_FREE);
    free(d.copies);
}

static void check_replacement_required(int depth)
{
    // Hypothetical display: keep the current picture until a successor reaches the display.
    display_t d = {0};
    start(&d);
    d.rx.max_queued = depth;
    assert(offer(&d, 0));
    for (int i = 1; i <= LIMIT_TICKS; i++) {
        assert(offer(&d, i));
        if (d.rx.st_pushed > d.rx.st_popped + 1) pop(&d, i - 1);
        service(&d, i, 0);
    }
    if (depth == 1) {
        assert(d.state == TIMED_OUT && d.rx.st_pushed == 1 && !d.rx.st_popped);
        assert(d.rx.st_skipped == LIMIT_TICKS - 1 && d.free_mask == ALL_FREE - 1);
        assert(!v0_mbox_has(&d.rx.mbox));
    } else {
        assert(d.state == RUNNING && !d.rx.st_skipped && d.rx.st_popped == LIMIT_TICKS);
        service(&d, LIMIT_TICKS, 1);
        assert(d.state == DRAINING);
        pop(&d, LIMIT_TICKS);  // Simulate a separate final release at stop.
        service(&d, LIMIT_TICKS, 0);
        assert(d.state == STOPPED);
    }
}

static void check_return_lists(int depth)
{
    display_t d = {0};
    start(&d);
    d.rx.max_queued = depth;
    d.copies = calloc(SUBMISSIONS, sizeof *d.copies);
    assert(d.copies && offer(&d, 0));
    void *stale = d.copies[0].bytes;
    complete(&d, 4, stale, &d);
    service(&d, 0, 0);

    // Each callback can name any live descriptor or a stale copy of slot 0.
    rx_ctx_t fifo = {.nframes = FRAMES, .held_mtx = PTHREAD_MUTEX_INITIALIZER, .ret_mtx = PTHREAD_MUTEX_INITIALIZER,
                     .ret_cv = PTHREAD_COND_INITIALIZER};
    int lists = 0, missing = 0, inferred = 0;
    unsigned live = (1u << depth) - 1;
    for (int length = 0, variants = 1; length <= 6; length++, variants *= depth + 1) {
        for (int code = 0; code < variants; code++) {
            display_desc_t *current = &d.copies[d.rx.next_seq];
            for (int i = 0; i < depth; i++) assert(offer(&d, i));
            assert(!d.rx.st_errors && !memcmp(stale, current[0].bytes, FRM_DESC_SZ));
            // Give the bundled callback identical bindings. Never feed its inferred returns to a decoder.
            memcpy(fifo.held, d.rx.held, sizeof fifo.held);
            fifo.ret_count = fifo.ret_tail = 0;
            unsigned held = live;
            for (int n = 0, digits = code; n < length; n++, digits /= depth + 1) {
                int i = digits % (depth + 1);
                void *desc = i == depth ? stale : current[i].bytes;
                on_disp_pop(&d, 4, desc, &fifo);
                complete(&d, 4, desc, &d);
                if (i != depth) held &= ~(1u << i);
            }
            unsigned queued = 0;
            for (int i = 0; i < fifo.ret_count; i++) queued |= 1u << fifo.ret_q[i];
            assert((queued | held) == live);
            inferred += (queued & held) != 0;
            service(&d, ++lists, 0);
            assert(d.free_mask == (ALL_FREE & ~held));
            // No inferred drops. Only the omitted slots' own delayed returns may finish this round.
            missing += held != 0;
            for (int i = 0; i < depth; i++)
                if (held & (1u << i)) complete(&d, 4, current[i].bytes, &d);
            service(&d, lists, 0);
            assert(d.free_mask == ALL_FREE && d.rx.st_popped == d.rx.st_pushed);
        }
    }
    service(&d, lists, 1);
    assert(d.state == STOPPED);
    if (depth == 1) assert(lists == 127 && missing == 7 && !inferred && !fifo.st_reclaimed);
    else if (depth == 2) assert(lists == 1093 && missing == 247 && inferred == 120);
    else assert(lists == 5461 && missing == 2905 && inferred == 1932);
    free(d.copies);
}

static void check_exhaustion(void)
{
    display_t d = {0};
    start(&d);
    // Delay the worker with three held, four superseded and one parked.
    for (int i = 0; i < FRAMES; i++) assert(offer(&d, i));
    assert(!d.free_mask && d.rx.ret_count == 4 && d.rx.st_pushed == 3);
    for (int i = 0; i < FRAMES; i++) assert(!offer(&d, i));
    pop(&d, 7); // Parked, never submitted.
    pop(&d, 2);
    service(&d, 1, 0);
    const unsigned available = ALL_FREE & ~((1u << 7) | 3u); // Display holds 0, 1 and 7.
    assert(d.rx.st_pushed == 4 && d.free_mask == available);
    assert(offer(&d, 3));
    service(&d, 2, 1);
    assert(d.state == DRAINING && d.free_mask == available);
    pop(&d, 7);
    service(&d, LIMIT_TICKS, 0);
    assert(d.state == TIMED_OUT && d.free_mask == (ALL_FREE & ~3u) && d.rx.st_pushed == 4);
}

static void check_missing_and_restart(void)
{
    display_t old = {0}, fresh = {0};
    start(&old);
    PUT_U32(old.frames[0], 0xb4, 17);
    assert(offer(&old, 0));
    // Even a misrouted 0600 vsync snapshot with the same frame index cannot release slot 0.
    uint32_t snapshot[FRM_DESC_SZ / sizeof(uint32_t)] = {0};
    PUT_U32(snapshot, 0xb4, GET_U32(old.frames[0], 0xb4));
    // Exceed the legacy simulator script's 250-frame threshold using only the other slot.
    enum { RETURNS = 300 };
    for (int n = 1; n <= RETURNS; n++) {
        assert(offer(&old, 1));
        complete(&old, 4, snapshot, &old);
        complete(&old, 4, NULL, &old); // The peek failed.
        assert(!old.rx.ret_count && !offer(&old, 0));
        pop(&old, 1);
        service(&old, n * LIMIT_TICKS / RETURNS, 0);
    }
    assert(old.rx.st_popped == RETURNS && old.rx.st_pushed == RETURNS + 1);
    assert(old.state == TIMED_OUT && !offer(&old, 1) && old.free_mask == ALL_FREE - 1);
    start(&fresh);
    assert(offer(&fresh, 0));
    pop(&old, 0);
    complete(&fresh, 4, old.frames[0], &fresh);
    assert(!old.rx.ret_count && !fresh.rx.ret_count && !offer(&fresh, 0));
    pop(&fresh, 0);
    service(&fresh, 1, 1);
    assert(fresh.state == STOPPED && fresh.free_mask == ALL_FREE);
}

int main(void)
{
    check_inline();
    check_guarded_push();
    check_reordering();
    for (int depth = 1; depth <= 3; depth++) {
        check_duplicate_after_reuse(depth);
        check_return_lists(depth);
        check_replacement_required(depth);
    }
    check_exhaustion();
    check_missing_and_restart();
    return 0;
}
