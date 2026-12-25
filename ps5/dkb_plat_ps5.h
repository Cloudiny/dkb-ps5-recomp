/*
 * dkb-ps5-recomp — PS5 platform contracts and memory/stack constants.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_PLAT_PS5_H
#define DKB_PLAT_PS5_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(__cplusplus)
static_assert(sizeof(wchar_t) == 2, "PS5 x86_64-sie-ps5 ABI requires 16-bit wchar_t");
#else
_Static_assert(sizeof(wchar_t) == 2, "PS5 x86_64-sie-ps5 ABI requires 16-bit wchar_t");
#endif

#define DKB_PS5_TITLE_ID "PPSA99200"
#define DKB_PS5_PARAM_ATTR3 0x140040u
#define DKB_PS5_HAS_SWAP 0

#define DKB_PS5_MEM_FLOOR_MB 220u
#define DKB_PS5_DMEM_TOTAL_MB 12016u
#define DKB_PS5_FMEM_TOTAL_MB 720u
#define DKB_PS5_FMEM_BUDGET_MB 450u

#define DKB_PS5_PAGE_SIZE 0x4000u
#define DKB_PS5_DIRECT_UNIT 0x10000u
#define DKB_PS5_GUEST_VA_LIMIT (1ULL << 39)
#define DKB_PS5_HOST_VA_LIMIT (1ULL << 40)   /* thread stacks stay below this */
#define DKB_PS5_HOST_STACK_B (2u << 20)
#define DKB_PS5_GUEST_STACK_B (4u << 20)
#define DKB_PS5_DSTACK_SLOT_STRIDE (8u << 20)
#define DKB_PS5_DSTACK_MAX_SLOTS 256u
#define DKB_PS5_MIN_STACK_B (256u << 10)

#define DKB_PS5_DATA_ROOT "/data/dkb-ps5"
#define DKB_PS5_SAVES_ROOT "/data/dkb-ps5/saves"
#define DKB_PS5_LOGS_DIR "/data/dkb-ps5/logs"
#define DKB_PS5_LOG_PATH "/data/dkb-ps5/logs/dkb.log"
#define DKB_PS5_KLOG_PATH "/data/dkb-ps5/logs/dkb_ps5.log"
#define DKB_PS5_TMP_DIR "/data/dkb-ps5/tmp"

/* Resolve the active PS5 data root at runtime (/app0/dkb_data_root.txt marker,
 * DKB_PS5_DATA_ROOT env, or storage probe across /mnt/ext1, /mnt/ext0, /mnt/usb0, /data). */
const char *dkb_ps5_data_root(void);

typedef struct DkbPs5Arena {
    uint64_t dmem_total_bytes;
    uint64_t dmem_free_bytes;
    uint64_t dmem_largest_bytes;
    uint64_t fmem_free_bytes;
    uint32_t free_ranges;
    uint32_t floor_mb;
    int floor_ok;
} DkbPs5Arena;

typedef struct DkbPs5HeapInfo {
    uint64_t mapped_bytes;
    uint64_t peak_bytes;
    uint64_t in_use_bytes;
    uint64_t libc_fallbacks;
    uint32_t arenas;
    uint32_t segments;
} DkbPs5HeapInfo;

int dkb_mem_query_arena(DkbPs5Arena *out);
int dkb_mem_avail_floor_ok(const DkbPs5Arena *arena);
int dkb_mem_query_heap(DkbPs5HeapInfo *out);

void dkb_ps5_init_platform(void);
void dkb_ps5_lock_configure(void);
void dkb_ps5_write_watch_configure(void);
int dkb_ps5_write_watch_enabled(void);
int dkb_ps5_ccx_pin_enabled(void);
uint64_t dkb_ps5_ww_fault_count(void);
void dkb_ps5_mem_fault_stats(uint64_t *faults, uint64_t *fault_us);
void dkb_ps5_set_async_preempt(int enabled);
int dkb_ps5_get_async_preempt(void);
void dkb_ps5_set_demand_commit(int enabled);
int dkb_ps5_get_demand_commit(void);
int dkb_ps5_mem_back_range(uint64_t addr, uint64_t n, int require_rw);
int dkb_ps5_mem_back_import(uint64_t addr, uint64_t n);
size_t dkb_ps5_stack_cap_for_name(const char *name, size_t requested);
int dkb_ps5_user_save_dir(char *out, size_t cap);
void dkb_ps5_klog(const char *msg);
void dkb_ps5_klog_signal_safe(const char *msg);

/* Thread stacks in direct memory (DKB_PS5_DMEM_STACKS, on by default; 0 = flexible memory). Applied once after
 * cfg_init(). Each stack has a 64 KiB PROT_NONE guard; a dedicated thread frees the ones of detached threads. */
typedef struct DkbPs5DmemStackStats {
    uint64_t alloc_ok;
    uint64_t alloc_fallback;
    uint64_t reaped;
    uint64_t joined;
    uint64_t live_count;
    uint64_t peak_count;
    uint64_t live_bytes;
    uint64_t retained_bytes;
    uint64_t unmap_failed;
    uint64_t release_failed;
    uint64_t join_failed;
    uint64_t va_min;
    uint64_t va_max;
} DkbPs5DmemStackStats;

void dkb_ps5_apply_dmem_stacks(int enabled);
int dkb_ps5_get_dmem_stacks(void);
void dkb_ps5_dmem_stack_stats(DkbPs5DmemStackStats *out);
int dkb_ps5_dmem_stack_format_summary(char *out, size_t cap);

int dkb_display_probe_init(void);
int dkb_input_probe_init(void);
int dkb_audio_probe_init(void);

#ifdef __cplusplus
}
#endif

#endif /* DKB_PLAT_PS5_H */
