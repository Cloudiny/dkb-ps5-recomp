"""ps5/dkb_platform_ps5.c: thread stacks in direct memory, their fallback to flexible memory, and the thread that frees them."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PS5_DIR = ROOT / "ps5"
RUNTIME = ROOT / "third_party" / "dkb-pc-recomp" / "runtime"
STUB_INC = ROOT / "tests" / "stub_inc"


def _compiler() -> str:
    cc = shutil.which("clang") or shutil.which("cc")
    if not cc:
        pytest.skip("no host C compiler available")
    return cc


def _compile(tmp_path: Path, src_code: str, name: str, extra_sources: list[Path] | None = None,
             extra_flags: list[str] | None = None) -> Path:
    src = tmp_path / f"{name}.c"
    exe = tmp_path / name
    src.write_text(src_code, encoding="utf-8")
    cmd = [
        _compiler(),
        "-O2",
        "-Wall",
        "-Wextra",
        "-Wno-unused-function",
        str(src),
        *(str(p) for p in (extra_sources or [])),
        *(extra_flags or []),
        "-lpthread",
        "-lm",
        "-ldl",
        "-o",
        str(exe),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"compile failed ({name}):\n{res.stderr}"
    return exe


def without_thread_policy(block: str) -> str:
    """The thread block with ps5_apply_tier2_thread_policy (affinity and priority by thread name) emptied: it calls the
    console's topology and scheduling functions, and nothing here tests it."""
    head = "static void ps5_apply_tier2_thread_policy(const char *name) {\n"
    start = block.index(head) + len(head)
    return block[:start] + "    (void)name;\n" + block[block.index("\n}\n", start) + 1:]


def _extract_thread_block() -> str:
    plat_text = (PS5_DIR / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    start = plat_text.index("struct PlatThread {")
    end = plat_text.index("uint64_t plat_thread_affinity(", start)
    return without_thread_policy(plat_text[start:end])


def _make_dmem_harness(main_body: str) -> str:
    thread_block = _extract_thread_block()
    return r"""
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

typedef void (*PlatThreadFn)(void *);
typedef struct PlatThread PlatThread;

/* Exact PS5 SDK ABI constants (ps5platform/kernel.h & ps5/dkb_plat_ps5.h). */
#define DKB_PS5_DIRECT_UNIT 0x10000u
#define DKB_PS5_GUEST_VA_LIMIT (1ULL << 39)
#define DKB_PS5_HOST_VA_LIMIT (1ULL << 40)
#define DKB_PS5_DSTACK_SLOT_STRIDE (8u << 20)
#define DKB_PS5_DSTACK_MAX_SLOTS 256u
#define DKB_PS5_HOST_STACK_B (2u << 20)
#define DKB_PS5_GUEST_STACK_B (4u << 20)
#define DKB_PS5_MIN_STACK_B (256u << 10)
#define DKB_PS5_MEM_FLOOR_MB 220u
#define PS5_KERNEL_DIRECT_TYPE_CPU 12
#define PS5_KERNEL_PROT_CPU_READ 0x1
#define PS5_KERNEL_PROT_CPU_WRITE 0x2
#define PS5_KERNEL_MAP_FIXED 0x10

typedef struct DkbPs5Arena {
    uint64_t dmem_total_bytes;
    uint64_t dmem_free_bytes;
    uint64_t dmem_largest_bytes;
    uint64_t fmem_free_bytes;
    uint32_t free_ranges;
    uint32_t floor_mb;
    int floor_ok;
} DkbPs5Arena;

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

static pthread_mutex_t g_sim_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_sim_fail_mprotect = 0;
static int g_sim_fail_munmap = 0;
static int g_sim_fail_release = 0;
static int g_sim_fail_arena_query = 0;
static int g_sim_post_alloc_drop_below_floor = 0;
static int g_sim_fail_create_dmem = 0;
static int g_sim_fail_create_reaper = 0;
static int g_sim_fail_setguardsize = 0;
static int g_sim_fail_join_once = 0;
static int g_sim_fail_timedjoin_etimedout = 0;
static int g_sim_fail_timedjoin_esrch = 0;
static int g_sim_fail_clock = 0;
static uint64_t g_sim_dmem_free = 2048ULL << 20;
static int64_t g_sim_phys_cursor = 0x1000000LL;
static int g_sim_active_dmem = 0;
static int g_sim_active_maps = 0;
static char g_sim_klog_buf[8192];
static size_t g_sim_klog_len = 0;

static int g_sim_etimedout_hits = 0;

typedef struct SimMap {
    void *va;
    size_t sz;
    int64_t phys;
    int guard_none;
    int in_use;
} SimMap;
static SimMap g_sim_maps[512];

static int sim_find_map_locked(void *va) {
    for (int i = 0; i < 512; ++i) {
        if (g_sim_maps[i].in_use && g_sim_maps[i].va == va) return i;
    }
    return -1;
}

static void dkb_ps5_init_platform(void) {}
static void dkb_ps5_klog(const char *msg) {
    pthread_mutex_lock(&g_sim_mu);
    if (msg) {
        size_t n = strlen(msg);
        if (g_sim_klog_len + n < sizeof(g_sim_klog_buf) - 1) {
            memcpy(g_sim_klog_buf + g_sim_klog_len, msg, n);
            g_sim_klog_len += n;
            g_sim_klog_buf[g_sim_klog_len] = '\0';
        }
    }
    pthread_mutex_unlock(&g_sim_mu);
}
static int pthread_set_name_np(pthread_t pt, const char *name) { (void)pt; (void)name; return 0; }
static int32_t sceKernelUsleep(uint32_t us) { usleep(us); return 0; }

static int dkb_mem_query_arena(DkbPs5Arena *out) {
    pthread_mutex_lock(&g_sim_mu);
    int fail = g_sim_fail_arena_query;
    uint64_t free_b = g_sim_dmem_free;
    pthread_mutex_unlock(&g_sim_mu);
    if (fail) return 0;
    memset(out, 0, sizeof(*out));
    out->dmem_total_bytes = 12016ULL << 20;
    out->dmem_free_bytes = free_b;
    out->floor_mb = DKB_PS5_MEM_FLOOR_MB;
    out->floor_ok = (free_b >= ((uint64_t)DKB_PS5_MEM_FLOOR_MB << 20)) ? 1 : 0;
    return 1;
}

static int64_t sceKernelGetDirectMemorySize(void) { return (int64_t)(12016ULL << 20); }

static int32_t sceKernelAllocateDirectMemory(int64_t s, int64_t e, size_t len, size_t align, int type, int64_t *phys) {
    assert(s == 0 && e > 0);
    assert(align == DKB_PS5_DIRECT_UNIT);
    assert(type == PS5_KERNEL_DIRECT_TYPE_CPU);
    assert((len & (DKB_PS5_DIRECT_UNIT - 1u)) == 0u);
    pthread_mutex_lock(&g_sim_mu);
    *phys = g_sim_phys_cursor;
    g_sim_phys_cursor += (int64_t)len;
    g_sim_active_dmem++;
    if (g_sim_dmem_free >= len) g_sim_dmem_free -= len;
    if (g_sim_post_alloc_drop_below_floor) {
        g_sim_dmem_free = ((uint64_t)DKB_PS5_MEM_FLOOR_MB << 20) - (1ULL << 20);
    }
    pthread_mutex_unlock(&g_sim_mu);
    return 0;
}

static int32_t sceKernelReleaseDirectMemory(int64_t phys, size_t len) {
    (void)phys;
    pthread_mutex_lock(&g_sim_mu);
    if (g_sim_fail_release) {
        pthread_mutex_unlock(&g_sim_mu);
        return -1;
    }
    g_sim_active_dmem--;
    g_sim_dmem_free += len;
    pthread_mutex_unlock(&g_sim_mu);
    return 0;
}

/* Realistic PS5 VA contract:
 *  - Hints >= 2^40 (1 TiB) are refused (PS5 grants nothing >= 1 TiB).
 *  - Hints in [2^39, 2^40) are honored via Linux mmap(PROT_NONE, MAP_NORESERVE) at exact address. */
static int32_t sceKernelReserveVirtualRange(void **addr, size_t len, int flags, size_t align) {
    (void)flags;
    assert(addr != NULL);
    assert(align == DKB_PS5_DIRECT_UNIT);
    uint64_t hint = (uint64_t)(uintptr_t)(*addr);
    if (hint >= DKB_PS5_HOST_VA_LIMIT || hint + len > DKB_PS5_HOST_VA_LIMIT) {
        return -1;
    }
    void *p = mmap((void *)(uintptr_t)hint, len, PROT_NONE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (p == MAP_FAILED) return -1;
    if ((uint64_t)(uintptr_t)p != hint) {
        munmap(p, len);
        return -1;
    }
    *addr = p;
    return 0;
}

/* Realistic PS5 direct-map contract:
 *  - Unplaced (addr==NULL, flags==0) lands in [256, 512) GiB (RADV window < 2^39).
 *  - MAP_FIXED inside [2^39, 2^40) replaces the reserved sub-range with RW anonymous pages. */
static int32_t sceKernelMapDirectMemory(void **addr, size_t len, int prot, int flags, int64_t phys, size_t align) {
    assert(addr != NULL);
    assert(prot == (PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE));
    assert(align == DKB_PS5_DIRECT_UNIT);
    void *req = *addr;
    void *p = MAP_FAILED;
    if (req == NULL && flags == 0) {
        /* Unplaced mapping lands in RADV window [256, 512) GiB (< 2^39) just like real PS5! */
        static uint64_t radv_cursor = 0x4200000000ULL;
        pthread_mutex_lock(&g_sim_mu);
        uint64_t target = radv_cursor;
        radv_cursor += (len + (1ULL << 20));
        pthread_mutex_unlock(&g_sim_mu);
        p = mmap((void *)(uintptr_t)target, len, PROT_READ | PROT_WRITE,
                 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    } else {
        assert((flags & PS5_KERNEL_MAP_FIXED) != 0);
        uint64_t u = (uint64_t)(uintptr_t)req;
        if (u < DKB_PS5_GUEST_VA_LIMIT || u + len > DKB_PS5_HOST_VA_LIMIT) {
            return -1;
        }
        p = mmap(req, len, PROT_READ | PROT_WRITE,
                 MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    }
    if (p == MAP_FAILED) return -1;
    pthread_mutex_lock(&g_sim_mu);
    int slot = -1;
    for (int i = 0; i < 512; ++i) {
        if (!g_sim_maps[i].in_use) { slot = i; break; }
    }
    assert(slot >= 0);
    g_sim_maps[slot] = (SimMap){ .va = p, .sz = len, .phys = phys, .guard_none = 0, .in_use = 1 };
    g_sim_active_maps++;
    pthread_mutex_unlock(&g_sim_mu);
    *addr = p;
    return 0;
}

static int32_t sceKernelMunmap(void *addr, size_t len) {
    pthread_mutex_lock(&g_sim_mu);
    if (g_sim_fail_munmap) {
        pthread_mutex_unlock(&g_sim_mu);
        return -1;
    }
    int idx = sim_find_map_locked(addr);
    if (idx >= 0) {
        assert(g_sim_maps[idx].sz == len);
        g_sim_maps[idx].in_use = 0;
        g_sim_active_maps--;
    }
    pthread_mutex_unlock(&g_sim_mu);
    return munmap(addr, len) == 0 ? 0 : -1;
}

static int32_t sceKernelMprotect(void *addr, size_t len, int prot) {
    pthread_mutex_lock(&g_sim_mu);
    if (g_sim_fail_mprotect) {
        pthread_mutex_unlock(&g_sim_mu);
        return -1;
    }
    int idx = sim_find_map_locked(addr);
    if (idx >= 0 && prot == 0 && len == DKB_PS5_DIRECT_UNIT) {
        g_sim_maps[idx].guard_none = 1;
    }
    pthread_mutex_unlock(&g_sim_mu);
    int mprot = 0;
    if (prot & PS5_KERNEL_PROT_CPU_READ) mprot |= PROT_READ;
    if (prot & PS5_KERNEL_PROT_CPU_WRITE) mprot |= PROT_WRITE;
    return mprotect(addr, len, mprot) == 0 ? 0 : -1;
}

/* Intercept pthread_create, pthread_attr_setguardsize, pthread_join, pthread_timedjoin_np, clock_gettime */
static int real_pthread_create(pthread_t *th, const pthread_attr_t *attr, void *(*fn)(void *), void *arg) {
    return pthread_create(th, attr, fn, arg);
}
static int real_pthread_attr_setguardsize(pthread_attr_t *attr, size_t g) {
    return pthread_attr_setguardsize(attr, g);
}
static int real_pthread_join(pthread_t th, void **ret) {
    return pthread_join(th, ret);
}
static int real_pthread_timedjoin_np(pthread_t th, void **ret, const struct timespec *ts) {
    return pthread_timedjoin_np(th, ret, ts);
}
static int real_clock_gettime(clockid_t clk, struct timespec *ts) {
    return clock_gettime(clk, ts);
}

static int hook_pthread_create(pthread_t *th, const pthread_attr_t *attr, void *(*fn)(void *), void *arg) {
    int is_dmem = 0;
    int is_reaper = 0;
    if (attr) {
        void *saddr = NULL;
        size_t ssz = 0;
        if (pthread_attr_getstack(attr, &saddr, &ssz) == 0 && saddr != NULL) {
            uint64_t su = (uint64_t)(uintptr_t)saddr;
            if (su >= DKB_PS5_GUEST_VA_LIMIT && su < DKB_PS5_HOST_VA_LIMIT) {
                is_dmem = 1;
            }
        }
        int dstate = PTHREAD_CREATE_JOINABLE;
        if (pthread_attr_getdetachstate(attr, &dstate) == 0 && dstate == PTHREAD_CREATE_DETACHED) {
            is_reaper = 1;
        }
    }
    pthread_mutex_lock(&g_sim_mu);
    int fail_r = (is_reaper && g_sim_fail_create_reaper);
    int fail_d = (is_dmem && g_sim_fail_create_dmem);
    pthread_mutex_unlock(&g_sim_mu);
    if (fail_r || fail_d) return EAGAIN;
    return real_pthread_create(th, attr, fn, arg);
}

static int hook_pthread_attr_setguardsize(pthread_attr_t *attr, size_t g) {
    pthread_mutex_lock(&g_sim_mu);
    int fail = g_sim_fail_setguardsize;
    pthread_mutex_unlock(&g_sim_mu);
    if (fail) return EINVAL;
    return real_pthread_attr_setguardsize(attr, g);
}

static int hook_pthread_join(pthread_t th, void **ret) {
    pthread_mutex_lock(&g_sim_mu);
    if (g_sim_fail_join_once > 0) {
        g_sim_fail_join_once--;
        pthread_mutex_unlock(&g_sim_mu);
        return ESRCH;
    }
    pthread_mutex_unlock(&g_sim_mu);
    return real_pthread_join(th, ret);
}

static int hook_pthread_timedjoin_np(pthread_t th, void **ret, const struct timespec *ts) {
    pthread_mutex_lock(&g_sim_mu);
    if (g_sim_fail_timedjoin_etimedout > 0) {
        g_sim_fail_timedjoin_etimedout--;
        g_sim_etimedout_hits++;
        pthread_mutex_unlock(&g_sim_mu);
        return ETIMEDOUT;
    }
    if (g_sim_fail_timedjoin_esrch > 0) {
        g_sim_fail_timedjoin_esrch--;
        pthread_mutex_unlock(&g_sim_mu);
        return ESRCH;
    }
    pthread_mutex_unlock(&g_sim_mu);
    return real_pthread_timedjoin_np(th, ret, ts);
}

static int hook_clock_gettime(clockid_t clk, struct timespec *ts) {
    pthread_mutex_lock(&g_sim_mu);
    int fail = g_sim_fail_clock;
    pthread_mutex_unlock(&g_sim_mu);
    if (fail) return -1;
    return real_clock_gettime(clk, ts);
}

#define pthread_create hook_pthread_create
#define pthread_attr_setguardsize hook_pthread_attr_setguardsize
#define pthread_join hook_pthread_join
#define pthread_timedjoin_np hook_pthread_timedjoin_np
#define clock_gettime hook_clock_gettime

uint32_t plat_thread_id(void);
void plat_thread_detach(PlatThread *t);
""" + thread_block + r"""
#undef pthread_create
#undef pthread_attr_setguardsize
#undef pthread_join
#undef pthread_timedjoin_np
#undef clock_gettime

static int wait_for_reaped(uint64_t expected, int timeout_ms) {
    for (int i = 0; i < timeout_ms; ++i) {
        DkbPs5DmemStackStats st;
        dkb_ps5_dmem_stack_stats(&st);
        if (st.reaped >= expected) return 1;
        usleep(1000);
    }
    return 0;
}

static void get_sim_counts(int *active_dmem, int *active_maps, int *etimedout_hits) {
    pthread_mutex_lock(&g_sim_mu);
    if (active_dmem) *active_dmem = g_sim_active_dmem;
    if (active_maps) *active_maps = g_sim_active_maps;
    if (etimedout_hits) *etimedout_hits = g_sim_etimedout_hits;
    pthread_mutex_unlock(&g_sim_mu);
}
""" + main_body


def test_dmem_stacks_comprehensive(tmp_path: Path) -> None:
    main_body = r"""
static pthread_mutex_t g_gate_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_gate_cv = PTHREAD_COND_INITIALIZER;
static int g_gate_open = 0;
static volatile uint64_t g_long_local_va = 0;
static volatile int g_long_started = 0;
static volatile int g_short_done = 0;

static void long_worker(void *arg) {
    (void)arg;
    volatile uint64_t stack_local = 0xDEADBEEFULL;
    __atomic_store_n(&g_long_local_va, (uint64_t)(uintptr_t)&stack_local, __ATOMIC_RELEASE);
    __atomic_store_n(&g_long_started, 1, __ATOMIC_RELEASE);
    pthread_mutex_lock(&g_gate_mu);
    while (!g_gate_open) {
        pthread_cond_wait(&g_gate_cv, &g_gate_mu);
    }
    pthread_mutex_unlock(&g_gate_mu);
}

static void short_worker(void *arg) {
    (void)arg;
    __atomic_add_fetch(&g_short_done, 1, __ATOMIC_RELAXED);
}

static void pthread_exit_worker(void *arg) {
    (void)arg;
    __atomic_add_fetch(&g_short_done, 1, __ATOMIC_RELAXED);
    pthread_exit(NULL);
}

static void *concurrent_spawner(void *arg) {
    (void)arg;
    for (int i = 0; i < 8; ++i) {
        assert(plat_thread_spawn(short_worker, NULL, "cspawn", 256u << 10) == 1);
    }
    return NULL;
}

int main(void) {
    dkb_ps5_apply_dmem_stacks(1);
    assert(dkb_ps5_get_dmem_stacks() == 1);

    /* Case 1: exact live_bytes + local-var VA inside [va+64K, va+320K) in [2^39, 2^40) */
    assert(plat_thread_spawn(long_worker, NULL, "long_detached", 256u << 10) == 1);
    while (!__atomic_load_n(&g_long_started, __ATOMIC_ACQUIRE)) usleep(1000);

    for (int i = 0; i < 50; ++i) {
        assert(plat_thread_spawn(short_worker, NULL, "short_detached", 256u << 10) == 1);
    }
    assert(wait_for_reaped(50, 3000) == 1);
    DkbPs5DmemStackStats st;
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.reaped == 50);
    assert(st.live_count == 1);
    assert(st.live_bytes == (320u << 10)); /* 256 KiB usable + 64 KiB guard */
    assert(st.va_min >= DKB_PS5_GUEST_VA_LIMIT && st.va_max <= DKB_PS5_HOST_VA_LIMIT);
    uint64_t lva = __atomic_load_n(&g_long_local_va, __ATOMIC_ACQUIRE);
    assert(lva >= st.va_min + DKB_PS5_DIRECT_UNIT && lva < st.va_min + (320u << 10));

    pthread_mutex_lock(&g_gate_mu);
    g_gate_open = 1;
    pthread_cond_broadcast(&g_gate_cv);
    pthread_mutex_unlock(&g_gate_mu);
    assert(wait_for_reaped(51, 3000) == 1);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.live_count == 0 && st.live_bytes == 0);
    int ad = -1, am = -1, et = -1;
    get_sim_counts(&ad, &am, &et);
    assert(ad == 0 && am == 0);

    /* Case 2: Exit-before-detach order */
    PlatThread *t2 = plat_thread_new_ex(short_worker, NULL, "exit_first", 256u << 10);
    assert(t2 != NULL);
    while (!t2->done) usleep(1000);
    plat_thread_detach(t2);
    assert(wait_for_reaped(52, 3000) == 1);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.live_count == 0 && st.live_bytes == 0);

    /* Case 3: Joinable + plat_thread_join_ns timeout + join */
    g_gate_open = 0;
    PlatThread *t3 = plat_thread_new_ex(long_worker, NULL, "joinable_ns", 256u << 10);
    assert(t3 != NULL);
    assert(plat_thread_join_ns(t3, 15000000ULL) == 0);
    pthread_mutex_lock(&g_gate_mu);
    g_gate_open = 1;
    pthread_cond_broadcast(&g_gate_cv);
    pthread_mutex_unlock(&g_gate_mu);
    assert(plat_thread_join_ns(t3, 2000000000ULL) == 1);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.joined == 1 && st.live_count == 0 && st.live_bytes == 0);

    /* Case 4: detached worker exits via pthread_exit() */
    assert(plat_thread_spawn(pthread_exit_worker, NULL, "pexit", 256u << 10) == 1);
    assert(wait_for_reaped(53, 3000) == 1);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.live_count == 0 && st.live_bytes == 0);

    /* Case 5: reaper ETIMEDOUT rotation branch */
    pthread_mutex_lock(&g_sim_mu);
    g_sim_fail_timedjoin_etimedout = 2;
    pthread_mutex_unlock(&g_sim_mu);
    assert(plat_thread_spawn(short_worker, NULL, "etimed_a", 256u << 10) == 1);
    assert(plat_thread_spawn(short_worker, NULL, "etimed_b", 256u << 10) == 1);
    assert(wait_for_reaped(55, 3000) == 1);
    get_sim_counts(&ad, &am, &et);
    assert(et == 2 && ad == 0 && am == 0);

    /* Case 6: DMEM 220 MiB floor (query fail, pre-alloc low, post-alloc drop) */
    uint64_t fb_before = st.alloc_fallback;
    pthread_mutex_lock(&g_sim_mu);
    g_sim_fail_arena_query = 1;
    pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_q = plat_thread_new_ex(short_worker, NULL, "fb_qfail", 256u << 10);
    assert(tf_q != NULL && tf_q->stack_va == NULL);
    plat_thread_join(tf_q);

    pthread_mutex_lock(&g_sim_mu);
    g_sim_fail_arena_query = 0;
    g_sim_dmem_free = ((uint64_t)DKB_PS5_MEM_FLOOR_MB << 20) + (128ULL << 10);
    pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_lo = plat_thread_new_ex(short_worker, NULL, "fb_floor_pre", 256u << 10);
    assert(tf_lo != NULL && tf_lo->stack_va == NULL);
    plat_thread_join(tf_lo);

    pthread_mutex_lock(&g_sim_mu);
    g_sim_dmem_free = 2048ULL << 20;
    g_sim_post_alloc_drop_below_floor = 1;
    pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_post = plat_thread_new_ex(short_worker, NULL, "fb_floor_post", 256u << 10);
    assert(tf_post != NULL && tf_post->stack_va == NULL);
    plat_thread_join(tf_post);
    pthread_mutex_lock(&g_sim_mu);
    g_sim_post_alloc_drop_below_floor = 0;
    g_sim_dmem_free = 2048ULL << 20;
    pthread_mutex_unlock(&g_sim_mu);
    get_sim_counts(&ad, &am, NULL);
    assert(ad == 0 && am == 0);

    /* Case 7: guard fail, setguardsize fail, pthread_create fail -> clean FMEM */
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_mprotect = 1; pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_g = plat_thread_new_ex(short_worker, NULL, "fb_guard", 256u << 10);
    assert(tf_g != NULL && tf_g->stack_va == NULL);
    plat_thread_join(tf_g);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_mprotect = 0; pthread_mutex_unlock(&g_sim_mu);

    pthread_mutex_lock(&g_sim_mu); g_sim_fail_setguardsize = 1; pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_sg = plat_thread_new_ex(short_worker, NULL, "fb_setguard", 256u << 10);
    assert(tf_sg != NULL && tf_sg->stack_va == NULL);
    plat_thread_join(tf_sg);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_setguardsize = 0; pthread_mutex_unlock(&g_sim_mu);

    pthread_mutex_lock(&g_sim_mu); g_sim_fail_create_dmem = 1; pthread_mutex_unlock(&g_sim_mu);
    PlatThread *tf_c = plat_thread_new_ex(short_worker, NULL, "fb_create", 256u << 10);
    assert(tf_c != NULL && tf_c->stack_va == NULL);
    plat_thread_join(tf_c);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_create_dmem = 0; pthread_mutex_unlock(&g_sim_mu);

    dkb_ps5_dmem_stack_stats(&st);
    assert(st.alloc_fallback == fb_before + 6);
    get_sim_counts(&ad, &am, NULL);
    assert(ad == 0 && am == 0);

    /* Case 8: 4 concurrent creator threads spawning 8 detached DMEM threads each */
    pthread_t spawners[4];
    for (int i = 0; i < 4; ++i) assert(pthread_create(&spawners[i], NULL, concurrent_spawner, NULL) == 0);
    for (int i = 0; i < 4; ++i) assert(pthread_join(spawners[i], NULL) == 0);
    assert(wait_for_reaped(55 + 32, 4000) == 1);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.live_count == 0 && st.live_bytes == 0);

    /* Case 9: permanent pthread_join failure must NOT loop in plat_thread_join_ns */
    PlatThread *tj = plat_thread_new_ex(short_worker, NULL, "join_esrch", 256u << 10);
    assert(tj != NULL && tj->stack_va != NULL);
    while (!tj->done) usleep(1000);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_join_once = 1; pthread_mutex_unlock(&g_sim_mu);
    int spins = 0;
    while (!plat_thread_join_ns(tj, 10000000ULL)) {
        assert(++spins < 5);
    }
    assert(spins == 0);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.join_failed == 1);
    assert(st.retained_bytes == (320u << 10));
    get_sim_counts(&ad, &am, NULL);
    assert(ad == 1 && am == 1); /* retained safely! */

    /* Case 10: munmap fail retains physical DMEM and does NOT call release */
    PlatThread *tu = plat_thread_new_ex(short_worker, NULL, "unmap_fail", 256u << 10);
    assert(tu != NULL && tu->stack_va != NULL);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_munmap = 1; pthread_mutex_unlock(&g_sim_mu);
    plat_thread_join(tu);
    pthread_mutex_lock(&g_sim_mu); g_sim_fail_munmap = 0; pthread_mutex_unlock(&g_sim_mu);
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.unmap_failed == 1);
    assert(st.retained_bytes == (640u << 10));
    get_sim_counts(&ad, &am, NULL);
    assert(ad == 2 && am == 2);

    /* Case 11: production telemetry summary formatter */
    char sbuf[256];
    assert(dkb_ps5_dmem_stack_format_summary(sbuf, sizeof(sbuf)) == 1);
    assert(strstr(sbuf, "ps5_stack: ok=") != NULL);
    assert(strstr(sbuf, "retained=640KiB") != NULL);

    printf("ALL HOST TESTS PASSED! (%s)\n", sbuf);
    return 0;
}
"""
    exe = _compile(tmp_path, _make_dmem_harness(main_body), "test_comprehensive")
    res = subprocess.run([str(exe)], capture_output=True, text=True)
    assert res.returncode == 0, f"failed:\nstdout={res.stdout}\nstderr={res.stderr}"
    assert "ALL HOST TESTS PASSED!" in res.stdout


def test_reaper_fail_closed_isolated(tmp_path: Path) -> None:
    """run reaper init failure in a clean isolated process."""
    main_body = r"""
static volatile int g_ran = 0;
static void worker(void *arg) { (void)arg; __atomic_store_n(&g_ran, 1, __ATOMIC_RELEASE); }

int main(void) {
    dkb_ps5_apply_dmem_stacks(1);
    g_sim_fail_create_reaper = 1;
    PlatThread *t = plat_thread_new_ex(worker, NULL, "fail_closed", 256u << 10);
    assert(t != NULL && t->stack_va == NULL);
    assert(dkb_ps5_get_dmem_stacks() == 0);
    plat_thread_join(t);
    assert(__atomic_load_n(&g_ran, __ATOMIC_ACQUIRE) == 1);
    DkbPs5DmemStackStats st;
    dkb_ps5_dmem_stack_stats(&st);
    assert(st.alloc_ok == 0 && st.alloc_fallback == 1);
    int ad = -1, am = -1;
    get_sim_counts(&ad, &am, NULL);
    assert(ad == 0 && am == 0);
    printf("REAPER FAIL-CLOSED PASSED!\n");
    return 0;
}
"""
    exe = _compile(tmp_path, _make_dmem_harness(main_body), "test_reaper_fail_closed")
    res = subprocess.run([str(exe)], capture_output=True, text=True)
    assert res.returncode == 0, f"failed:\nstdout={res.stdout}\nstderr={res.stderr}"
    assert "REAPER FAIL-CLOSED PASSED!" in res.stdout
