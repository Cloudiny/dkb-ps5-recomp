"""Recording copy marks (DKB_COPY_MARKS), the command-memory fallback and the sliced sweep: nvn_api_cmd.c in a host harness."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from unittest import SkipTest

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "third_party/dkb-pc-recomp/runtime"
NVN_CMD_C = RUNTIME / "nvn_api_cmd.c"
CFG_C = RUNTIME / "cfg.c"
HOST_H = RUNTIME / "host.h"
MEMORY_C = RUNTIME / "memory.c"

HARNESS_C = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#include "cpu.h"
#include "gfx.h"
#include "host.h"
#include "nvn_api.h"
#include "platform/platform.h"

#define PROC(n) void nvnp_##n(Cpu *c)
PROC(nvnCommandBufferInitialize);
PROC(nvnCommandBufferFinalize);
PROC(nvnCommandBufferAddCommandMemory);
PROC(nvnCommandBufferAddControlMemory);
PROC(nvnCommandBufferBeginRecording);
PROC(nvnCommandBufferEndRecording);
PROC(nvnCommandBufferBindUniformBuffer);
PROC(nvnCommandBufferCallCommands);
PROC(nvnCommandBufferBarrier);
#undef PROC

#define UP(p) ((uint64_t)(uintptr_t)(p))
static uint64_t call(void (*fn)(Cpu *), const uint64_t args[8]) {
    Cpu c = {0};
    memcpy(c.x, args, sizeof c.x[0] * 8);
    fn(&c);
    return c.x[0];
}
#define CALL(n, ...) call(nvnp_##n, (const uint64_t[8]){__VA_ARGS__})

static int checks, failures;
#define CHECK(cond, text)                                                                                            \
    do {                                                                                                             \
        checks++;                                                                                                    \
        if (!(cond)) {                                                                                               \
            failures++;                                                                                              \
            fprintf(stderr, "FAIL (line %d): %s\n", __LINE__, text);                                                 \
        }                                                                                                            \
    } while (0)

unsigned rt_trace;
static uint64_t g_replayed;
static char g_last_stats[512];
static char g_logs[4096];
static int g_hold_depth;
static pthread_mutex_t g_log_mu = PTHREAD_MUTEX_INITIALIZER;

int rt_ab(void) { return 0; }
int rt_knob(const char *name, const char *def) {
    if (!strcmp(name, "COPY_MARKS")) {
        const char *e = getenv("TEST_COPY_MARKS");
        return e ? atoi(e) != 0 : (!def || strcmp(def, "0") != 0);
    }
    if (!strcmp(name, "COPY_SHARDS")) {
        const char *e = getenv("TEST_COPY_SHARDS");
        return e ? atoi(e) != 0 : (!def || strcmp(def, "0") != 0);
    }
    if (!strcmp(name, "CMD_REC_FAST")) return 1;
    return !def || strcmp(def, "0") != 0;
}
int cfg_bool(const char *name) {
    if (!strcmp(name, "DKB_CALL_REF")) return 1;
    rt_fatal("unexpected cfg_bool(%s)", name);
    return 0;
}
int cfg_int(const char *name) { (void)name; return 0; }
const char *cfg_get(const char *name) { (void)name; return NULL; }
void nvn_called(uint8_t *seen, const char *name) { (void)seen; (void)name; }
void nvn_mode_trace(unsigned kind, uint64_t cb, uint64_t handle, uint32_t value, uint64_t submit) {
    (void)kind; (void)cb; (void)handle; (void)value; (void)submit;
}
int hdr_trace_hit(const Cpu *c, const char *name) { (void)c; (void)name; return 0; }
void hdr_trace_dump(const char *name, const void *p) { (void)name; (void)p; }
uint64_t gfx_replayed_submits(void) { return __atomic_load_n(&g_replayed, __ATOMIC_ACQUIRE); }
const GfxBackend *gfx_backend(void) { rt_fatal("unexpected gfx_backend"); return NULL; }
uint64_t rt_call(Cpu *c, uint64_t fn, int n, ...) { (void)c; (void)fn; (void)n; abort(); }
void rt_log(const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    pthread_mutex_lock(&g_log_mu);
    if (!strncmp(buf, "copy-stats: ", 12)) {
        memcpy(g_last_stats, buf, sizeof buf);
    } else if (strlen(g_logs) + strlen(buf) + 2 < sizeof g_logs) {
        strcat(g_logs, buf);
        strcat(g_logs, "\n");
    }
    pthread_mutex_unlock(&g_log_mu);
}
void rt_fatal(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    abort();
}

// UBO list stubs so 3+ UBO bindings allocate a heap list tracked by ubo_live.
int nvn_ubo_lists_on(void) { return 1; }
int nvn_ubo_obj_on(void) { return 0; }
size_t nvn_ubo_list_build(nvn_range *r, size_t n) { (void)r; return n; }

// Real pthread_rwlock backing for PlatMutex.
static pthread_mutex_t g_mu_init = PTHREAD_MUTEX_INITIALIZER;
static pthread_rwlock_t *rw_of(PlatMutex *m) {
    pthread_rwlock_t *rw = __atomic_load_n(&m->p, __ATOMIC_ACQUIRE);
    if (!rw) {
        pthread_mutex_lock(&g_mu_init);
        rw = __atomic_load_n(&m->p, __ATOMIC_RELAXED);
        if (!rw) {
            rw = calloc(1, sizeof *rw);
            pthread_rwlock_init(rw, NULL);
            __atomic_store_n(&m->p, rw, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&g_mu_init);
    }
    return rw;
}
void plat_mutex_lock(PlatMutex *m) { pthread_rwlock_wrlock(rw_of(m)); }
void plat_mutex_unlock(PlatMutex *m) { pthread_rwlock_unlock(rw_of(m)); }
void plat_mutex_lock_shared(PlatMutex *m) { pthread_rwlock_rdlock(rw_of(m)); }
void plat_mutex_unlock_shared(PlatMutex *m) { pthread_rwlock_unlock(rw_of(m)); }

// Controlled page-state overrides for copy-mark tests.
typedef struct { uint64_t lo, hi; int state; } PageRule;
static pthread_mutex_t g_state_mu = PTHREAD_MUTEX_INITIALIZER;
static PageRule g_rules[64];
static int g_nrules;
static void set_page_rule(uint64_t lo, uint64_t hi, int state) {
    pthread_mutex_lock(&g_state_mu);
    for (int i = 0; i < g_nrules; i++) {
        if (g_rules[i].lo == lo && g_rules[i].hi == hi) {
            g_rules[i].state = state;
            pthread_mutex_unlock(&g_state_mu);
            return;
        }
    }
    assert(g_nrules < 64);
    g_rules[g_nrules++] = (PageRule){lo, hi, state};
    pthread_mutex_unlock(&g_state_mu);
}
static void clear_page_rules(void) {
    pthread_mutex_lock(&g_state_mu);
    g_nrules = 0;
    pthread_mutex_unlock(&g_state_mu);
}
void mem_hold_layout(void) {
    pthread_mutex_lock(&g_state_mu);
    g_hold_depth++;
}
void mem_release_layout(void) {
    assert(g_hold_depth > 0);
    g_hold_depth--;
    pthread_mutex_unlock(&g_state_mu);
}
int mem_page_state(uint64_t addr, uint64_t limit, uint64_t *end) {
    assert(g_hold_depth > 0);   // must always be queried under mem_hold_layout()
    if (end) *end = limit;
    for (int i = 0; i < g_nrules; i++) {
        if (addr >= g_rules[i].lo && addr < g_rules[i].hi) return g_rules[i].state;
    }
    return PLAT_PROT_RW;
}

static uint64_t stat_field(const char *name) {
    nvn_copy_stats_log(1);
    char pat[64];
    snprintf(pat, sizeof pat, "%s=", name);
    const char *p = strstr(g_last_stats, pat);
    if (!p) rt_fatal("missing field %s in %s", name, g_last_stats);
    return strtoull(p + strlen(pat), NULL, 10);
}

static uint64_t rec_with_ubos(NVNcommandBuffer *cb, int n_ubos) {
    CALL(nvnCommandBufferBeginRecording, UP(cb));
    for (int i = 0; i < n_ubos; i++) {
        CALL(nvnCommandBufferBindUniformBuffer, UP(cb), 0, i, 0x100000ull + (uint64_t)i * 0x1000ull, 0x100ull);
    }
    return CALL(nvnCommandBufferEndRecording, UP(cb));
}

static void pump_submits(int n) {
    uint64_t dummy = 0;
    for (int i = 0; i < n; i++) {
        nvn_submit_prepare(&dummy, 0);
        __atomic_add_fetch(&g_replayed, 1, __ATOMIC_RELEASE);
    }
}

static void test_overwrite_and_ubo_reclaim(void) {
    uint64_t base_mark = stat_field("drop_mark");
    uint64_t base_live = stat_field("live_n");
    uint64_t base_ubo = nvn_ubo_lists_live();

    static uint8_t ctl[64 * 128];
    memset(ctl, 0, sizeof ctl);
    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);

    uint64_t hs[128];
    for (int i = 0; i < 128; i++) hs[i] = rec_with_ubos(&cb, 3);
    CHECK(nvn_ubo_lists_live() == base_ubo + 128, "128 UBO heap lists allocated");

    // Intact marks must survive >1 full sweep pass.
    pump_submits(700);
    for (int i = 0; i < 128; i++) CHECK(nvn_handle_live(hs[i]), "intact mark survived sweep");

    // Overwrite first 64 marks (64 * 64 bytes = 4096 bytes).
    memset(ctl, 0xAB, 64 * 64);
    pump_submits(700);
    for (int i = 0; i < 64; i++) CHECK(!nvn_handle_live(hs[i]), "overwritten mark retired");
    for (int i = 64; i < 128; i++) CHECK(nvn_handle_live(hs[i]), "untouched mark kept");
    CHECK(stat_field("drop_mark") == base_mark + 64, "drop_mark incremented by 64");
    CHECK(nvn_ubo_lists_live() == base_ubo + 64, "64 UBO heap lists freed");

    // Cleanup remaining copies via AddControlMemory.
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    CHECK(nvn_ubo_lists_live() == base_ubo, "remaining UBO lists freed");
    CHECK(stat_field("live_n") == base_live, "live_n returned to baseline");
    CALL(nvnCommandBufferFinalize, UP(&cb));
}

static void test_twin_command_buffer_no_false_retire(void) {
    static uint8_t ctl[256];
    memset(ctl, 0, sizeof ctl);
    NVNcommandBuffer owner, twin;
    CALL(nvnCommandBufferInitialize, UP(&owner), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&owner), UP(ctl), sizeof ctl);
    uint64_t h1 = rec_with_ubos(&owner, 0);
    // Byte copy inherits owner's ctl and ctl_used without calling AddControlMemory.
    memcpy(&twin, &owner, sizeof twin);
    uint64_t h2 = rec_with_ubos(&twin, 0);
    uint64_t h3 = rec_with_ubos(&owner, 0);
    pump_submits(700);
    CHECK(nvn_handle_live(h1), "owner h1 live");
    CHECK(nvn_handle_live(h2), "twin h2 NOT falsely retired by owner h3 mark");
    CHECK(nvn_handle_live(h3), "owner h3 live");
    CALL(nvnCommandBufferAddControlMemory, UP(&owner), UP(ctl), sizeof ctl);
    CHECK(!nvn_handle_live(h1) && !nvn_handle_live(h2) && !nvn_handle_live(h3), "all 3 retired on AddControlMemory");
    CALL(nvnCommandBufferFinalize, UP(&owner));
}

static void test_slice_budget_ceiling(void) {
    uint64_t base_mark = stat_field("drop_mark");
    static uint8_t ctl[64 * 700];   // single 64 KiB page bucket holds 700 entries
    memset(ctl, 0, sizeof ctl);
    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    for (int i = 0; i < 700; i++) (void)rec_with_ubos(&cb, 0);
    memset(ctl, 0x77, sizeof ctl);
    pump_submits(1);
    uint64_t after_one = stat_field("drop_mark") - base_mark;
    CHECK(after_one > 0 && after_one <= 32, "single slice respects budget ceiling (does not drain 700-entry bucket)");
    pump_submits(1200);
    CHECK(stat_field("drop_mark") - base_mark == 700, "subsequent slices drain all 700 overwritten entries");
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    CALL(nvnCommandBufferFinalize, UP(&cb));
}

static void test_decommit_vs_guard_and_page_crossing(void) {
    clear_page_rules();
    uint64_t base_gone = stat_field("drop_gone");
    uint64_t base_mark = stat_field("drop_mark");

    // Allocate 4 contiguous 4 KiB pages.
    uint8_t *pages = mmap(NULL, 4 * 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(pages != MAP_FAILED);

    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);

    // Page 0: decommitted (PLAT_MEM_RESERVED) — real PROT_NONE ensures no read happens!
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(pages), 4096);
    uint64_t h_gone = rec_with_ubos(&cb, 0);

    // Page 1: guarded (PLAT_PROT_NONE) — must be kept conservatively without reading!
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(pages + 4096), 4096);
    uint64_t h_guard = rec_with_ubos(&cb, 0);

    // Pages 2..3: mark crosses boundary (starts at page2 + 4096 - 8 = 8 bytes before page3).
    uint8_t *cross_ctl = pages + 2 * 4096 + 4096 - 8;
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(cross_ctl), 64);
    uint64_t h_cross = rec_with_ubos(&cb, 0);

    // Protect pages 0 and 1 at OS level so any stray memcpy would SIGSEGV immediately.
    assert(mprotect(pages, 4096, PROT_NONE) == 0);
    assert(mprotect(pages + 4096, 4096, PROT_NONE) == 0);
    set_page_rule(UP(pages), UP(pages + 4096), PLAT_MEM_RESERVED);
    set_page_rule(UP(pages + 4096), UP(pages + 2 * 4096), PLAT_PROT_NONE);

    // Both pages 2 & 3 RW: crossing mark stays alive.
    pump_submits(700);
    CHECK(!nvn_handle_live(h_gone), "PLAT_MEM_RESERVED copy retired without faulting");
    CHECK(nvn_handle_live(h_guard), "PLAT_PROT_NONE copy kept conservatively");
    CHECK(nvn_handle_live(h_cross), "page-crossing intact copy kept");
    CHECK(stat_field("drop_gone") == base_gone + 1, "drop_gone == +1");
    CHECK(stat_field("drop_mark") == base_mark + 1, "drop_mark == +1");

    // Guard page 3: crossing mark stays alive without reading page 3.
    assert(mprotect(pages + 3 * 4096, 4096, PROT_NONE) == 0);
    set_page_rule(UP(pages + 3 * 4096), UP(pages + 4 * 4096), PLAT_PROT_NONE);
    pump_submits(700);
    CHECK(nvn_handle_live(h_cross), "crossing copy with guarded 2nd page kept");

    // Decommit page 3 (PLAT_MEM_FREE): crossing mark retired without reading page 3.
    set_page_rule(UP(pages + 3 * 4096), UP(pages + 4 * 4096), PLAT_MEM_FREE);
    pump_submits(700);
    CHECK(!nvn_handle_live(h_cross), "crossing copy with PLAT_MEM_FREE 2nd page retired");
    CHECK(stat_field("drop_gone") == base_gone + 2, "drop_gone == +2");

    // Restore permissions and clean up guarded copy.
    assert(mprotect(pages, 4 * 4096, PROT_READ | PROT_WRITE) == 0);
    clear_page_rules();
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(pages + 4096), 4096);
    CHECK(!nvn_handle_live(h_guard), "guarded copy retired on AddControlMemory");
    CALL(nvnCommandBufferFinalize, UP(&cb));
    munmap(pages, 4 * 4096);
}

static void test_ctl_overflow_guard(void) {
    static uint8_t ctl[128];   // room for exactly 2 recordings of 64 bytes
    memset(ctl, 0, sizeof ctl);
    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);

    uint64_t h0 = rec_with_ubos(&cb, 0);
    uint64_t h1 = rec_with_ubos(&cb, 0);
    uint64_t h2 = rec_with_ubos(&cb, 0);   // overflows ctl_size: must NOT overwrite ctl+0 mark!
    uint64_t h3 = rec_with_ubos(&cb, 0);

    pump_submits(700);
    CHECK(nvn_handle_live(h0), "h0 mark untouched by overflow recording h2");
    CHECK(nvn_handle_live(h1), "h1 mark untouched by overflow recording h3");
    CHECK(nvn_handle_live(h2), "h2 (unmarked) kept alive");
    CHECK(nvn_handle_live(h3), "h3 (unmarked) kept alive");

    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    CHECK(!nvn_handle_live(h0) && !nvn_handle_live(h1) && !nvn_handle_live(h2) && !nvn_handle_live(h3),
          "all 4 retired on AddControlMemory");
    CALL(nvnCommandBufferFinalize, UP(&cb));
}

static void test_call_ref_zombie_safety(void) {
    uint64_t base_ubo = nvn_ubo_lists_live();
    static uint8_t ctl_child[256], ctl_parent[256];
    memset(ctl_child, 0, sizeof ctl_child);
    memset(ctl_parent, 0, sizeof ctl_parent);
    NVNcommandBuffer cb_c, cb_p;
    CALL(nvnCommandBufferInitialize, UP(&cb_c), 0);
    CALL(nvnCommandBufferInitialize, UP(&cb_p), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb_c), UP(ctl_child), sizeof ctl_child);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb_p), UP(ctl_parent), sizeof ctl_parent);

    uint64_t child = rec_with_ubos(&cb_c, 3);
    CALL(nvnCommandBufferBeginRecording, UP(&cb_p));
    CALL(nvnCommandBufferCallCommands, UP(&cb_p), 1, UP(&child));
    uint64_t parent = CALL(nvnCommandBufferEndRecording, UP(&cb_p));
    CHECK(nvn_copy_refs(child) == 1, "child refcount == 1");

    // Overwrite child's control memory: sweep moves child to zombies (must NOT free while parent names it!).
    memset(ctl_child, 0xCC, 64);
    pump_submits(700);
    CHECK(!nvn_handle_live(child), "child removed from live map");
    CHECK(nvn_copy_refs(child) == 1, "child still alive as zombie with refs == 1");
    CHECK(nvn_copy_zombies() >= 1, "zombies >= 1");
    CHECK(nvn_handle_live(parent), "parent still live");

    // Retire parent and sweep zombies: both parent and child freed cleanly (including UBO lists).
    memset(ctl_parent, 0xDD, 64);
    pump_submits(1400);
    CHECK(!nvn_handle_live(parent), "parent retired");
    CHECK(nvn_copy_zombies() == 0, "zombie cascade freed child and parent");
    CHECK(nvn_ubo_lists_live() == base_ubo, "child and parent UBO lists freed");

    CALL(nvnCommandBufferFinalize, UP(&cb_c));
    CALL(nvnCommandBufferFinalize, UP(&cb_p));
}

static void test_cmd_pages_noctl(void) {
    uint64_t base_noctl = stat_field("noctl");
    uint64_t base_dcmd = stat_field("drop_cmd");

    static uint8_t mem[8192];
    pool_t pool = {0};
    pool.mem = mem;
    pool.size = sizeof mem;

    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);
    CALL(nvnCommandBufferAddCommandMemory, UP(&cb), UP(&pool), 0, 4096);
    uint64_t h1 = rec_with_ubos(&cb, 3);
    CHECK(nvn_handle_live(h1), "noctl handle live");
    CHECK(stat_field("noctl") == base_noctl + 1, "noctl incremented");

    // Different range does not retire h1.
    CALL(nvnCommandBufferAddCommandMemory, UP(&cb), UP(&pool), 4096, 4096);
    CHECK(nvn_handle_live(h1), "unrelated AddCommandMemory kept h1");

    // Adding original range retires h1 via cmd_pages.
    CALL(nvnCommandBufferAddCommandMemory, UP(&cb), UP(&pool), 0, 4096);
    CHECK(!nvn_handle_live(h1), "cmd_pages retired h1");
    CHECK(stat_field("drop_cmd") == base_dcmd + 1, "drop_cmd incremented");

    CALL(nvnCommandBufferFinalize, UP(&cb));
}

static void test_kill_switch_off(void) {
    static uint8_t ctl[256];
    memset(ctl, 0, sizeof ctl);
    NVNcommandBuffer cb;
    CALL(nvnCommandBufferInitialize, UP(&cb), 0);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    uint64_t h = rec_with_ubos(&cb, 0);
    memset(ctl, 0xEE, 64);
    pump_submits(700);
    CHECK(nvn_handle_live(h), "with DKB_COPY_MARKS=0 overwrite does NOT retire copy");
    CHECK(stat_field("drop_mark") == 0, "drop_mark remains 0");
    // B1: DKB_COPY_MARKS=0 must also disable cmd_pages retirement on AddCommandMemory.
    static uint8_t mem[4096];
    pool_t pool = {0};
    pool.mem = mem;
    pool.size = sizeof mem;
    NVNcommandBuffer cb_noctl;
    CALL(nvnCommandBufferInitialize, UP(&cb_noctl), 0);
    CALL(nvnCommandBufferAddCommandMemory, UP(&cb_noctl), UP(&pool), 0, sizeof mem);
    uint64_t h_noctl = rec_with_ubos(&cb_noctl, 0);
    CALL(nvnCommandBufferAddCommandMemory, UP(&cb_noctl), UP(&pool), 0, sizeof mem);
    CHECK(nvn_handle_live(h_noctl), "with DKB_COPY_MARKS=0 cmd_pages does NOT retire noctl copy");
    CHECK(stat_field("drop_cmd") == 0, "drop_cmd remains 0");
    CALL(nvnCommandBufferFinalize, UP(&cb_noctl));
    CALL(nvnCommandBufferAddControlMemory, UP(&cb), UP(ctl), sizeof ctl);
    CHECK(!nvn_handle_live(h), "AddControlMemory still retires copy");
    CALL(nvnCommandBufferFinalize, UP(&cb));
}

static void *mt_worker(void *arg) {
    int id = (int)(intptr_t)arg;
    uint8_t *ctl = calloc(64, 64);
    assert(ctl);
    NVNcommandBuffer cb_c, cb_p;
    CALL(nvnCommandBufferInitialize, UP(&cb_c), 0);
    CALL(nvnCommandBufferInitialize, UP(&cb_p), 0);
    for (int iter = 0; iter < 150; iter++) {
        CALL(nvnCommandBufferAddControlMemory, UP(&cb_c), UP(ctl), 64 * 32);
        CALL(nvnCommandBufferAddControlMemory, UP(&cb_p), UP(ctl + 64 * 32), 64 * 32);
        uint64_t c = rec_with_ubos(&cb_c, 3);
        CALL(nvnCommandBufferBeginRecording, UP(&cb_p));
        CALL(nvnCommandBufferCallCommands, UP(&cb_p), 1, UP(&c));
        uint64_t p = CALL(nvnCommandBufferEndRecording, UP(&cb_p));
        uint64_t out = 0;
        nvn_submit_prepare_async(&p, &out, 1);
        if ((iter + id) % 3 == 0) memset(ctl, 0x5A, 64);
        if ((iter + id) % 5 == 0) memset(ctl + 64 * 32, 0x5B, 64);
        if (iter % 4 == 0) __atomic_add_fetch(&g_replayed, 1, __ATOMIC_RELEASE);
    }
    CALL(nvnCommandBufferAddControlMemory, UP(&cb_c), UP(ctl), 64 * 32);
    CALL(nvnCommandBufferAddControlMemory, UP(&cb_p), UP(ctl + 64 * 32), 64 * 32);
    CALL(nvnCommandBufferFinalize, UP(&cb_c));
    CALL(nvnCommandBufferFinalize, UP(&cb_p));
    free(ctl);
    return NULL;
}

static void test_mt_stress(void) {
    uint64_t base_ubo = nvn_ubo_lists_live();
    pthread_t th[4];
    for (int i = 0; i < 4; i++) assert(pthread_create(&th[i], NULL, mt_worker, (void *)(intptr_t)i) == 0);
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    __atomic_add_fetch(&g_replayed, 1000, __ATOMIC_RELEASE);
    pump_submits(700);
    CHECK(nvn_copy_zombies() == 0, "MT stress leaves 0 zombies");
    CHECK(nvn_ubo_lists_live() == base_ubo, "MT stress leaks 0 UBO lists");
}

int main(void) {
    const char *cm = getenv("TEST_COPY_MARKS");
    if (cm && atoi(cm) == 0) {
        test_kill_switch_off();
    } else {
        test_overwrite_and_ubo_reclaim();
        test_twin_command_buffer_no_false_retire();
        test_slice_budget_ceiling();
        test_decommit_vs_guard_and_page_crossing();
        test_ctl_overflow_guard();
        test_call_ref_zombie_safety();
        test_cmd_pages_noctl();
        test_mt_stress();
    }
    // Verify 511-byte contract on live line.
    nvn_copy_stats_log(UINT64_MAX);
    CHECK(strlen(g_last_stats) < 511, "copy-stats line < 511 bytes");
    if (failures) {
        fprintf(stderr, "%d/%d checks failed\n", failures, checks);
        return 1;
    }
    return 0;
}
"""


def _cc() -> str:
    cc = shutil.which("clang") or shutil.which("cc")
    if not cc:
        raise SkipTest("Needs a host C compiler")
    return cc


def _build_harness(tmp_path: Path, name: str) -> Path:
    src = tmp_path / f"{name}.c"
    exe = tmp_path / name
    src.write_text(HARNESS_C)
    proc = subprocess.run(
        [
            _cc(),
            "-std=gnu11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-pthread",
            f"-I{RUNTIME}",
            str(src),
            str(NVN_CMD_C),
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode:
        raise AssertionError(f"{name} failed to compile:\n{proc.stderr[-3000:]}")
    return exe


@pytest.mark.parametrize("shards", ["1", "0"])
def test_copy_marks_and_cmd_pages(tmp_path: Path, shards: str) -> None:
    exe = _build_harness(tmp_path, f"copy_marks_s{shards}")
    env = dict(os.environ, TEST_COPY_MARKS="1", TEST_COPY_SHARDS=shards, DKB_CMD_TRACK_FAST="1")
    run = subprocess.run([exe], env=env, timeout=30, capture_output=True, text=True)
    assert run.returncode == 0, f"shards={shards} failed:\n{run.stdout}{run.stderr}"


def test_copy_marks_kill_switch_off(tmp_path: Path) -> None:
    exe = _build_harness(tmp_path, "copy_marks_off")
    env = dict(os.environ, TEST_COPY_MARKS="0", TEST_COPY_SHARDS="1", DKB_CMD_TRACK_FAST="1")
    run = subprocess.run([exe], env=env, timeout=30, capture_output=True, text=True)
    assert run.returncode == 0, f"kill switch failed:\n{run.stdout}{run.stderr}"


def test_nvn_api_cmd_emutls_count(tmp_path: Path) -> None:
    obj = tmp_path / "nvn_api_cmd_emutls.o"
    proc = subprocess.run(
        [
            _cc(),
            "-std=gnu11",
            "-O2",
            "-DDKB_PS5=1",
            "-femulated-tls",
            f"-I{RUNTIME}",
            "-c",
            str(NVN_CMD_C),
            "-o",
            str(obj),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"emutls compile failed:\n{proc.stderr[-3000:]}"
    objdump = shutil.which("llvm-objdump") or shutil.which("objdump")
    if not objdump:
        raise SkipTest("Needs llvm-objdump or objdump")
    out = subprocess.check_output([objdump, "-r", str(obj)], text=True, errors="replace")
    calls = sum(1 for line in out.splitlines() if "__emutls_get_address" in line)
    # One struct and one lookup helper; it was 29 call sites with a variable each.
    assert 1 <= calls <= 8, f"expected 1..8 __emutls_get_address relocations, got {calls}"


def test_wiring_in_cfg_and_memory() -> None:
    cfg = CFG_C.read_text()
    assert '"COPY_MARKS"' in cfg
    assert '{"COPY_MARKS", "performance"}' in cfg
    h = HOST_H.read_text()
    assert "void mem_hold_layout(void);" in h
    assert "void mem_release_layout(void);" in h
    assert "int mem_page_state(uint64_t addr, uint64_t limit, uint64_t *end);" in h
    m = MEMORY_C.read_text()
    assert "void mem_hold_layout(void) { frz_lock_take(); }" in m
    assert "void mem_release_layout(void) { plat_mutex_unlock(&frz_lock); }" in m
    assert "int mem_page_state(uint64_t addr, uint64_t limit, uint64_t *end) { return plat_mem_state(addr, limit, end); }" in m
