/*
 * dkb-ps5-recomp — Per-block write-watch bitmaps for 4 KiB logical / 16 KiB hardware pages.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Originally contributed by @ItxFilas (PR #25); hardened for PS5 write-watch & fault-handler safety.
 *
 * Inside each 2 MiB DkbPageBlock:
 *   - ww_armed[2]: 128 bits, 1 bit per 16 KiB hardware page (hp in 0..127)
 *   - ww_dirty[8]: 512 bits, 1 bit per 4 KiB logical subpage (sub in 0..511)
 */
#pragma once

#include <stdint.h>

#ifndef DKB_WW_ST_RW
#define DKB_WW_ST_RW 3u
#endif

static inline int dkb_ww_armed_get(const uint64_t armed[2], uint32_t hp) {
    return (int)((armed[hp >> 6] >> (hp & 63u)) & 1ULL);
}

static inline void dkb_ww_armed_set(uint64_t armed[2], uint32_t hp) {
    armed[hp >> 6] |= (1ULL << (hp & 63u));
}

static inline void dkb_ww_armed_clear(uint64_t armed[2], uint32_t hp) {
    armed[hp >> 6] &= ~(1ULL << (hp & 63u));
}

static inline int dkb_ww_dirty_get(const uint64_t dirty[8], uint32_t sub) {
    return (int)((dirty[sub >> 6] >> (sub & 63u)) & 1ULL);
}

static inline void dkb_ww_dirty_set(uint64_t dirty[8], uint32_t sub) {
    dirty[sub >> 6] |= (1ULL << (sub & 63u));
}

static inline void dkb_ww_dirty_clear(uint64_t dirty[8], uint32_t sub) {
    dirty[sub >> 6] &= ~(1ULL << (sub & 63u));
}

static inline uint32_t dkb_ww_dirty_4k_mask_for_16k(const uint64_t dirty[8], uint32_t hp) {
    return (uint32_t)((dirty[hp >> 4] >> ((hp & 15u) << 2)) & 0xFULL);
}

static inline int dkb_ww_16k_has_rw(const uint8_t state[512], uint32_t hp) {
    uint32_t base = hp << 2;
    for (uint32_t k = 0; k < 4u; ++k) {
        if (state[base + k] >= DKB_WW_ST_RW) {
            return 1;
        }
    }
    return 0;
}

static inline void dkb_ww_mark_16k_rw_dirty(uint64_t dirty[8], const uint8_t state[512], uint32_t hp) {
    uint32_t base = hp << 2;
    for (uint32_t k = 0; k < 4u; ++k) {
        uint32_t sub = base + k;
        if (state[sub] >= DKB_WW_ST_RW) {
            dkb_ww_dirty_set(dirty, sub);
        }
    }
}
