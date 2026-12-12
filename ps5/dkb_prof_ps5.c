/*
 * dkb-ps5-recomp — Low-overhead SIGUSR1 CPU sampling profiler for PS5.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Activated only when <data_root>/prof.flag exists at boot or DKB_PROFILE is set.
 * Writes text profiles compatible with third_party/dkb-pc-recomp/tools/prof_report.py
 * to <data_root>/logs/prof-<seq>.txt (or DKB_PROFILE if given).
 */
#include "dkb_plat_ps5.h"
#include "platform/platform.h"

#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <ucontext.h>
#include <unistd.h>

extern const char *cfg_get(const char *name) __attribute__((weak));
extern void rt_log(const char *fmt, ...) __attribute__((weak, format(printf, 1, 2)));

#define PROF_PERIOD_US 1000u
#define PROF_MAX_THREADS 128
#define PROF_RING_CAP 2048u /* power of 2 */
#define PROF_SLOTS (1u << 16)
#define PROF_TOP 4000u
#define PROF_MAX_MODS 64
#define PROF_AUTOSAVE_TICKS 30000u /* ~30 s at 1 ms period */

typedef struct ProfSlot {
    pthread_t pt;
    uint32_t tid;
    int active;
    volatile uint32_t wr;
    uint32_t rd;
    uint64_t samples;
    uint64_t in_exe;
    uint64_t ring[PROF_RING_CAP];
} ProfSlot;

typedef struct {
    uint64_t rip;
    uint64_t n;
} ProfRipCount;

typedef struct {
    uintptr_t base;
    uintptr_t end;
    char name[128];
} ProfMod;

static pthread_mutex_t g_prof_mu = PTHREAD_MUTEX_INITIALIZER;
static ProfSlot g_slots[PROF_MAX_THREADS];
static _Thread_local ProfSlot *tl_prof_slot = NULL;

static ProfRipCount g_table[PROF_SLOTS];
static ProfMod g_mods[PROF_MAX_MODS];
static int g_n_mods = 0;

static volatile int g_prof_on = 0;
static volatile int g_prof_stop = 0;
static volatile int g_prof_written = 0;
static volatile uint32_t g_sampler_tid = 0u;
static pthread_t g_sampler_thread;
static int g_sampler_started = 0;

static uintptr_t g_exe_base = 0u;
static uint64_t g_total_samples = 0ULL;
static uint64_t g_dropped_rips = 0ULL;
static uint64_t g_ring_overruns = 0ULL;
static char g_out_path[512] = "";
static int g_out_is_auto = 0;
static uint32_t g_dump_seq = 0u;

static uintptr_t uctx_rip(const ucontext_t *uc) {
    if (!uc) {
        return 0u;
    }
#if defined(__linux__)
    return (uintptr_t)uc->uc_mcontext.gregs[REG_RIP];
#else
    return (uintptr_t)uc->uc_mcontext.mc_rip;
#endif
}

static void prof_sig_handler(int sig, siginfo_t *si, void *uctx) {
    (void)sig;
    (void)si;
    ProfSlot *slot = tl_prof_slot;
    if (!slot) {
        return;
    }
    uintptr_t rip = uctx_rip((const ucontext_t *)uctx);
    if (!rip) {
        return;
    }
    uint32_t wr = __atomic_load_n(&slot->wr, __ATOMIC_RELAXED);
    uint32_t rd = __atomic_load_n(&slot->rd, __ATOMIC_ACQUIRE);
    if (wr - rd >= PROF_RING_CAP) {
        __atomic_fetch_add(&g_ring_overruns, 1ULL, __ATOMIC_RELAXED);
        return;
    }
    slot->ring[wr & (PROF_RING_CAP - 1u)] = (uint64_t)rip;
    __atomic_store_n(&slot->wr, wr + 1u, __ATOMIC_RELEASE);
}

void dkb_prof_register_thread(pthread_t pt, uint32_t tid) {
    if (!__atomic_load_n(&g_prof_on, __ATOMIC_ACQUIRE) || tid == 0u) {
        return;
    }
    if (tl_prof_slot != NULL && tl_prof_slot->active && tl_prof_slot->tid == tid) {
        return;
    }
    pthread_mutex_lock(&g_prof_mu);
    ProfSlot *chosen = NULL;
    for (int i = 0; i < PROF_MAX_THREADS; ++i) {
        if (g_slots[i].active && g_slots[i].tid == tid) {
            chosen = &g_slots[i];
            chosen->pt = pt;
            break;
        }
        if (!g_slots[i].active && chosen == NULL) {
            chosen = &g_slots[i];
        }
    }
    if (chosen != NULL && !chosen->active) {
        memset(chosen, 0, sizeof(*chosen));
        chosen->pt = pt;
        chosen->tid = tid;
        chosen->active = 1;
    }
    pthread_mutex_unlock(&g_prof_mu);
    if (chosen != NULL) {
        tl_prof_slot = chosen;
    }
}

void dkb_prof_unregister_thread(uint32_t tid) {
    if (tid == 0u) {
        return;
    }
    tl_prof_slot = NULL;
    pthread_mutex_lock(&g_prof_mu);
    for (int i = 0; i < PROF_MAX_THREADS; ++i) {
        if (g_slots[i].active && g_slots[i].tid == tid) {
            g_slots[i].active = 0;
            break;
        }
    }
    pthread_mutex_unlock(&g_prof_mu);
}

static void record_mod_for_rip(uint64_t rip) {
    char mname[128];
    uintptr_t mbase = 0u;
    if (!plat_module_of((uintptr_t)rip, mname, sizeof(mname), &mbase) || mbase == 0u) {
        return;
    }
    for (int i = 0; i < g_n_mods; ++i) {
        if (g_mods[i].base == mbase) {
            if ((uintptr_t)rip + 0x1000u > g_mods[i].end) {
                g_mods[i].end = (uintptr_t)rip + 0x1000u;
            }
            return;
        }
    }
    if (g_n_mods < PROF_MAX_MODS) {
        ProfMod *m = &g_mods[g_n_mods++];
        m->base = mbase;
        m->end = (uintptr_t)rip + 0x1000u;
        snprintf(m->name, sizeof(m->name), "%s", mname[0] ? mname : "unknown");
    }
}

static void count_rip(uint64_t rip, ProfSlot *slot) {
    g_total_samples++;
    slot->samples++;

    uintptr_t mbase = 0u;
    if (g_exe_base != 0u && plat_module_of((uintptr_t)rip, NULL, 0, &mbase) && mbase == g_exe_base) {
        slot->in_exe++;
    }

    uint32_t idx = (uint32_t)((rip * 0x9E3779B97F4A7C15ULL) >> 48);
    for (uint32_t k = 0; k < 64u; ++k, idx = (idx + 1u) & (PROF_SLOTS - 1u)) {
        if (g_table[idx].rip == rip || g_table[idx].rip == 0ULL) {
            g_table[idx].rip = rip;
            g_table[idx].n++;
            return;
        }
    }
    g_dropped_rips++;
}

static void drain_rings_locked(void) {
    for (int i = 0; i < PROF_MAX_THREADS; ++i) {
        ProfSlot *slot = &g_slots[i];
        if (!slot->active && slot->rd == __atomic_load_n(&slot->wr, __ATOMIC_ACQUIRE)) {
            continue;
        }
        uint32_t wr = __atomic_load_n(&slot->wr, __ATOMIC_ACQUIRE);
        uint32_t rd = slot->rd;
        while (rd != wr) {
            uint64_t rip = slot->ring[rd & (PROF_RING_CAP - 1u)];
            count_rip(rip, slot);
            rd++;
        }
        __atomic_store_n(&slot->rd, rd, __ATOMIC_RELEASE);
    }
}

static int cmp_rip_desc(const void *a, const void *b) {
    const ProfRipCount *ra = (const ProfRipCount *)a;
    const ProfRipCount *rb = (const ProfRipCount *)b;
    if (rb->n > ra->n) return 1;
    if (rb->n < ra->n) return -1;
    return 0;
}

static void write_snapshot_locked(int final_write) {
    if (g_total_samples == 0ULL) {
        return;
    }

    size_t n_rips = 0;
    for (uint32_t i = 0; i < PROF_SLOTS; ++i) {
        if (g_table[i].rip != 0ULL && g_table[i].n > 0ULL) {
            n_rips++;
        }
    }
    ProfRipCount *sorted = (ProfRipCount *)malloc((n_rips ? n_rips : 1u) * sizeof(*sorted));
    if (!sorted) {
        return;
    }
    size_t j = 0;
    for (uint32_t i = 0; i < PROF_SLOTS; ++i) {
        if (g_table[i].rip != 0ULL && g_table[i].n > 0ULL) {
            sorted[j++] = g_table[i];
        }
    }
    qsort(sorted, n_rips, sizeof(*sorted), cmp_rip_desc);

    size_t top_n = (n_rips < PROF_TOP) ? n_rips : PROF_TOP;
    for (size_t i = 0; i < top_n; ++i) {
        record_mod_for_rip(sorted[i].rip);
    }

    char path[560];
    if (g_out_is_auto) {
        g_dump_seq++;
        snprintf(path, sizeof(path), "%s/prof-%u.txt", g_out_path, (unsigned)g_dump_seq);
    } else {
        snprintf(path, sizeof(path), "%s", g_out_path);
    }
    char tmp[600];
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);

    FILE *fp = fopen(tmp, "wb");
    if (!fp) {
        free(sorted);
        return;
    }

    fprintf(fp, "dkb-prof 1\n");
    fprintf(fp, "base 0x%llx\n", (unsigned long long)g_exe_base);
    fprintf(fp, "period_us %u\n", PROF_PERIOD_US);
    fprintf(fp, "samples %llu\n", (unsigned long long)g_total_samples);

    for (int i = 0; i < PROF_MAX_THREADS; ++i) {
        if (g_slots[i].samples > 0ULL) {
            fprintf(
                fp,
                "thread %u %llu %llu\n",
                g_slots[i].tid,
                (unsigned long long)g_slots[i].samples,
                (unsigned long long)g_slots[i].in_exe
            );
        }
    }
    for (int i = 0; i < g_n_mods; ++i) {
        uintptr_t sz = (g_mods[i].end > g_mods[i].base) ? (g_mods[i].end - g_mods[i].base) : 0x1000u;
        fprintf(
            fp,
            "module 0x%llx 0x%llx %s\n",
            (unsigned long long)g_mods[i].base,
            (unsigned long long)sz,
            g_mods[i].name
        );
    }
    for (size_t i = 0; i < top_n; ++i) {
        fprintf(fp, "rip 0x%llx %llu\n", (unsigned long long)sorted[i].rip, (unsigned long long)sorted[i].n);
    }
    fclose(fp);
    free(sorted);

    if (rename(tmp, path) == 0 && rt_log != NULL && final_write) {
        rt_log(
            "prof: wrote %llu samples (%llu dropped, %llu ring overruns) to %s",
            (unsigned long long)g_total_samples,
            (unsigned long long)g_dropped_rips,
            (unsigned long long)g_ring_overruns,
            path
        );
    }
}

static void *prof_sampler_main(void *arg) {
    (void)arg;
    uint32_t my_tid = plat_thread_id();
    __atomic_store_n(&g_sampler_tid, my_tid, __ATOMIC_RELEASE);

    struct timespec ts;
    ts.tv_sec = 0;
    ts.tv_nsec = (long)PROF_PERIOD_US * 1000L;

    uint32_t ticks = 0u;
    while (!__atomic_load_n(&g_prof_stop, __ATOMIC_ACQUIRE)) {
        (void)nanosleep(&ts, NULL);
        if (__atomic_load_n(&g_prof_stop, __ATOMIC_ACQUIRE)) {
            break;
        }

        pthread_t pts[PROF_MAX_THREADS];
        int n_pt = 0;

        pthread_mutex_lock(&g_prof_mu);
        drain_rings_locked();
        ticks++;
        if (ticks >= PROF_AUTOSAVE_TICKS) {
            ticks = 0u;
            write_snapshot_locked(0);
        }
        for (int i = 0; i < PROF_MAX_THREADS; ++i) {
            if (g_slots[i].active && g_slots[i].tid != my_tid) {
                pts[n_pt++] = g_slots[i].pt;
            }
        }
        pthread_mutex_unlock(&g_prof_mu);

        for (int i = 0; i < n_pt; ++i) {
            (void)pthread_kill(pts[i], SIGUSR1);
        }
    }
    return NULL;
}

int prof_sampler_start(void) {
    if (__atomic_load_n(&g_prof_on, __ATOMIC_ACQUIRE)) {
        return 1;
    }

    const char *root = dkb_ps5_data_root();
    char flag_path[384];
    snprintf(flag_path, sizeof(flag_path), "%s/prof.flag", root);
    struct stat st;
    int has_flag = (stat(flag_path, &st) == 0);

    const char *prof_cfg = (cfg_get != NULL) ? cfg_get("DKB_PROFILE") : NULL;
    if (prof_cfg == NULL || *prof_cfg == '\0') {
        prof_cfg = getenv("DKB_PROFILE");
    }
    if (!has_flag && (prof_cfg == NULL || *prof_cfg == '\0')) {
        return 0;
    }

    if (prof_cfg != NULL && *prof_cfg != '\0') {
        snprintf(g_out_path, sizeof(g_out_path), "%s", prof_cfg);
        g_out_is_auto = 0;
    } else {
        snprintf(g_out_path, sizeof(g_out_path), "%s/logs", root);
        (void)plat_fs_mkdir(g_out_path);
        g_out_is_auto = 1;
    }

    g_exe_base = plat_exe_base();
    if (g_exe_base != 0u) {
        g_mods[0].base = g_exe_base;
        g_mods[0].end = g_exe_base + 0x1000u;
        snprintf(g_mods[0].name, sizeof(g_mods[0].name), "eboot.bin");
        g_n_mods = 1;
    }

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = prof_sig_handler;
    sa.sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    if (sigaction(SIGUSR1, &sa, NULL) != 0) {
        return 0;
    }

    __atomic_store_n(&g_prof_stop, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_prof_written, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&g_prof_on, 1, __ATOMIC_RELEASE);

    dkb_prof_register_thread(pthread_self(), plat_thread_id());

    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, (size_t)DKB_PS5_MIN_STACK_B);
    int rc = pthread_create(&g_sampler_thread, &attr, prof_sampler_main, NULL);
    pthread_attr_destroy(&attr);
    if (rc != 0) {
        __atomic_store_n(&g_prof_on, 0, __ATOMIC_RELEASE);
        return 0;
    }
    g_sampler_started = 1;
    if (rt_log != NULL) {
        rt_log("prof: PS5 SIGUSR1 sampler started (period %u us, out=%s)", PROF_PERIOD_US, g_out_path);
    }
    return 1;
}

void prof_sampler_frame(uint64_t frame, uint64_t now, uint64_t d) {
    (void)frame;
    (void)now;
    (void)d;
    if (!__atomic_load_n(&g_prof_on, __ATOMIC_ACQUIRE)) {
        return;
    }
    if (tl_prof_slot == NULL) {
        dkb_prof_register_thread(pthread_self(), plat_thread_id());
    }
}

void prof_sampler_write(void) {
    if (!__atomic_load_n(&g_prof_on, __ATOMIC_ACQUIRE)) {
        return;
    }
    int expected = 0;
    if (!__atomic_compare_exchange_n(&g_prof_written, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return;
    }
    __atomic_store_n(&g_prof_stop, 1, __ATOMIC_RELEASE);
    if (g_sampler_started) {
        (void)pthread_join(g_sampler_thread, NULL);
        g_sampler_started = 0;
    }
    pthread_mutex_lock(&g_prof_mu);
    drain_rings_locked();
    write_snapshot_locked(1);
    pthread_mutex_unlock(&g_prof_mu);
}
