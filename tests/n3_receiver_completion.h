// SPDX-License-Identifier: AGPL-3.0-or-later
// PC models only. Keep each display address unique until the session is gone.
typedef struct { _Alignas(uint64_t) unsigned char bytes[FRM_DESC_SZ]; } display_desc_t;

static void *display_copy(rx_ctx_t *c, void *desc, display_desc_t *pool, size_t count)
{
    // The mock push runs under present_mtx. Bind the copy before exposing it to callbacks.
    void *copy = NULL;
    pthread_mutex_lock(&c->held_mtx);
    for (int i = 0; i < MAX_HELD_SLOTS; i++) {
        held_slot_t *slot = &c->held[i];
        if (!slot->in_use || slot->fb != desc) continue;
        if (slot->seq && slot->seq <= count) {
            copy = pool[slot->seq - 1].bytes;
            memcpy(copy, desc, FRM_DESC_SZ);
            slot->fb = copy;
        }
        break;
    }
    pthread_mutex_unlock(&c->held_mtx);
    return copy;
}

static int complete_frame(rx_ctx_t *c, void *inst, int8_t plane, void *desc, int require_copy)
{
    if (inst != c->disp_inst || plane != c->plane) return 0;
    // The pinned queue briefly exposes the decoder address before display_copy binds the slot.
    if (require_copy && find_frm_idx(c, desc) >= 0) return 0;
    int idx = -1;
    pthread_mutex_lock(&c->held_mtx);
    for (int i = 0; i < MAX_HELD_SLOTS; i++) {
        held_slot_t *slot = &c->held[i];
        if (!slot->in_use || slot->fb != desc) continue;
        idx = slot->frm_idx;
        slot->in_use = 0;
        break;
    }
    pthread_mutex_unlock(&c->held_mtx);
    if (idx < 0) return 0;

    __atomic_add_fetch(&c->st_popped, 1, __ATOMIC_RELAXED);
    enqueue_return(c, idx);
    // A pop can occur inside disp_push while the caller holds present_mtx.
    pthread_mutex_lock(&c->ret_mtx);
    c->drain_pending = 1;
    pthread_cond_signal(&c->ret_cv);
    pthread_mutex_unlock(&c->ret_mtx);
    return 1;
}
