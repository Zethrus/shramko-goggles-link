// SPDX-License-Identifier: AGPL-3.0-or-later
// PC models only. A duplicate after reuse is indistinguishable from a new pop.
static int complete_frame(rx_ctx_t *c, void *inst, int8_t plane, void *desc)
{
    if (inst != c->disp_inst || plane != c->plane) return 0;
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
