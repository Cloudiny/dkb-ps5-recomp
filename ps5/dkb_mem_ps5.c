/*
 * dkb-ps5-recomp — PS5 virtual memory, DMEM backing, and memory telemetry layer.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"

#include <ps5platform/heap.h>
#include <ps5platform/kernel.h>
#include <ps5platform/klog.h>
#include <ps5platform/memory.h>

#include <stddef.h>
#include <stdint.h>
#include <string.h>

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

int dkb_mem_query_heap(DkbPs5HeapInfo *out) {
    struct ps5_heap_stats hs;

    if (out == NULL) {
        return 0;
    }

    memset(&hs, 0, sizeof(hs));
    ps5_heap_stats(&hs);
    out->mapped_bytes = (uint64_t)hs.mapped_bytes;
    out->peak_bytes = (uint64_t)hs.peak_bytes;
    out->in_use_bytes = (uint64_t)hs.in_use_bytes;
    out->libc_fallbacks = (uint64_t)hs.libc_fallbacks;
    out->arenas = (uint32_t)hs.arenas;
    out->segments = (uint32_t)hs.segments;
    return 1;
}

#if __has_include("platform/platform.h")

#include "platform/platform.h"
#include "dkb_mem_ww_ps5.h"

#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <ps5platform/context.h>
#include <ps5platform/libc.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <ucontext.h>
#include <unistd.h>

/* ---- Sparse 2-level page-state table covering [0, 2^39) without a 128 MiB flat array ----
 *
 * Address decomposition below DKB_PS5_GUEST_VA_LIMIT (512 GiB = 2^39):
 *   bits [38:30] -> L1 index (512 entries, 1 GiB each; 4 KiB static table)
 *   bits [29:21] -> L2 index (512 entries per L1, 2 MiB block each; allocated on demand)
 *   bits [20:12] -> subpage index inside 2 MiB block (512 x 4 KiB logical pages)
 *   bits [20:16] -> direct memory unit index inside 2 MiB block (32 x 64 KiB physical units)
 */

#define DKB_PG_4K 0x1000ULL
#define DKB_PG_16K ((uint64_t)DKB_PS5_PAGE_SIZE)
#define DKB_UNIT_64K ((uint64_t)DKB_PS5_DIRECT_UNIT)
#define DKB_BLOCK_2M (2ULL << 20)
#define DKB_L1_SLOTS 512u
#define DKB_L2_SLOTS 512u
#define DKB_SUBPAGES_PER_BLOCK 512u
#define DKB_UNITS_PER_BLOCK 32u

#define DKB_ST_RESERVED 0u
#define DKB_ST_NONE 1u
#define DKB_ST_READ 2u
#define DKB_ST_RW 3u

#define DKB_HW_PROT_GPU (PS5_KERNEL_PROT_GPU_READ | PS5_KERNEL_PROT_GPU_WRITE)
#define DKB_HW_PROT_RW (PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE | DKB_HW_PROT_GPU)
#define DKB_HW_PROT_RO (PS5_KERNEL_PROT_CPU_READ | DKB_HW_PROT_GPU)

typedef struct DkbPageBlock {
    uint8_t state[DKB_SUBPAGES_PER_BLOCK];
    int64_t dmem_off[DKB_UNITS_PER_BLOCK];
    uint64_t ww_armed[2];
    uint64_t ww_dirty[8];
} DkbPageBlock;

typedef struct DkbL2Table {
    DkbPageBlock *blocks[DKB_L2_SLOTS];
} DkbL2Table;

typedef struct DkbReservedRange {
    uint64_t base;
    uint64_t size;
    int watch;
} DkbReservedRange;

#define DKB_MAX_RANGES 128

static DkbL2Table *g_pt_l1[DKB_L1_SLOTS];
static DkbReservedRange g_ranges[DKB_MAX_RANGES];
static volatile int g_range_count = 0;
static pthread_mutex_t g_vm_mu = PTHREAD_MUTEX_INITIALIZER;
static volatile uint32_t g_vm_owner_tid = 0u;
static volatile int g_demand_commit = 1;

static inline void vm_lock(void) {
    pthread_mutex_lock(&g_vm_mu);
    __atomic_store_n(&g_vm_owner_tid, plat_thread_id(), __ATOMIC_RELEASE);
}

static inline void vm_unlock(void) {
    __atomic_store_n(&g_vm_owner_tid, 0u, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&g_vm_mu);
}

static int (*volatile g_fault_hook)(uint64_t addr) = NULL;
static void (*volatile g_crash_hook)(const PlatCrash *c) = NULL;
static volatile int g_sig_installed = 0;
static volatile int g_write_watch = -1;
static volatile uint64_t g_ww_faults = 0ULL;
static volatile uint32_t g_commit_batch_kib = 64u;
static volatile uint64_t g_dc_faults = 0ULL;
static volatile uint64_t g_dc_fault_ns = 0ULL;

extern const char *cfg_get(const char *name) __attribute__((weak));

static int ww_strieq(const char *a, const char *b) {
    while (*a && *b) {
        unsigned char ca = (unsigned char)*a++;
        unsigned char cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca + ('a' - 'A'));
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb + ('a' - 'A'));
        if (ca != cb) return 0;
    }
    return (*a == '\0' && *b == '\0') ? 1 : 0;
}

static int ww_parse_bool(const char *v) {
    if (!v || !*v) {
        return 0;
    }
    return (strcmp(v, "1") == 0 || ww_strieq(v, "true") ||
            ww_strieq(v, "yes") || ww_strieq(v, "on")) ? 1 : 0;
}

/* DKB_PS5_COMMIT_BATCH_KIB allows 64 (default) / 256 / 1024 / 2048; anything else parses as 64. */
static uint32_t parse_commit_batch_kib(const char *v) {
    if (!v || !*v) {
        return 64u;
    }
    unsigned long kb = strtoul(v, NULL, 10);
    if (kb == 256ul || kb == 1024ul || kb == 2048ul) {
        return (uint32_t)kb;
    }
    return 64u;
}

/* DKB_PS5_WRITE_WATCH (ini key ps5_write_watch / env, default 0 off): 16 KiB hardware-page
 * write tracking over the watched reservations (dkb_mem_ww_ps5.h bitmaps). Off, every
 * plat_mem_written answers UINT64_MAX and the Vulkan backend falls back to untracked hashing.
 * DKB_PS5_COMMIT_BATCH_KIB (ini key ps5_commit_batch_kib / env): demand-commit batching,
 * one of 64 (default) / 256 / 1024 / 2048 KiB per fault; other values fall back to 64. */
void dkb_ps5_write_watch_configure(void) {
    const char *v = (cfg_get != NULL) ? cfg_get("DKB_PS5_WRITE_WATCH") : NULL;
    if (v == NULL || *v == '\0') {
        v = getenv("DKB_PS5_WRITE_WATCH");
    }
    int enable = ww_parse_bool(v);
    __atomic_store_n(&g_write_watch, enable, __ATOMIC_RELEASE);
    if (enable) {
        dkb_ps5_klog("[dkb-ps5] write_watch=1\n");
    }

    const char *bv = (cfg_get != NULL) ? cfg_get("DKB_PS5_COMMIT_BATCH_KIB") : NULL;
    if (bv == NULL || *bv == '\0') {
        bv = getenv("DKB_PS5_COMMIT_BATCH_KIB");
    }
    uint32_t kb = parse_commit_batch_kib(bv);
    __atomic_store_n(&g_commit_batch_kib, kb, __ATOMIC_RELEASE);
    if (kb > 64u) {
        char msg[96];
        snprintf(msg, sizeof(msg), "[dkb-ps5] commit_batch_kib=%u\n", kb);
        dkb_ps5_klog(msg);
    }
}

static inline int ww_is_enabled(void) {
    int v = __atomic_load_n(&g_write_watch, __ATOMIC_ACQUIRE);
    if (v < 0) {
        dkb_ps5_write_watch_configure();
        v = __atomic_load_n(&g_write_watch, __ATOMIC_ACQUIRE);
    }
    return v > 0;
}

int dkb_ps5_write_watch_enabled(void) {
    return ww_is_enabled();
}

uint64_t dkb_ps5_ww_fault_count(void) {
    return __atomic_load_n(&g_ww_faults, __ATOMIC_RELAXED);
}

/* Demand-commit fault telemetry for the watchdog (faults= / fault_us=): number of backing
 * faults and total time spent backing them, accumulated in the SIGSEGV handler. */
void dkb_ps5_mem_fault_stats(uint64_t *faults, uint64_t *fault_us) {
    if (faults != NULL) {
        *faults = __atomic_load_n(&g_dc_faults, __ATOMIC_RELAXED);
    }
    if (fault_us != NULL) {
        *fault_us = __atomic_load_n(&g_dc_fault_ns, __ATOMIC_RELAXED) / 1000ULL;
    }
}

void dkb_ps5_set_demand_commit(int enabled) {
    __atomic_store_n(&g_demand_commit, enabled ? 1 : 0, __ATOMIC_RELEASE);
}

int dkb_ps5_get_demand_commit(void) {
    return __atomic_load_n(&g_demand_commit, __ATOMIC_ACQUIRE);
}

static inline uint64_t align_down_u64(uint64_t v, uint64_t a) {
    return v & ~(a - 1ULL);
}

static inline uint64_t align_up_u64(uint64_t v, uint64_t a) {
    return (v + a - 1ULL) & ~(a - 1ULL);
}

static int64_t dmem_pool_limit(void) {
    static int64_t cached = 0;
    int64_t v = __atomic_load_n(&cached, __ATOMIC_RELAXED);
    if (v <= 0) {
        v = sceKernelGetDirectMemorySize();
        if (v > 0) {
            __atomic_store_n(&cached, v, __ATOMIC_RELAXED);
        }
    }
    return v;
}

static DkbReservedRange *find_range_locked(uint64_t addr) {
    int n = __atomic_load_n(&g_range_count, __ATOMIC_ACQUIRE);
    for (int i = 0; i < n; ++i) {
        if (addr >= g_ranges[i].base && addr < g_ranges[i].base + g_ranges[i].size) {
            return &g_ranges[i];
        }
    }
    return NULL;
}

static int range_overlaps_locked(uint64_t base, uint64_t size) {
    uint64_t end = base + size;
    int n = __atomic_load_n(&g_range_count, __ATOMIC_ACQUIRE);
    for (int i = 0; i < n; ++i) {
        uint64_t r0 = g_ranges[i].base;
        uint64_t r1 = r0 + g_ranges[i].size;
        if (base < r1 && end > r0) {
            return 1;
        }
    }
    return 0;
}

static DkbPageBlock *pt_get_block_locked(uint64_t addr, int create) {
    if (addr >= DKB_PS5_GUEST_VA_LIMIT) {
        return NULL;
    }
    uint32_t l1 = (uint32_t)((addr >> 30) & (DKB_L1_SLOTS - 1u));
    uint32_t l2 = (uint32_t)((addr >> 21) & (DKB_L2_SLOTS - 1u));
    DkbL2Table *t2 = g_pt_l1[l1];
    if (!t2) {
        if (!create) {
            return NULL;
        }
        t2 = (DkbL2Table *)calloc(1, sizeof(*t2));
        if (!t2) {
            return NULL;
        }
        g_pt_l1[l1] = t2;
    }
    DkbPageBlock *blk = t2->blocks[l2];
    if (!blk && create) {
        blk = (DkbPageBlock *)calloc(1, sizeof(*blk));
        if (!blk) {
            return NULL;
        }
        for (uint32_t u = 0; u < DKB_UNITS_PER_BLOCK; ++u) {
            blk->dmem_off[u] = -1;
        }
        t2->blocks[l2] = blk;
    }
    return blk;
}

static int hw_prot_for_16k_locked(const DkbPageBlock *blk, uint32_t hp_in_block) {
    uint32_t base_sub = hp_in_block << 2;
    uint8_t mx = DKB_ST_RESERVED;
    for (uint32_t k = 0; k < 4u; ++k) {
        uint8_t s = blk->state[base_sub + k];
        if (s > mx) {
            mx = s;
        }
    }
    if (mx >= DKB_ST_RW) {
        /* A 16 KiB page the write watch armed stays read-only in later syncs, so syncing an
         * adjoining page does not undo the arming; the write fault handler disarms it. */
        return dkb_ww_armed_get(blk->ww_armed, hp_in_block) ? DKB_HW_PROT_RO : DKB_HW_PROT_RW;
    }
    if (mx == DKB_ST_READ) {
        return DKB_HW_PROT_RO;
    }
    return 0;
}

static void sync_hw_prot_locked(uint64_t lo, uint64_t hi) {
    uint64_t cur = align_down_u64(lo, DKB_PG_16K);
    uint64_t end = align_up_u64(hi, DKB_PG_16K);
    while (cur < end) {
        DkbPageBlock *blk = pt_get_block_locked(cur, 0);
        uint32_t unit_idx = (uint32_t)((cur >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
        if (!blk || blk->dmem_off[unit_idx] < 0) {
            cur = align_down_u64(cur, DKB_UNIT_64K) + DKB_UNIT_64K;
            continue;
        }
        uint32_t hp = (uint32_t)((cur >> 14) & 127u);
        int prot = hw_prot_for_16k_locked(blk, hp);
        uint64_t run_end = cur + DKB_PG_16K;
        while (run_end < end) {
            DkbPageBlock *nblk = pt_get_block_locked(run_end, 0);
            uint32_t nunit = (uint32_t)((run_end >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
            if (!nblk || nblk->dmem_off[nunit] < 0) {
                break;
            }
            uint32_t nhp = (uint32_t)((run_end >> 14) & 127u);
            if (hw_prot_for_16k_locked(nblk, nhp) != prot) {
                break;
            }
            run_end += DKB_PG_16K;
        }
        (void)sceKernelMprotect((void *)(uintptr_t)cur, (size_t)(run_end - cur), prot);
        cur = run_end;
    }
}

/* Clears the write-watch arming of every 16 KiB hardware page overlapping [p_lo, p_hi) and makes
 * them read-write again, in coalesced sceKernelMprotect runs. mark_dirty: the caller (prewrite,
 * dkb_ps5_mem_back_range require_rw) is about to have the host or the kernel write the range
 * without a fault, so the 4 KiB subpages that are still RW get their dirty bits set first; a
 * disarmed page's RW subpages are always marked dirty (unarmed pages are tracked by their bits). */
static void ww_disarm_range_locked(uint64_t p_lo, uint64_t p_hi, int mark_dirty) {
    if (p_lo >= p_hi) {
        return;
    }
    uint64_t hp_lo = align_down_u64(p_lo, DKB_PG_16K);
    uint64_t hp_hi = align_up_u64(p_hi, DKB_PG_16K);
    uint64_t run_lo = 0;
    uint64_t run_hi = 0;

    for (uint64_t hp_addr = hp_lo; hp_addr < hp_hi; hp_addr += DKB_PG_16K) {
        DkbPageBlock *blk = pt_get_block_locked(hp_addr, 0);
        if (!blk) {
            continue;
        }
        uint32_t hp = (uint32_t)((hp_addr >> 14) & 127u);
        if (mark_dirty) {
            uint64_t s0 = (hp_addr > p_lo) ? hp_addr : p_lo;
            uint64_t s1 = (hp_addr + DKB_PG_16K < p_hi) ? (hp_addr + DKB_PG_16K) : p_hi;
            for (uint64_t sp = s0; sp < s1; sp += DKB_PG_4K) {
                uint32_t sub = (uint32_t)((sp >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
                if (blk->state[sub] == DKB_ST_RW) {
                    dkb_ww_dirty_set(blk->ww_dirty, sub);
                }
            }
        }
        if (dkb_ww_armed_get(blk->ww_armed, hp)) {
            dkb_ww_armed_clear(blk->ww_armed, hp);
            dkb_ww_mark_16k_rw_dirty(blk->ww_dirty, blk->state, hp);
            uint32_t unit_idx = (uint32_t)((hp_addr >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
            if (blk->dmem_off[unit_idx] >= 0) {
                if (run_hi == hp_addr) {
                    run_hi = hp_addr + DKB_PG_16K;
                } else {
                    if (run_lo < run_hi) {
                        (void)sceKernelMprotect((void *)(uintptr_t)run_lo, (size_t)(run_hi - run_lo), DKB_HW_PROT_RW);
                    }
                    run_lo = hp_addr;
                    run_hi = hp_addr + DKB_PG_16K;
                }
            }
        }
    }
    if (run_lo < run_hi) {
        (void)sceKernelMprotect((void *)(uintptr_t)run_lo, (size_t)(run_hi - run_lo), DKB_HW_PROT_RW);
    }
}

static int ensure_unit_backed_locked(uint64_t unit_addr, DkbPageBlock *blk) {
    uint32_t unit_idx = (uint32_t)((unit_addr >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
    if (blk->dmem_off[unit_idx] >= 0) {
        return 1;
    }
    int64_t limit = dmem_pool_limit();
    if (limit <= 0) {
        return 0;
    }
    int64_t phys = 0;
    int32_t rc = sceKernelAllocateDirectMemory(
        0, limit, (size_t)DKB_UNIT_64K, (size_t)DKB_UNIT_64K,
        PS5_KERNEL_DIRECT_TYPE_CPU, &phys
    );
    if (rc != 0) {
        return 0;
    }
    /* Zero physical DMEM via a private temporary mapping BEFORE publishing at the
     * shared guest VA `unit_addr`. Mapping RW at `unit_addr` before memset(0) lets
     * concurrent guest threads observe unzeroed DMEM or have their live writes wiped. */
    void *tmp = NULL;
    rc = sceKernelMapDirectMemory(
        &tmp, (size_t)DKB_UNIT_64K,
        PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE,
        0, phys, (size_t)DKB_UNIT_64K
    );
    if (rc != 0 || tmp == NULL) {
        (void)sceKernelReleaseDirectMemory(phys, (size_t)DKB_UNIT_64K);
        return 0;
    }
    memset(tmp, 0, (size_t)DKB_UNIT_64K);
    (void)sceKernelMunmap(tmp, (size_t)DKB_UNIT_64K);

    /* Compute uniform 16 KiB protection for this 64 KiB unit; if mixed, map PROT_NONE
     * and let sync_hw_prot_locked() apply exact per-16 KiB protections. */
    uint32_t hp0 = unit_idx << 2;
    int prot0 = hw_prot_for_16k_locked(blk, hp0);
    int uniform = 1;
    for (uint32_t k = 1u; k < 4u; ++k) {
        if (hw_prot_for_16k_locked(blk, hp0 + k) != prot0) {
            uniform = 0;
            break;
        }
    }
    int map_prot = uniform ? prot0 : 0;

    void *va = (void *)(uintptr_t)unit_addr;
    rc = sceKernelMapDirectMemory(
        &va, (size_t)DKB_UNIT_64K, map_prot, PS5_KERNEL_MAP_FIXED,
        phys, (size_t)DKB_UNIT_64K
    );
    if (rc != 0 || (uint64_t)(uintptr_t)va != unit_addr) {
        (void)sceKernelReleaseDirectMemory(phys, (size_t)DKB_UNIT_64K);
        return 0;
    }
    blk->dmem_off[unit_idx] = phys;
    if (!uniform) {
        sync_hw_prot_locked(unit_addr, unit_addr + DKB_UNIT_64K);
    }
    return 1;
}

/* Demand-commit batching (DKB_PS5_COMMIT_BATCH_KIB, 64/256/1024/2048): when every 4 KiB state
 * entry of the enclosing batch region is identical (RW or READ), none of its 64 KiB units is
 * backed, and none of its 16 KiB pages is write-watch armed, allocate and map the whole batch
 * in one sceKernelAllocateDirectMemory/sceKernelMapDirectMemory pair and fill dmem_off[u] for
 * each unit — one kernel round trip per batch instead of per unit. Mixed state, an armed page,
 * a batch straddling the reservation or the 2 MiB block, or a 64 KiB knob falls back to the
 * single-unit path; the uniform state makes one protection for the whole mapping enough. */
static int ensure_batch_backed_locked(uint64_t fault_addr, const DkbReservedRange *r, DkbPageBlock *blk, uint8_t st) {
    uint64_t u_addr = align_down_u64(fault_addr, DKB_UNIT_64K);
    uint32_t batch_kib = __atomic_load_n(&g_commit_batch_kib, __ATOMIC_RELAXED);
    if (batch_kib <= 64u || (st != DKB_ST_RW && st != DKB_ST_READ) || r == NULL) {
        return ensure_unit_backed_locked(u_addr, blk);
    }

    uint64_t batch_bytes = (uint64_t)batch_kib << 10;
    uint32_t batch_units = batch_kib / 64u;
    uint64_t b_lo = align_down_u64(fault_addr, batch_bytes);
    if (b_lo < r->base || b_lo + batch_bytes > r->base + r->size) {
        return ensure_unit_backed_locked(u_addr, blk);
    }

    uint32_t u0 = (uint32_t)((b_lo >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
    if (u0 + batch_units > DKB_UNITS_PER_BLOCK) {
        return ensure_unit_backed_locked(u_addr, blk);
    }
    for (uint32_t i = 0; i < batch_units; ++i) {
        if (blk->dmem_off[u0 + i] >= 0) {
            return ensure_unit_backed_locked(u_addr, blk);
        }
    }
    uint32_t hp0 = u0 << 2;
    uint32_t batch_hps = batch_units << 2;
    for (uint32_t k = 0; k < batch_hps; ++k) {
        if (dkb_ww_armed_get(blk->ww_armed, hp0 + k)) {
            return ensure_unit_backed_locked(u_addr, blk);
        }
    }
    uint32_t sub0 = u0 << 4;
    uint32_t batch_subs = batch_units << 4;
    for (uint32_t k = 0; k < batch_subs; ++k) {
        if (blk->state[sub0 + k] != st) {
            return ensure_unit_backed_locked(u_addr, blk);
        }
    }

    int64_t limit = dmem_pool_limit();
    if (limit <= 0) {
        return ensure_unit_backed_locked(u_addr, blk);
    }
    int64_t phys = 0;
    int32_t rc = sceKernelAllocateDirectMemory(
        0, limit, (size_t)batch_bytes, (size_t)DKB_UNIT_64K,
        PS5_KERNEL_DIRECT_TYPE_CPU, &phys
    );
    if (rc != 0) {
        return ensure_unit_backed_locked(u_addr, blk);
    }

    /* Zero the batch through a private temporary mapping BEFORE publishing it at the guest VA,
     * exactly like the single-unit path: mapping RW at b_lo first would let concurrent guest
     * threads observe unzeroed DMEM or have their live writes wiped. */
    void *tmp = NULL;
    rc = sceKernelMapDirectMemory(
        &tmp, (size_t)batch_bytes,
        PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE,
        0, phys, (size_t)DKB_UNIT_64K
    );
    if (rc != 0 || tmp == NULL) {
        (void)sceKernelReleaseDirectMemory(phys, (size_t)batch_bytes);
        return ensure_unit_backed_locked(u_addr, blk);
    }
    memset(tmp, 0, (size_t)batch_bytes);
    (void)sceKernelMunmap(tmp, (size_t)batch_bytes);

    int map_prot = (st == DKB_ST_RW) ? DKB_HW_PROT_RW : DKB_HW_PROT_RO;
    void *va = (void *)(uintptr_t)b_lo;
    rc = sceKernelMapDirectMemory(
        &va, (size_t)batch_bytes, map_prot, PS5_KERNEL_MAP_FIXED,
        phys, (size_t)DKB_UNIT_64K
    );
    if (rc != 0 || (uint64_t)(uintptr_t)va != b_lo) {
        (void)sceKernelReleaseDirectMemory(phys, (size_t)batch_bytes);
        return ensure_unit_backed_locked(u_addr, blk);
    }
    for (uint32_t i = 0; i < batch_units; ++i) {
        blk->dmem_off[u0 + i] = phys + (int64_t)((uint64_t)i * DKB_UNIT_64K);
    }
    return 1;
}

static int commit_range_locked(uint64_t addr, uint64_t n, int eager_back) {
    if (n == 0) {
        return 1;
    }
    if (addr + n < addr || addr + n > DKB_PS5_GUEST_VA_LIMIT) {
        return 0;
    }
    DkbReservedRange *r = find_range_locked(addr);
    if (!r || addr + n > r->base + r->size) {
        return 0;
    }

    uint64_t p_lo = align_down_u64(addr, DKB_PG_4K);
    uint64_t p_hi = align_up_u64(addr + n, DKB_PG_4K);

    uint64_t u_cur = align_down_u64(p_lo, DKB_UNIT_64K);
    uint64_t u_end = align_up_u64(p_hi, DKB_UNIT_64K);
    if (eager_back) {
        for (uint64_t u = u_cur; u < u_end; u += DKB_UNIT_64K) {
            DkbPageBlock *blk = pt_get_block_locked(u, 1);
            if (!blk || !ensure_unit_backed_locked(u, blk)) {
                return 0;
            }
        }
    }

    for (uint64_t p = p_lo; p < p_hi; p += DKB_PG_4K) {
        DkbPageBlock *blk = pt_get_block_locked(p, 1);
        if (!blk) {
            return 0;
        }
        uint32_t sub = (uint32_t)((p >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
        blk->state[sub] = DKB_ST_RW;
        dkb_ww_dirty_set(blk->ww_dirty, sub);
    }
    /* A committed page is reported as written once (the caller commits to write it), then armed;
     * the arming of a 16 KiB page shared with still-reserved subpages is dropped. */
    ww_disarm_range_locked(p_lo, p_hi, 0);

    sync_hw_prot_locked(u_cur, u_end);
    return 1;
}

int dkb_ps5_mem_back_range(uint64_t addr, uint64_t n, int require_rw) {
    if (n == 0 || addr >= DKB_PS5_GUEST_VA_LIMIT) {
        return 1;
    }
    if (addr + n < addr) {
        return 0;
    }
    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r) {
        vm_unlock();
        return 1;
    }
    uint64_t lim = addr + n;
    if (lim > r->base + r->size) {
        vm_unlock();
        return 0;
    }

    uint64_t p_lo = align_down_u64(addr, DKB_PG_4K);
    uint64_t p_hi = align_up_u64(lim, DKB_PG_4K);
    for (uint64_t p = p_lo; p < p_hi; p += DKB_PG_4K) {
        DkbPageBlock *blk = pt_get_block_locked(p, 0);
        uint8_t st = blk ? blk->state[(p >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u)] : DKB_ST_RESERVED;
        if (require_rw ? (st != DKB_ST_RW) : (st < DKB_ST_READ)) {
            vm_unlock();
            return 0;
        }
    }

    uint64_t u_lo = align_down_u64(p_lo, DKB_UNIT_64K);
    uint64_t u_hi = align_up_u64(p_hi, DKB_UNIT_64K);
    /* No trailing whole-range protection re-sync: ensure_unit_backed_locked maps each unit with
     * its exact uniform protection (and syncs internally when mixed), so a re-sync here only
     * repeated the same sceKernelMprotect round trips. */
    for (uint64_t u = u_lo; u < u_hi; u += DKB_UNIT_64K) {
        DkbPageBlock *blk = pt_get_block_locked(u, 1);
        uint32_t unit_idx = (uint32_t)((u >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
        if (!blk) {
            vm_unlock();
            return 0;
        }
        if (blk->dmem_off[unit_idx] < 0) {
            if (!ensure_unit_backed_locked(u, blk)) {
                vm_unlock();
                return 0;
            }
        }
    }
    /* require_rw callers (the kernel or the host) are about to write the range without a
     * user-mode fault: disarm it first so the write neither faults nor goes unreported. */
    if (require_rw && r->watch) {
        ww_disarm_range_locked(p_lo, p_hi, 1);
    }
    vm_unlock();
    return 1;
}

/* Back every 64 KiB DMEM unit overlapping an outward-aligned VK_EXT_external_memory_host
 * import [addr, addr + n). Unlike dkb_ps5_mem_back_range(), this tolerates 4 KiB
 * DKB_ST_RESERVED alignment padding introduced when vk_memory.c rounds a 4 KiB-aligned
 * Switch pool outwards to PS5's 16 KiB minImportedHostPointerAlignment, without mutating
 * the logical 4 KiB software page table. Every 16 KiB hardware page in [addr, addr + n)
 * is guaranteed physically backed and at least RO/GPU-accessible before RADV pins it. */
int dkb_ps5_mem_back_import(uint64_t addr, uint64_t n) {
    if (n == 0 || addr >= DKB_PS5_GUEST_VA_LIMIT) {
        return 1;
    }
    if (addr + n < addr) {
        return 0;
    }
    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r) {
        vm_unlock();
        return 1;
    }
    uint64_t lim = addr + n;
    if (lim > r->base + r->size) {
        vm_unlock();
        return 0;
    }

    uint64_t u_lo = align_down_u64(addr, DKB_UNIT_64K);
    uint64_t u_hi = align_up_u64(lim, DKB_UNIT_64K);
    for (uint64_t u = u_lo; u < u_hi; u += DKB_UNIT_64K) {
        DkbPageBlock *blk = pt_get_block_locked(u, 1);
        uint32_t unit_idx = (uint32_t)((u >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
        if (!blk) {
            vm_unlock();
            return 0;
        }
        if (blk->dmem_off[unit_idx] < 0) {
            if (!ensure_unit_backed_locked(u, blk)) {
                vm_unlock();
                return 0;
            }
        }
    }

    /* Guarantee no 16 KiB hardware page inside [addr, lim) remains PROT_NONE when RADV pins it. */
    uint64_t hp_lo = align_down_u64(addr, DKB_PG_16K);
    uint64_t hp_hi = align_up_u64(lim, DKB_PG_16K);
    for (uint64_t hp_addr = hp_lo; hp_addr < hp_hi; hp_addr += DKB_PG_16K) {
        DkbPageBlock *blk = pt_get_block_locked(hp_addr, 0);
        uint32_t hp = (uint32_t)((hp_addr >> 14) & 127u);
        int prot = blk ? hw_prot_for_16k_locked(blk, hp) : 0;
        if (prot == 0) {
            (void)sceKernelMprotect((void *)(uintptr_t)hp_addr, (size_t)DKB_PG_16K, DKB_HW_PROT_RO);
        }
    }
    vm_unlock();
    return 1;
}

static void setup_alt_sigstack(void) {
    stack_t cur;
    if (sigaltstack(NULL, &cur) == 0 && !(cur.ss_flags & SS_DISABLE)) {
        return;
    }
    const size_t sz = 64u << 10;
    void *sp = calloc(1, sz);
    if (!sp) {
        return;
    }
    stack_t ss;
    memset(&ss, 0, sizeof(ss));
    ss.ss_sp = sp;
    ss.ss_size = sz;
    ss.ss_flags = 0;
    (void)sigaltstack(&ss, NULL);
}

static void ps5_fault_signal_handler(int sig, siginfo_t *si, void *uctx) {
    const ucontext_t *uc = (const ucontext_t *)uctx;
    uint64_t fault_addr = (uint64_t)(uintptr_t)(si ? si->si_addr : NULL);
    uint64_t mc_err = uc ? (uint64_t)uc->uc_mcontext.mc_err : 0ULL;
    uintptr_t rip = uc ? (uintptr_t)uc->uc_mcontext.mc_rip : 0u;

    if (sig == SIGSEGV && fault_addr != 0) {
        static _Thread_local uint64_t tl_last_addr = 0;
        static _Thread_local uintptr_t tl_last_rip = 0;
        static _Thread_local uint32_t tl_repeat_count = 0;
        if (fault_addr == tl_last_addr && rip == tl_last_rip) {
            ++tl_repeat_count;
        } else {
            tl_last_addr = fault_addr;
            tl_last_rip = rip;
            tl_repeat_count = 0;
        }

        if (tl_repeat_count < 4u) {
            /* 1) Write-watch disarm + lazy demand-commit MUST run BEFORE g_fault_hook (thaw_fault):
             *    thaw_fault checks plat_mem_state() == PLAT_PROT_RW and returns 1
             *    for watched ranges (stack/heap/alias), which would skip backing! */
            int handled = 0;
            int ww_disarmed = 0;
            /* Combined early-out before vm_lock: with write-watch and demand commit both off
             * this section has nothing to handle, so the fault keeps v0.4.1's no-lock fast
             * path; either feature on takes the lock exactly as before. */
            if (fault_addr < DKB_PS5_GUEST_VA_LIMIT &&
                (__atomic_load_n(&g_write_watch, __ATOMIC_ACQUIRE) > 0 ||
                 __atomic_load_n(&g_demand_commit, __ATOMIC_ACQUIRE)) &&
                __atomic_load_n(&g_vm_owner_tid, __ATOMIC_ACQUIRE) != plat_thread_id()) {
                vm_lock();
                DkbReservedRange *r = find_range_locked(fault_addr);
                if (r != NULL) {
                    DkbPageBlock *blk = pt_get_block_locked(fault_addr, 0);
                    uint32_t sub = (uint32_t)((fault_addr >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
                    uint8_t st = blk ? blk->state[sub] : DKB_ST_RESERVED;
                    int is_write = ((mc_err & 2ULL) != 0ULL);
                    uint64_t u_addr = align_down_u64(fault_addr, DKB_UNIT_64K);
                    uint32_t unit_idx = (uint32_t)((u_addr >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
                    uint32_t hp = (uint32_t)((fault_addr >> 14) & 127u);

                    /* Write watch first: a write into an armed 16 KiB page whose software state
                     * is RW disarms it, makes the page read-write again and marks its RW subpages
                     * written. Runs with or without demand commit; not counted in tl_repeat_count. */
                    if (r->watch && blk != NULL && is_write && st == DKB_ST_RW &&
                        blk->dmem_off[unit_idx] >= 0 && dkb_ww_armed_get(blk->ww_armed, hp)) {
                        dkb_ww_armed_clear(blk->ww_armed, hp);
                        dkb_ww_mark_16k_rw_dirty(blk->ww_dirty, blk->state, hp);
                        (void)sceKernelMprotect(
                            (void *)(uintptr_t)align_down_u64(fault_addr, DKB_PG_16K),
                            (size_t)DKB_PG_16K, DKB_HW_PROT_RW
                        );
                        __atomic_fetch_add(&g_ww_faults, 1ULL, __ATOMIC_RELAXED);
                        handled = 1;
                        ww_disarmed = 1;
                    } else {
                        int permitted = (st == DKB_ST_RW) || (!is_write && st == DKB_ST_READ);
                        if (blk && permitted) {
                            if (blk->dmem_off[unit_idx] < 0 &&
                                __atomic_load_n(&g_demand_commit, __ATOMIC_ACQUIRE)) {
                                /* Back the enclosing batch in one kernel round trip when the
                                 * DKB_PS5_COMMIT_BATCH_KIB conditions hold (falls back to the
                                 * single 64 KiB unit), and account the cost for the watchdog's
                                 * faults=/fault_us= telemetry. */
                                uint64_t t0 = plat_now_ns();
                                if (ensure_batch_backed_locked(fault_addr, r, blk, st)) {
                                    uint64_t dt = plat_now_ns() - t0;
                                    __atomic_fetch_add(&g_dc_faults, 1ULL, __ATOMIC_RELAXED);
                                    __atomic_fetch_add(&g_dc_fault_ns, dt, __ATOMIC_RELAXED);
                                    handled = 1;
                                }
                            } else if (blk->dmem_off[unit_idx] >= 0 && tl_repeat_count < 2u) {
                                /* Another thread may have just backed, disarmed, or thawed it
                                 * while we waited on vm_lock; re-sync the unit's hardware prot. */
                                sync_hw_prot_locked(u_addr, u_addr + DKB_UNIT_64K);
                                handled = 1;
                            }
                        }
                    }
                }
                vm_unlock();
            }
            if (ww_disarmed) {
                tl_last_addr = 0;
                tl_last_rip = 0;
                tl_repeat_count = 0u;
            }
            if (handled) {
                return;
            }

            /* 2) Write-watch / freeze thaw hook on already-backed pages. */
            int (*fhook)(uint64_t) = __atomic_load_n(&g_fault_hook, __ATOMIC_ACQUIRE);
            if (fhook && (mc_err & 2ULL) != 0ULL && fhook(fault_addr)) {
                tl_last_addr = 0;
                tl_last_rip = 0;
                tl_repeat_count = 0u;
                return;
            }
        }
    }

    void (*chook)(const PlatCrash *) = __atomic_load_n(&g_crash_hook, __ATOMIC_ACQUIRE);
    if (chook) {
        Dl_info at;
        Dl_info self;
        memset(&at, 0, sizeof(at));
        memset(&self, 0, sizeof(self));
        int known = ps5_dladdr((const void *)rip, &at) && at.dli_fbase != NULL;
        (void)ps5_dladdr((const void *)&plat_crash_hook, &self);

        PlatCrash c;
        memset(&c, 0, sizeof(c));
        c.what = (sig == SIGSEGV) ? "access violation"
               : (sig == SIGBUS)  ? "bus error"
               : (sig == SIGILL)  ? "illegal instruction"
                                  : "arithmetic exception";
        c.code = (uint32_t)sig;
        c.rip = rip;
        c.offset = known ? (rip - (uintptr_t)at.dli_fbase) : rip;
        c.access = -1;
        if (sig == SIGSEGV || sig == SIGBUS) {
            c.access = (mc_err & 16ULL) ? 8 : ((mc_err & 2ULL) ? 1 : 0);
            c.addr = fault_addr;
        }
        if (known && self.dli_fbase != NULL && at.dli_fbase != self.dli_fbase) {
            c.module = at.dli_fname ? at.dli_fname : "unknown module";
        }
        chook(&c);
    }

    char msg[192];
    snprintf(
        msg, sizeof(msg),
        "[dkb-ps5] FATAL signal=%d addr=0x%llx rip=0x%llx err=0x%llx\n",
        sig, (unsigned long long)fault_addr, (unsigned long long)rip, (unsigned long long)mc_err
    );
    dkb_ps5_klog_signal_safe(msg);
    _exit(128 + sig);
}

static void install_fault_handlers(void) {
    int expected = 0;
    if (!__atomic_compare_exchange_n(&g_sig_installed, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return;
    }
    setup_alt_sigstack();
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = ps5_fault_signal_handler;
    sa.sa_flags = SA_SIGINFO | SA_ONSTACK | SA_NODEFER;
    sigemptyset(&sa.sa_mask);
    (void)sigaction(SIGSEGV, &sa, NULL);
    (void)sigaction(SIGBUS, &sa, NULL);
    (void)sigaction(SIGILL, &sa, NULL);
    (void)sigaction(SIGFPE, &sa, NULL);
    (void)sigaction(SIGABRT, &sa, NULL);
}

int plat_mem_reserve(uint64_t addr, uint64_t n, int watch) {
    if (n == 0 || addr + n < addr || addr + n > DKB_PS5_GUEST_VA_LIMIT) {
        return 0;
    }
    uint64_t aligned_addr = align_down_u64(addr, DKB_UNIT_64K);
    uint64_t aligned_end = align_up_u64(addr + n, DKB_UNIT_64K);
    if (aligned_end <= aligned_addr || aligned_end > DKB_PS5_GUEST_VA_LIMIT) {
        return 0;
    }
    uint64_t aligned_size = aligned_end - aligned_addr;

    vm_lock();
    int cur_n = __atomic_load_n(&g_range_count, __ATOMIC_RELAXED);
    if (cur_n >= DKB_MAX_RANGES || range_overlaps_locked(aligned_addr, aligned_size)) {
        vm_unlock();
        return 0;
    }

    void *va = (void *)(uintptr_t)aligned_addr;
    int32_t rc = sceKernelReserveVirtualRange(&va, (size_t)aligned_size, 0, (size_t)DKB_UNIT_64K);
    if (rc != 0 || (uint64_t)(uintptr_t)va != aligned_addr) {
        if (rc == 0 && va != NULL) {
            (void)sceKernelMunmap(va, (size_t)aligned_size);
        }
        vm_unlock();
        return 0;
    }

    g_ranges[cur_n].base = aligned_addr;
    g_ranges[cur_n].size = aligned_size;
    g_ranges[cur_n].watch = watch ? 1 : 0;
    __atomic_store_n(&g_range_count, cur_n + 1, __ATOMIC_RELEASE);
    vm_unlock();

    install_fault_handlers();
    return 1;
}

int plat_mem_reserve_in(uint64_t lo, uint64_t hi, uint64_t n, uint64_t align, int watch, uint64_t *at) {
    if (!n || !at || hi <= lo || n > hi - lo) {
        return 0;
    }
    if (hi > DKB_PS5_GUEST_VA_LIMIT) {
        hi = DKB_PS5_GUEST_VA_LIMIT;
        if (hi <= lo || n > hi - lo) {
            return 0;
        }
    }
    if (align == 0) {
        align = DKB_UNIT_64K;
    }
    if ((align & (align - 1ULL)) != 0ULL) {
        return 0;
    }
    if (align < DKB_UNIT_64K) {
        align = DKB_UNIT_64K;
    }

    uint64_t start = align_up_u64(lo, align);
    if (start < lo) {
        return 0;
    }

    for (uint64_t a = start; a <= hi - n;) {
        /* Skip already-reserved ranges quickly without kernel round trips. */
        uint64_t skip_to = 0;
        vm_lock();
        int cnt = __atomic_load_n(&g_range_count, __ATOMIC_ACQUIRE);
        uint64_t cand_end = align_up_u64(a + n, DKB_UNIT_64K);
        for (int i = 0; i < cnt; ++i) {
            uint64_t r0 = g_ranges[i].base;
            uint64_t r1 = r0 + g_ranges[i].size;
            if (a < r1 && cand_end > r0 && r1 > skip_to) {
                skip_to = r1;
            }
        }
        vm_unlock();

        if (skip_to > a) {
            uint64_t next = align_up_u64(skip_to, align);
            if (next <= a) {
                break;
            }
            a = next;
            continue;
        }

        if (plat_mem_reserve(a, n, watch)) {
            *at = a;
            return 1;
        }
        if (hi - n - a < align) {
            break;
        }
        a += align;
    }
    return 0;
}

void *plat_mem_alloc(size_t n) {
    if (n == 0) {
        return NULL;
    }
    int64_t limit = dmem_pool_limit();
    if (limit <= 0) {
        return calloc(1, n);
    }
    size_t aligned = (size_t)align_up_u64((uint64_t)n, DKB_UNIT_64K);
    if (aligned < n) {
        return NULL;
    }
    int64_t phys = 0;
    if (sceKernelAllocateDirectMemory(0, limit, aligned, (size_t)DKB_UNIT_64K,
                                      PS5_KERNEL_DIRECT_TYPE_CPU, &phys) != 0) {
        return calloc(1, n);
    }
    void *va = NULL;
    if (sceKernelMapDirectMemory(&va, aligned, DKB_HW_PROT_RW, 0, phys, (size_t)DKB_UNIT_64K) != 0 || !va) {
        (void)sceKernelReleaseDirectMemory(phys, aligned);
        return calloc(1, n);
    }
    memset(va, 0, aligned);
    return va;
}

/* A block of direct memory for data that is dropped whole. Unlike plat_mem_alloc it never falls back to flexible
 * memory (NULL instead), is not cleared, and can be given back. phys is needed to free it. */
void *dkb_ps5_dmem_block_alloc(size_t n, int64_t *phys) {
    if (!phys || n == 0) {
        return NULL;
    }
    int64_t limit = dmem_pool_limit();
    size_t aligned = (size_t)align_up_u64((uint64_t)n, DKB_UNIT_64K);
    if (limit <= 0 || aligned < n ||
        sceKernelAllocateDirectMemory(0, limit, aligned, (size_t)DKB_UNIT_64K, PS5_KERNEL_DIRECT_TYPE_CPU, phys) != 0) {
        return NULL;
    }
    void *va = NULL;
    if (sceKernelMapDirectMemory(&va, aligned, DKB_HW_PROT_RW, 0, *phys, (size_t)DKB_UNIT_64K) == 0 && va) {
        return va;
    }
    (void)sceKernelReleaseDirectMemory(*phys, aligned);
    return NULL;
}

/* 1 when the memory went back to the system. The physical range is kept if the unmap fails: releasing memory that is
 * still mapped would let someone else's data show through it. */
int dkb_ps5_dmem_block_free(void *va, size_t n, int64_t phys) {
    size_t aligned = (size_t)align_up_u64((uint64_t)n, DKB_UNIT_64K);
    if (sceKernelMunmap(va, aligned) != 0 || sceKernelReleaseDirectMemory(phys, aligned) != 0) {
        dkb_ps5_klog("[dkb-ps5][mem] dkb_ps5_dmem_block_free: block not returned\n");
        return 0;
    }
    return 1;
}

int plat_mem_commit(uint64_t addr, size_t n) {
    int eager = (__atomic_load_n(&g_demand_commit, __ATOMIC_ACQUIRE) == 0);
    vm_lock();
    int ok = commit_range_locked(addr, (uint64_t)n, eager);
    vm_unlock();
    return ok;
}

static int unit_64k_all_reserved_locked(const DkbPageBlock *blk, uint32_t unit_idx) {
    uint32_t base_sub = unit_idx << 4;
    for (uint32_t k = 0; k < 16u; ++k) {
        if (blk->state[base_sub + k] != DKB_ST_RESERVED) {
            return 0;
        }
    }
    return 1;
}

int plat_mem_decommit(uint64_t addr, uint64_t n) {
    if (n == 0) {
        return 1;
    }
    if (addr + n < addr || addr + n > DKB_PS5_GUEST_VA_LIMIT) {
        return 0;
    }
    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r || addr + n > r->base + r->size) {
        vm_unlock();
        return 0;
    }

    uint64_t p_lo = align_down_u64(addr, DKB_PG_4K);
    uint64_t p_hi = align_up_u64(addr + n, DKB_PG_4K);

    for (uint64_t p = p_lo; p < p_hi; p += DKB_PG_4K) {
        DkbPageBlock *blk = pt_get_block_locked(p, 0);
        if (blk) {
            uint32_t sub = (uint32_t)((p >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
            blk->state[sub] = DKB_ST_RESERVED;
            dkb_ww_dirty_clear(blk->ww_dirty, sub);
        }
    }

    uint64_t u_lo = align_down_u64(p_lo, DKB_UNIT_64K);
    uint64_t u_hi = align_up_u64(p_hi, DKB_UNIT_64K);
    for (uint64_t u = u_lo; u < u_hi; u += DKB_UNIT_64K) {
        DkbPageBlock *blk = pt_get_block_locked(u, 0);
        if (!blk) {
            continue;
        }
        uint32_t unit_idx = (uint32_t)((u >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
        int64_t phys = blk->dmem_off[unit_idx];
        if (phys < 0) {
            for (uint32_t k = 0; k < 4u; ++k) {
                dkb_ww_armed_clear(blk->ww_armed, (unit_idx << 2) + k);
            }
            continue;
        }
        if (unit_64k_all_reserved_locked(blk, unit_idx)) {
            for (uint32_t k = 0; k < 4u; ++k) {
                dkb_ww_armed_clear(blk->ww_armed, (unit_idx << 2) + k);
            }
            void *va = (void *)(uintptr_t)u;
            (void)sceKernelMunmap(va, (size_t)DKB_UNIT_64K);
            (void)sceKernelReleaseDirectMemory(phys, (size_t)DKB_UNIT_64K);
            blk->dmem_off[unit_idx] = -1;
            /* Re-reserve the 64 KiB hole so the virtual range stays claimed. */
            void *re_va = (void *)(uintptr_t)u;
            int32_t rrc = sceKernelReserveVirtualRange(&re_va, (size_t)DKB_UNIT_64K, 0, (size_t)DKB_UNIT_64K);
            if (rrc == 0 && (uint64_t)(uintptr_t)re_va != u && re_va != NULL) {
                (void)sceKernelMunmap(re_va, (size_t)DKB_UNIT_64K);
            }
        } else {
            /* Adjacent live 4 KiB pages exist in this 64 KiB unit: zero only the decommitted subpages. */
            uint64_t z0 = (u > p_lo) ? u : p_lo;
            uint64_t z1 = (u + DKB_UNIT_64K < p_hi) ? (u + DKB_UNIT_64K) : p_hi;
            if (z0 < z1) {
                ww_disarm_range_locked(z0, z1, 0);
                uint64_t hw0 = align_down_u64(z0, DKB_PG_16K);
                uint64_t hw1 = align_up_u64(z1, DKB_PG_16K);
                (void)sceKernelMprotect((void *)(uintptr_t)hw0, (size_t)(hw1 - hw0), DKB_HW_PROT_RW);
                memset((void *)(uintptr_t)z0, 0, (size_t)(z1 - z0));
                sync_hw_prot_locked(z0, z1);
            }
        }
    }

    vm_unlock();
    return 1;
}

int plat_mem_protect(uint64_t addr, uint64_t n, int prot) {
    if (n == 0) {
        return 1;
    }
    uint8_t st = DKB_ST_NONE;
    if (prot == PLAT_PROT_READ) {
        st = DKB_ST_READ;
    } else if (prot == PLAT_PROT_RW) {
        st = DKB_ST_RW;
    }

    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r || addr + n < addr || addr + n > r->base + r->size) {
        vm_unlock();
        /* Outside our reserved guest ranges (e.g. plat_mem_alloc): apply hardware mprotect directly. */
        uint64_t hw0 = align_down_u64(addr, DKB_PG_16K);
        uint64_t hw1 = align_up_u64(addr + n, DKB_PG_16K);
        int hw_p = (prot == PLAT_PROT_RW) ? DKB_HW_PROT_RW
                 : (prot == PLAT_PROT_READ) ? DKB_HW_PROT_RO : 0;
        return (sceKernelMprotect((void *)(uintptr_t)hw0, (size_t)(hw1 - hw0), hw_p) == 0) ? 1 : 0;
    }

    uint64_t p_lo = align_down_u64(addr, DKB_PG_4K);
    uint64_t p_hi = align_up_u64(addr + n, DKB_PG_4K);
    int eager = (__atomic_load_n(&g_demand_commit, __ATOMIC_ACQUIRE) == 0);
    int backed_new_unit = 0;

    for (uint64_t p = p_lo; p < p_hi; p += DKB_PG_4K) {
        DkbPageBlock *blk = pt_get_block_locked(p, st >= DKB_ST_READ ? 1 : 0);
        if (!blk) {
            if (st >= DKB_ST_READ) {
                vm_unlock();
                return 0;
            }
            continue;
        }
        uint32_t sub = (uint32_t)((p >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
        if (blk->state[sub] == DKB_ST_RESERVED) {
            if (st < DKB_ST_READ) {
                continue;
            }
            if (eager) {
                uint64_t u_addr = align_down_u64(p, DKB_UNIT_64K);
                uint32_t unit_idx = (uint32_t)((u_addr >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
                int was_unbacked = (blk->dmem_off[unit_idx] < 0);
                if (!ensure_unit_backed_locked(u_addr, blk)) {
                    vm_unlock();
                    return 0;
                }
                if (was_unbacked) {
                    backed_new_unit = 1;
                }
            }
        }
        blk->state[sub] = st;
        if (st == DKB_ST_RW) {
            dkb_ww_dirty_set(blk->ww_dirty, sub);
        } else {
            /* Preserve ww_dirty across PLAT_PROT_READ so writes right before mem_freeze()
             * remain visible to vk_memory.c (freeze_pass -> ww_stamp); only clear on NONE. */
            if (st < DKB_ST_READ) {
                dkb_ww_dirty_clear(blk->ww_dirty, sub);
            }
            if (!dkb_ww_16k_has_rw(blk->state, sub >> 2)) {
                dkb_ww_armed_clear(blk->ww_armed, sub >> 2);
            }
        }
    }
    if (st == DKB_ST_RW) {
        /* Protecting RW disarms the range: the sync below would keep an armed page read-only. */
        ww_disarm_range_locked(p_lo, p_hi, 0);
    }

    if (backed_new_unit) {
        sync_hw_prot_locked(align_down_u64(p_lo, DKB_UNIT_64K), align_up_u64(p_hi, DKB_UNIT_64K));
    } else {
        sync_hw_prot_locked(p_lo, p_hi);
    }
    vm_unlock();
    return 1;
}

static int decode_state(uint8_t st) {
    if (st == DKB_ST_RESERVED) {
        return PLAT_MEM_RESERVED;
    }
    if (st == DKB_ST_NONE) {
        return PLAT_PROT_NONE;
    }
    if (st == DKB_ST_READ) {
        return PLAT_PROT_READ;
    }
    return PLAT_PROT_RW;
}

int plat_mem_state(uint64_t addr, uint64_t limit, uint64_t *end) {
    if (addr >= limit || addr >= DKB_PS5_GUEST_VA_LIMIT) {
        if (end) {
            *end = limit;
        }
        return PLAT_MEM_FREE;
    }
    uint64_t lim = (limit < DKB_PS5_GUEST_VA_LIMIT) ? limit : DKB_PS5_GUEST_VA_LIMIT;

    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r) {
        uint64_t next_start = lim;
        int cnt = __atomic_load_n(&g_range_count, __ATOMIC_ACQUIRE);
        for (int i = 0; i < cnt; ++i) {
            if (g_ranges[i].base > addr && g_ranges[i].base < next_start) {
                next_start = g_ranges[i].base;
            }
        }
        vm_unlock();
        if (end) {
            *end = next_start;
        }
        return PLAT_MEM_FREE;
    }

    uint64_t r_end = r->base + r->size;
    if (r_end < lim) {
        lim = r_end;
    }

    uint64_t cur = align_down_u64(addr, DKB_PG_4K);
    DkbPageBlock *blk0 = pt_get_block_locked(cur, 0);
    uint8_t s0 = blk0 ? blk0->state[(cur >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u)] : DKB_ST_RESERVED;

    while (cur < lim) {
        DkbPageBlock *blk = pt_get_block_locked(cur, 0);
        if (!blk) {
            if (s0 != DKB_ST_RESERVED) {
                break;
            }
            uint64_t next_blk = align_down_u64(cur, DKB_BLOCK_2M) + DKB_BLOCK_2M;
            cur = (next_blk < lim) ? next_blk : lim;
            continue;
        }
        uint32_t sub = (uint32_t)((cur >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
        if (blk->state[sub] != s0) {
            break;
        }
        cur += DKB_PG_4K;
    }

    vm_unlock();
    if (end) {
        *end = (cur < lim) ? cur : lim;
    }
    return decode_state(s0);
}

/* Per-block 16 KiB hardware write-watch over the watched reservations, gated by
 * DKB_PS5_WRITE_WATCH (default 0): disabled, answers UINT64_MAX and the Vulkan backend falls
 * back to untracked hashing. how (v0.6.0 platform.h): PLAT_WW_RESET reports the written pages
 * and starts them over as unwritten, arming their 16 KiB pages read-only; PLAT_WW_FAST is
 * ignored cleanly, so how == PLAT_WW_FAST alone is a peek (memory.c mem_written_peek) that
 * reports dirty pages without clearing a bit and without arming. Pages come back in address
 * order, and a full answer (got == max) resets only the pages it holds, so the caller
 * (vk_memory.c ww_stamp) resumes after the last page reported. */
uint64_t plat_mem_written(uint64_t addr, uint64_t n, uint64_t *pages, uint64_t max, int how) {
    int reset = (how & PLAT_WW_RESET) != 0;
    if (!max || !n) {
        return 0;
    }
    if (!ww_is_enabled()) {
        return UINT64_MAX;
    }
    if (addr >= DKB_PS5_GUEST_VA_LIMIT || addr + n < addr) {
        return UINT64_MAX;
    }

    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (!r || !r->watch || addr + n > r->base + r->size) {
        vm_unlock();
        return UINT64_MAX;
    }

    uint64_t p_lo = align_down_u64(addr, DKB_PG_4K);
    uint64_t p_hi = align_up_u64(addr + n, DKB_PG_4K);
    uint64_t got = 0;
    uint64_t arm_run_lo = 0;
    uint64_t arm_run_hi = 0;

    for (uint64_t cur = p_lo; cur < p_hi && got < max;) {
        DkbPageBlock *blk = pt_get_block_locked(cur, 0);
        if (!blk) {
            uint64_t next_blk = align_down_u64(cur, DKB_BLOCK_2M) + DKB_BLOCK_2M;
            cur = (next_blk < p_hi) ? next_blk : p_hi;
            continue;
        }
        uint32_t unit_idx = (uint32_t)((cur >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
        if (blk->dmem_off[unit_idx] < 0) {
            uint64_t next_unit = align_down_u64(cur, DKB_UNIT_64K) + DKB_UNIT_64K;
            cur = (next_unit < p_hi) ? next_unit : p_hi;
            continue;
        }

        uint32_t sub0 = (uint32_t)((cur >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
        uint32_t hp = (uint32_t)((cur >> 14) & 127u);
        if ((sub0 & 63u) == 0u && cur + (64ULL * DKB_PG_4K) <= p_hi &&
            blk->ww_dirty[sub0 >> 6] == 0ULL &&
            (!reset || (((blk->ww_armed[hp >> 6] >> (hp & 63u)) & 0xFFFFULL) == 0xFFFFULL))) {
            /* 64 clean subpages, all armed on a reset: nothing to report or arm in this span. */
            cur += 64ULL * DKB_PG_4K;
            continue;
        }

        uint64_t hp_base = align_down_u64(cur, DKB_PG_16K);
        uint64_t hp_end = hp_base + DKB_PG_16K;
        uint64_t sub_hi = (hp_end < p_hi) ? hp_end : p_hi;

        if (dkb_ww_dirty_4k_mask_for_16k(blk->ww_dirty, hp) != 0u) {
            uint32_t reported_subs[4];
            int nrep = 0;
            for (uint64_t sp = cur; sp < sub_hi && got < max; sp += DKB_PG_4K) {
                uint32_t sub = (uint32_t)((sp >> 12) & (DKB_SUBPAGES_PER_BLOCK - 1u));
                if (blk->state[sub] >= DKB_ST_READ && dkb_ww_dirty_get(blk->ww_dirty, sub)) {
                    pages[got++] = sp;
                    if (reset && nrep < 4) {
                        reported_subs[nrep++] = sub;
                    }
                }
            }
            if (reset && nrep > 0) {
                /* Only clear reported 4 KiB dirty bits when doing so leaves the whole 16 KiB
                 * page clean (so it will immediately arm RO below, or has no RW subpages left).
                 * Otherwise a sibling dirty subpage would block arming and leave the cleared
                 * subpage hardware-RW indefinitely, missing subsequent CPU writes. */
                uint32_t before_mask = dkb_ww_dirty_4k_mask_for_16k(blk->ww_dirty, hp);
                uint32_t clear_mask = 0u;
                for (int r_i = 0; r_i < nrep; ++r_i) {
                    clear_mask |= (1u << (reported_subs[r_i] & 3u));
                }
                if ((before_mask & ~clear_mask) == 0u || !dkb_ww_16k_has_rw(blk->state, hp)) {
                    for (int r_i = 0; r_i < nrep; ++r_i) {
                        dkb_ww_dirty_clear(blk->ww_dirty, reported_subs[r_i]);
                    }
                }
            }
        }

        /* Arm only once the whole 16 KiB page is clean: a truncated answer (got == max) never
         * arms a page that still holds unreported subpages, so the caller's resumed query
         * finishes the page and a page shared by two 4 KiB ranges is never armed over a dirty
         * neighbour. Residual window: after a page's reset, new writes to it stay untracked
         * until its dirty neighbour's next query, because the page cannot re-arm while any
         * subpage is dirty. */
        if (reset && !dkb_ww_armed_get(blk->ww_armed, hp) &&
            dkb_ww_dirty_4k_mask_for_16k(blk->ww_dirty, hp) == 0u &&
            dkb_ww_16k_has_rw(blk->state, hp)) {
            dkb_ww_armed_set(blk->ww_armed, hp);
            if (arm_run_hi == hp_base) {
                arm_run_hi = hp_end;
            } else {
                if (arm_run_lo < arm_run_hi) {
                    (void)sceKernelMprotect(
                        (void *)(uintptr_t)arm_run_lo,
                        (size_t)(arm_run_hi - arm_run_lo),
                        DKB_HW_PROT_RO
                    );
                }
                arm_run_lo = hp_base;
                arm_run_hi = hp_end;
            }
        }
        cur = sub_hi;
    }

    if (arm_run_lo < arm_run_hi) {
        (void)sceKernelMprotect(
            (void *)(uintptr_t)arm_run_lo,
            (size_t)(arm_run_hi - arm_run_lo),
            DKB_HW_PROT_RO
        );
    }
    vm_unlock();
    return got;
}

void plat_mem_prewrite(uint64_t addr, uint64_t n) {
    if (!n || addr >= DKB_PS5_GUEST_VA_LIMIT || addr + n < addr || !ww_is_enabled()) {
        return;
    }
    vm_lock();
    DkbReservedRange *r = find_range_locked(addr);
    if (r && r->watch && addr + n <= r->base + r->size) {
        ww_disarm_range_locked(align_down_u64(addr, DKB_PG_4K), align_up_u64(addr + n, DKB_PG_4K), 1);
    }
    vm_unlock();
}

/* DKB_WB_LAZY=0 on PS5: sealing is unsupported so access hook and seal both return 0. */
int plat_mem_seal(uint64_t addr, uint64_t n, int on) {
    (void)addr;
    (void)n;
    (void)on;
    return 0;
}

int plat_mem_access_hook(int (*fn)(uint64_t addr)) {
    (void)fn;
    return 0;
}

void plat_mem_fault_hook(int (*fn)(uint64_t addr)) {
    __atomic_store_n(&g_fault_hook, fn, __ATOMIC_RELEASE);
    install_fault_handlers();
}

/* Windows-only lazy heap and read/write probe hooks: clean no-op stubs on PS5. */
void plat_mem_lazy_commit_hook(void (*fn)(uint64_t addr, uint64_t size, int post)) { (void)fn; }
void plat_mem_lazy(uint64_t base, uint64_t size) { (void)base; (void)size; }
void plat_mem_lazy_chunk(uint64_t bytes) { (void)bytes; }
uint64_t plat_mem_lazy_run(uint64_t a, uint64_t e, int *known) {
    (void)a;
    if (known) {
        *known = 0;
    }
    return e;
}
void plat_mem_lazy_mark(uint64_t a, uint64_t e) { (void)a; (void)e; }
uint64_t plat_mem_lazy_faults(void) { return 0; }
void plat_mem_probe_hooks(int (*fault)(uint64_t addr, int write, uint64_t rip),
                          int (*marked)(uint64_t addr, uint64_t n),
                          void (*release)(uint64_t addr, uint64_t n, uintptr_t caller)) {
    (void)fault;
    (void)marked;
    (void)release;
}
void plat_mem_fault_ret_hook(void (*fn)(uint64_t *rip)) { (void)fn; }
uint32_t plat_mem_lazy_failure(uint64_t *addr) {
    if (addr) {
        *addr = 0;
    }
    return 0;
}

void plat_crash_hook(void (*fn)(const PlatCrash *c)) {
    __atomic_store_n(&g_crash_hook, fn, __ATOMIC_RELEASE);
    install_fault_handlers();
}

const char *plat_crash_dump(void) {
    return NULL;
}

int plat_mem_readable(uint64_t addr, uint64_t n) {
    uint64_t len = n ? n : 1ULL;
    if (addr + len < addr) {
        return 0;
    }
    uint64_t cur = addr;
    uint64_t lim = addr + len;

    while (cur < lim) {
        uint64_t end = lim;
        int st = plat_mem_state(cur, lim, &end);
        if (st == PLAT_PROT_READ || st == PLAT_PROT_RW) {
            if (end <= cur) {
                break;
            }
            cur = end;
            continue;
        }
        if (st == PLAT_MEM_FREE) {
            /* Host allocation / static data outside reserved guest ranges: query kernel protection. */
            void *q_start = NULL;
            void *q_end = NULL;
            uint32_t q_prot = 0;
            if (sceKernelQueryMemoryProtection((void *)(uintptr_t)cur, &q_start, &q_end, &q_prot) != 0) {
                return 0;
            }
            if ((q_prot & PS5_KERNEL_PROT_CPU_READ) == 0u) {
                return 0;
            }
            uint64_t next = (uint64_t)(uintptr_t)q_end;
            if (next <= cur) {
                next = cur + DKB_PG_16K;
            }
            cur = (next < lim) ? next : lim;
            continue;
        }
        return 0;
    }
    return 1;
}

int plat_mem_read(uint64_t addr, void *out, size_t n) {
    if (n == 0) {
        return 1;
    }
    if (!out || !plat_mem_readable(addr, (uint64_t)n)) {
        return 0;
    }
    if (addr < DKB_PS5_GUEST_VA_LIMIT) {
        uint8_t *dst = (uint8_t *)out;
        uint64_t cur = addr;
        uint64_t lim = addr + (uint64_t)n;
        vm_lock();
        DkbReservedRange *r = find_range_locked(cur);
        if (r && lim <= r->base + r->size) {
            while (cur < lim) {
                uint64_t u_next = align_down_u64(cur, DKB_UNIT_64K) + DKB_UNIT_64K;
                uint64_t chunk = (u_next < lim ? u_next : lim) - cur;
                DkbPageBlock *blk = pt_get_block_locked(cur, 0);
                uint32_t unit_idx = (uint32_t)((cur >> 16) & (DKB_UNITS_PER_BLOCK - 1u));
                if (!blk || blk->dmem_off[unit_idx] < 0) {
                    memset(dst, 0, (size_t)chunk);
                } else {
                    memcpy(dst, (const void *)(uintptr_t)cur, (size_t)chunk);
                }
                dst += chunk;
                cur += chunk;
            }
            vm_unlock();
            return 1;
        }
        vm_unlock();
    }
    memcpy(out, (const void *)(uintptr_t)addr, n);
    return 1;
}

void *plat_aligned_alloc(size_t size, size_t align) {
    void *p = NULL;
    if (align < sizeof(void *)) {
        align = sizeof(void *);
    }
    return (posix_memalign(&p, align, size) == 0) ? p : NULL;
}

void plat_aligned_free(void *p) {
    free(p);
}

void plat_mem_info(float *used_mb, float *total_mb, float *proc_mb) {
    DkbPs5Arena arena;
    if (dkb_mem_query_arena(&arena) && arena.dmem_total_bytes > 0) {
        uint64_t used_b = (arena.dmem_total_bytes >= arena.dmem_free_bytes)
                            ? (arena.dmem_total_bytes - arena.dmem_free_bytes)
                            : 0ULL;
        float tot = (float)((double)arena.dmem_total_bytes / (1024.0 * 1024.0));
        float used = (float)((double)used_b / (1024.0 * 1024.0));
        if (used_mb) *used_mb = used;
        if (total_mb) *total_mb = tot;
        if (proc_mb) *proc_mb = used;
    } else {
        if (used_mb) *used_mb = -1.0f;
        if (total_mb) *total_mb = (float)DKB_PS5_DMEM_TOTAL_MB;
        if (proc_mb) *proc_mb = -1.0f;
    }
}

int plat_mem_avail(uint64_t *avail, uint64_t *swap_free, uint64_t *total, int *has_swap) {
    DkbPs5Arena arena;
    if (!dkb_mem_query_arena(&arena)) {
        return 0;
    }
    const uint64_t floor_bytes = (uint64_t)DKB_PS5_MEM_FLOOR_MB * 1024ULL * 1024ULL;
    const uint64_t usable_free = (arena.dmem_free_bytes > floor_bytes)
                                   ? (arena.dmem_free_bytes - floor_bytes)
                                   : 0ULL;
    if (avail) *avail = usable_free;
    if (swap_free) *swap_free = 0ULL;
    if (total) *total = arena.dmem_total_bytes;
    if (has_swap) *has_swap = DKB_PS5_HAS_SWAP;
    return 1;
}

int plat_mem_trim(void) {
    struct ps5_heap_stats before;
    struct ps5_heap_stats after;
    memset(&before, 0, sizeof(before));
    memset(&after, 0, sizeof(after));
    ps5_heap_stats(&before);
    ps5_heap_trim();
    ps5_heap_stats(&after);
    return (after.mapped_bytes < before.mapped_bytes) ? 1 : 0;
}

void plat_commit_info(double *proc_mb, double *used_mb, double *limit_mb) {
    DkbPs5Arena arena;
    if (dkb_mem_query_arena(&arena) && arena.dmem_total_bytes > 0) {
        uint64_t used_b = (arena.dmem_total_bytes >= arena.dmem_free_bytes)
                            ? (arena.dmem_total_bytes - arena.dmem_free_bytes)
                            : 0ULL;
        double tot = (double)arena.dmem_total_bytes / (1024.0 * 1024.0);
        double used = (double)used_b / (1024.0 * 1024.0);
        if (proc_mb) *proc_mb = used;
        if (used_mb) *used_mb = used;
        if (limit_mb) *limit_mb = tot;
    } else {
        if (proc_mb) *proc_mb = -1.0;
        if (used_mb) *used_mb = -1.0;
        if (limit_mb) *limit_mb = -1.0;
    }
}

void plat_process_memory(uint64_t *resident, uint64_t *private_bytes) {
    DkbPs5Arena arena;
    uint64_t used = 0;
    if (dkb_mem_query_arena(&arena) && arena.dmem_total_bytes >= arena.dmem_free_bytes) {
        used = arena.dmem_total_bytes - arena.dmem_free_bytes;
    }
    if (resident) *resident = used;
    if (private_bytes) *private_bytes = used;
}

void plat_mem_walk(void (*fn)(uint64_t base, uint64_t size, int kind, void *arg), void *arg) {
    (void)fn;
    (void)arg;
}

uint64_t plat_mem_resident(uint64_t base, uint64_t size) {
    (void)base;
    (void)size;
    return 0;
}

void plat_vm_stats(PlatVmStat out[PLAT_VM_N]) {
    if (out) {
        memset(out, 0, PLAT_VM_N * sizeof(*out));
    }
}

#endif /* __has_include("platform/platform.h") */
