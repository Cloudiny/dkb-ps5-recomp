/*
 * dkb-ps5-recomp — PS5 memory arena query and floor check (Phase 0).
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"

#include <ps5platform/memory.h>

int dkb_mem_avail_floor_ok(const DkbPs5Arena *arena) {
    if (arena == NULL) {
        return 0;
    }
    const uint32_t floor_mb = (arena->floor_mb > 0u) ? arena->floor_mb : DKB_PS5_MEM_FLOOR_MB;
    const uint64_t floor_bytes = (uint64_t)floor_mb * 1024ULL * 1024ULL;
    return (arena->dmem_free_bytes >= floor_bytes) ? 1 : 0;
}

int dkb_mem_query_arena(DkbPs5Arena *out) {
    struct ps5_memory_stats stats = {0};

    if (out == NULL) {
        return 0;
    }

    *out = (DkbPs5Arena){0};
    out->floor_mb = DKB_PS5_MEM_FLOOR_MB;

    if (!ps5_memory_query(&stats)) {
        return 0;
    }

    out->dmem_total_bytes = stats.total_bytes;
    out->dmem_free_bytes = stats.free_bytes;
    out->dmem_largest_bytes = stats.largest_bytes;
    out->fmem_free_bytes = stats.flexible_bytes;
    out->free_ranges = (uint32_t)stats.free_ranges;
    out->floor_ok = dkb_mem_avail_floor_ok(out);
    return 1;
}
