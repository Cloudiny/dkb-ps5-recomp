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
#define DKB_PS5_GUEST_VA_LIMIT (1ULL << 39)
#define DKB_PS5_HOST_STACK_B (2u << 20)
#define DKB_PS5_GUEST_STACK_B (4u << 20)

typedef struct DkbPs5Arena {
    uint64_t dmem_total_bytes;
    uint64_t dmem_free_bytes;
    uint64_t dmem_largest_bytes;
    uint64_t fmem_free_bytes;
    uint32_t free_ranges;
    uint32_t floor_mb;
    int floor_ok;
} DkbPs5Arena;

int dkb_mem_query_arena(DkbPs5Arena *out);
int dkb_mem_avail_floor_ok(const DkbPs5Arena *arena);
int dkb_display_probe_init(void);
int dkb_input_probe_init(void);
int dkb_audio_probe_init(void);

#ifdef __cplusplus
}
#endif

#endif /* DKB_PLAT_PS5_H */
