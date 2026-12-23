// SPDX-License-Identifier: AGPL-3.0-or-later
// PC models only. Keep each display address unique until the session is gone.
enum frame_event { ORIGINAL_RETURN = 0, COPY_RETURN = 1, PUSH_OK = 2, READER_DONE = 4, PUSH_ERROR = 8,
                   RETAIN_ORIGINAL = 16 };
typedef struct {
    _Alignas(uint64_t) unsigned char bytes[FRM_DESC_SZ];
    unsigned pending;
} display_desc_t;

static void *display_copy(rx_ctx_t *c, void *desc, display_desc_t *pool, size_t count, int has_reader)
{
    // The mock push runs under present_mtx. Bind the copy before exposing it to callbacks.
    void *copy = NULL;
    pthread_mutex_lock(&c->held_mtx);
    for (int i = 0; i < MAX_HELD_SLOTS; i++) {
        held_slot_t *slot = &c->held[i];
        if (!slot->in_use || slot->fb != desc) continue;
        if (slot->seq && slot->seq <= count) {
            display_desc_t *entry = &pool[slot->seq - 1];
            entry->pending = PUSH_OK | COPY_RETURN | (has_reader ? READER_DONE : 0);
            copy = entry;
            memcpy(entry->bytes, desc, FRM_DESC_SZ);
            slot->fb = copy;
        }
        break;
    }
    pthread_mutex_unlock(&c->held_mtx);
    return copy;
}

// Count a display return once. The one-picture model never requeues its original to the decoder.
static int complete_frame(rx_ctx_t *c, void *inst, int8_t plane, void *desc, enum frame_event event)
{
    if (inst != c->disp_inst || plane != c->plane) return 0;
    // The pinned queue briefly exposes the decoder address before display_copy binds the slot.
    int original = event == ORIGINAL_RETURN || event == RETAIN_ORIGINAL;
    if (original != (find_frm_idx(c, desc) >= 0)) return 0;
    int idx = -1;
    pthread_mutex_lock(&c->held_mtx);
    for (int i = 0; i < MAX_HELD_SLOTS; i++) {
        held_slot_t *slot = &c->held[i];
        if (!slot->in_use || slot->fb != desc) continue;
        if (!original) {
            // Only a bound copy reaches here. Never inspect an unmatched callback address.
            display_desc_t *copy = slot->fb;
            if (event == PUSH_ERROR) {
                assert(copy->pending & PUSH_OK);
                if (copy->pending & READER_DONE) {
                    fprintf(stderr, "release unconfirmed: push failed during read\n");
                    _Exit(4);
                }
                // The pinned push error path owns the sole return, even after an inline pop.
                slot->in_use = 0;
                break;
            }
            copy->pending &= ~event;
            if (copy->pending) break;
        }
        idx = slot->frm_idx;
        slot->in_use = 0;
        break;
    }
    pthread_mutex_unlock(&c->held_mtx);
    if (idx < 0) return 0;

    __atomic_add_fetch(&c->st_popped, 1, __ATOMIC_RELAXED);
    if (event == RETAIN_ORIGINAL) return 1;
    enqueue_return(c, idx);
    // A pop can occur inside disp_push while the caller holds present_mtx.
    pthread_mutex_lock(&c->ret_mtx);
    c->drain_pending = 1;
    pthread_cond_signal(&c->ret_cv);
    pthread_mutex_unlock(&c->ret_mtx);
    return 1;
}
