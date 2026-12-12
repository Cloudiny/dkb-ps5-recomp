"""PS5 wake-one RW lock tests (structural + host Linux futex stress test)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
SHIM_DIR = PROJECT_ROOT / "tests" / "ps5_lock_host"

_STRESS_C = r"""
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "umtx_shim.h"
#include "dkb_lock_ps5.h"

#define WRITERS 8
#define READERS 8
#define ITERS 200000

static dkb_u32_v g_word = 0u;
static uint64_t g_counter = 0u;
static int g_wake_one = 0;

static void *writer_fn(void *arg) {
    (void)arg;
    for (int i = 0; i < ITERS; ++i) {
        dkb_lk_lock(&g_word, g_wake_one);
        g_counter += 1u;
        dkb_lk_unlock(&g_word, g_wake_one);
    }
    return NULL;
}

static void *reader_fn(void *arg) {
    (void)arg;
    uint64_t prev = 0u;
    for (int i = 0; i < ITERS; ++i) {
        dkb_lk_lock_shared(&g_word, g_wake_one);
        uint64_t cur = g_counter;
        if (cur < prev) {
            fprintf(stderr, "non-monotonic read: %llu < %llu\n",
                    (unsigned long long)cur, (unsigned long long)prev);
            abort();
        }
        prev = cur;
        dkb_lk_unlock_shared(&g_word, g_wake_one);
    }
    return NULL;
}

int main(int argc, char **argv) {
    g_wake_one = (argc > 1 && atoi(argv[1]) != 0) ? 1 : 0;
    pthread_t ws[WRITERS], rs[READERS];
    for (int i = 0; i < WRITERS; ++i) {
        if (pthread_create(&ws[i], NULL, writer_fn, NULL) != 0) return 2;
    }
    for (int i = 0; i < READERS; ++i) {
        if (pthread_create(&rs[i], NULL, reader_fn, NULL) != 0) return 2;
    }
    for (int i = 0; i < WRITERS; ++i) pthread_join(ws[i], NULL);
    for (int i = 0; i < READERS; ++i) pthread_join(rs[i], NULL);

    uint64_t expected = (uint64_t)WRITERS * (uint64_t)ITERS;
    /* The lock word must end fully quiescent: writer-held (W) and reader-count (R) clear, and
     * the wake-one protocol's cross-thread terminal state — the sleeper bit (S) — clear too:
     * a leaked S would leave a future lock() waiting on a waiter that no longer exists. */
    if (g_counter != expected || (g_word & (DKB_LK_W | DKB_LK_R | DKB_LK_S)) != 0u) {
        fprintf(stderr, "mismatch: counter=%llu expected=%llu word=0x%08x\n",
                (unsigned long long)g_counter, (unsigned long long)expected, g_word);
        return 1;
    }
    return 0;
}
"""


def test_platform_uses_dkb_lock_ps5_and_wake_one_switch() -> None:
    plat_c = (PS5_DIR / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    assert '#include "dkb_lock_ps5.h"' in plat_c
    assert 'cfg_get("DKB_PS5_LOCK_WAKE_ONE")' in plat_c
    assert "dkb_lk_lock(mtx_word(m)" in plat_c
    assert "dkb_lk_unlock(mtx_word(m)" in plat_c
    assert "dkb_lk_lock_shared(mtx_word(m)" in plat_c
    assert "dkb_lk_unlock_shared(mtx_word(m)" in plat_c


def test_host_futex_lock_stress(tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("Linux hostcc futex stress test only runs on Linux")
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler available")

    src = tmp_path / "lock_stress.c"
    exe = tmp_path / "lock_stress"
    src.write_text(_STRESS_C, encoding="utf-8")
    subprocess.run(
        [cc, "-O2", "-pthread", f"-I{SHIM_DIR}", f"-I{PS5_DIR}", str(src), "-o", str(exe)],
        check=True,
    )

    subprocess.run([str(exe), "0"], check=True, timeout=60)
    for _ in range(5):
        subprocess.run([str(exe), "1"], check=True, timeout=60)
