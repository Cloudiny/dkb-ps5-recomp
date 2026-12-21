/*
 * dkb-ps5-recomp — Single-word RW lock logic shared between PS5 (_umtx_op) and host futex tests.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Originally contributed by @ItxFilas (PR #25); hardened for PS5 startup lock-freeze safety.
 *
 * Includers must define before including this header:
 *   DKB_LK_WAIT(addr, val)    — block while *(addr) == (val)
 *   DKB_LK_WAKE(addr, count)  — wake up to (count) waiters (INT_MAX for all)
 *   DKB_LK_PAUSE()            — CPU spin-wait hint
 */
#pragma once

#include <limits.h>
#include <stdint.h>

typedef volatile uint32_t __attribute__((__may_alias__)) dkb_u32_v;

#define DKB_LK_W 0x80000000u
#define DKB_LK_S 0x40000000u
#define DKB_LK_R 0x3fffffffu
#define DKB_LK_SPINS 64

static inline void dkb_lk_sleep(dkb_u32_v *w, uint32_t seen) {
    if ((seen & DKB_LK_S) == 0u &&
        !__atomic_compare_exchange_n(w, &seen, seen | DKB_LK_S, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
        return;
    }
    DKB_LK_WAIT(w, seen | DKB_LK_S);
}

static inline int dkb_lk_trylock(dkb_u32_v *w) {
    uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
    while ((s & (DKB_LK_W | DKB_LK_R)) == 0u) {
        if (__atomic_compare_exchange_n(w, &s, s | DKB_LK_W, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
            return 1;
        }
    }
    return 0;
}

static inline void dkb_lk_lock(dkb_u32_v *w, int wake_one) {
    int slept = 0;
    for (int spin = 0;; ++spin) {
        uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
        if ((s & (DKB_LK_W | DKB_LK_R)) == 0u) {
            uint32_t next = s | DKB_LK_W | ((wake_one && slept) ? DKB_LK_S : 0u);
            if (__atomic_compare_exchange_n(w, &s, next, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
                return;
            }
            continue;
        }
        if (spin < DKB_LK_SPINS) {
            DKB_LK_PAUSE();
        } else {
            dkb_lk_sleep(w, s);
            slept = 1;
        }
    }
}

static inline void dkb_lk_unlock(dkb_u32_v *w, int wake_one) {
    if (wake_one) {
        uint32_t s = __atomic_fetch_and(w, ~(DKB_LK_W | DKB_LK_S), __ATOMIC_RELEASE);
        if ((s & DKB_LK_S) != 0u) {
            DKB_LK_WAKE(w, 1);
        }
        return;
    }
    uint32_t s = __atomic_fetch_and(w, ~DKB_LK_W, __ATOMIC_RELEASE);
    if ((s & DKB_LK_S) != 0u) {
        __atomic_fetch_and(w, ~DKB_LK_S, __ATOMIC_RELAXED);
        DKB_LK_WAKE(w, INT_MAX);
    }
}

static inline int dkb_lk_trylock_shared(dkb_u32_v *w) {
    uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
    while ((s & (DKB_LK_W | DKB_LK_S)) == 0u && (s & DKB_LK_R) < DKB_LK_R) {
        if (__atomic_compare_exchange_n(w, &s, s + 1u, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
            return 1;
        }
    }
    return 0;
}

static inline void dkb_lk_lock_shared(dkb_u32_v *w, int wake_one) {
    int slept = 0;
    for (int spin = 0;; ++spin) {
        uint32_t s = __atomic_load_n(w, __ATOMIC_RELAXED);
        int can_acq = (wake_one && slept) ? ((s & DKB_LK_W) == 0u) : ((s & (DKB_LK_W | DKB_LK_S)) == 0u);
        if (can_acq && (s & DKB_LK_R) < DKB_LK_R) {
            uint32_t next = (s + 1u) | ((wake_one && slept) ? DKB_LK_S : 0u);
            if (__atomic_compare_exchange_n(w, &s, next, 1, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
                return;
            }
            continue;
        }
        if (spin < DKB_LK_SPINS) {
            DKB_LK_PAUSE();
        } else {
            dkb_lk_sleep(w, s);
            slept = 1;
        }
    }
}

static inline void dkb_lk_unlock_shared(dkb_u32_v *w, int wake_one) {
    uint32_t s = __atomic_sub_fetch(w, 1u, __ATOMIC_RELEASE);
    if ((s & DKB_LK_R) == 0u && (s & DKB_LK_S) != 0u) {
        if (wake_one) {
            uint32_t cur = DKB_LK_S;
            if (__atomic_compare_exchange_n(w, &cur, 0u, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
                DKB_LK_WAKE(w, INT_MAX);
            }
        } else {
            __atomic_fetch_and(w, ~DKB_LK_S, __ATOMIC_RELAXED);
            DKB_LK_WAKE(w, INT_MAX);
        }
    }
}
