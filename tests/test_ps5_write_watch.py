"""PS5 write-watch tracking tests (structural + host C unit test for 4 KiB / 16 KiB logic)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"

_WW_TEST_C = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "dkb_mem_ww_ps5.h"

#define PG_4K 0x1000ULL
#define PG_16K 0x4000ULL
#define SUBPAGES 512u
#define ST_RESERVED 0u
#define ST_READ 2u
#define ST_RW 3u

/* v0.6.0 platform.h write-watch query flags (memory.c written_pages passes these as `how`). */
enum { PLAT_WW_RESET = 1, PLAT_WW_FAST = 2 };

typedef struct {
    uint8_t state[SUBPAGES];
    uint64_t ww_armed[2];
    uint64_t ww_dirty[8];
    int mprotect_ro_calls;
    int mprotect_rw_calls;
} SimBlock;

static void sim_commit(SimBlock *b, uint64_t off, uint64_t size) {
    for (uint64_t p = off; p < off + size; p += PG_4K) {
        uint32_t sub = (uint32_t)((p >> 12) & (SUBPAGES - 1u));
        b->state[sub] = ST_RW;
        dkb_ww_dirty_set(b->ww_dirty, sub);
        uint32_t hp = sub >> 2;
        if (dkb_ww_armed_get(b->ww_armed, hp)) {
            dkb_ww_armed_clear(b->ww_armed, hp);
            dkb_ww_mark_16k_rw_dirty(b->ww_dirty, b->state, hp);
            b->mprotect_rw_calls++;
        }
    }
}

static void sim_fault_write(SimBlock *b, uint64_t off) {
    uint32_t hp = (uint32_t)((off >> 14) & 127u);
    assert(dkb_ww_armed_get(b->ww_armed, hp));
    dkb_ww_armed_clear(b->ww_armed, hp);
    dkb_ww_mark_16k_rw_dirty(b->ww_dirty, b->state, hp);
    b->mprotect_rw_calls++;
}

static void sim_prewrite(SimBlock *b, uint64_t off, uint64_t size) {
    uint64_t p_lo = off & ~(PG_4K - 1ULL);
    uint64_t p_hi = (off + size + PG_4K - 1ULL) & ~(PG_4K - 1ULL);
    uint64_t hp_lo = p_lo & ~(PG_16K - 1ULL);
    uint64_t hp_hi = (p_hi + PG_16K - 1ULL) & ~(PG_16K - 1ULL);
    for (uint64_t hp_addr = hp_lo; hp_addr < hp_hi; hp_addr += PG_16K) {
        uint32_t hp = (uint32_t)((hp_addr >> 14) & 127u);
        uint64_t s0 = hp_addr > p_lo ? hp_addr : p_lo;
        uint64_t s1 = hp_addr + PG_16K < p_hi ? hp_addr + PG_16K : p_hi;
        for (uint64_t sp = s0; sp < s1; sp += PG_4K) {
            uint32_t sub = (uint32_t)((sp >> 12) & (SUBPAGES - 1u));
            if (b->state[sub] == ST_RW) dkb_ww_dirty_set(b->ww_dirty, sub);
        }
        if (dkb_ww_armed_get(b->ww_armed, hp)) {
            dkb_ww_armed_clear(b->ww_armed, hp);
            dkb_ww_mark_16k_rw_dirty(b->ww_dirty, b->state, hp);
            b->mprotect_rw_calls++;
        }
    }
}

static uint64_t sim_written(SimBlock *b, uint64_t off, uint64_t size, uint64_t *pages, uint64_t max, int how) {
    /* The v0.6.0 adaptation: only PLAT_WW_RESET changes behaviour; PLAT_WW_FAST is ignored
     * cleanly (a peek reports dirty pages without clearing them and without arming). */
    int reset = (how & PLAT_WW_RESET) != 0;
    uint64_t p_lo = off & ~(PG_4K - 1ULL);
    uint64_t p_hi = (off + size + PG_4K - 1ULL) & ~(PG_4K - 1ULL);
    uint64_t got = 0;
    for (uint64_t cur = p_lo; cur < p_hi && got < max;) {
        uint64_t hp_base = cur & ~(PG_16K - 1ULL);
        uint64_t hp_end = hp_base + PG_16K;
        uint64_t sub_hi = hp_end < p_hi ? hp_end : p_hi;
        uint32_t hp = (uint32_t)((cur >> 14) & 127u);
        if (dkb_ww_dirty_4k_mask_for_16k(b->ww_dirty, hp) != 0u) {
            for (uint64_t sp = cur; sp < sub_hi && got < max; sp += PG_4K) {
                uint32_t sub = (uint32_t)((sp >> 12) & (SUBPAGES - 1u));
                if (b->state[sub] == ST_RW && dkb_ww_dirty_get(b->ww_dirty, sub)) {
                    pages[got++] = sp;
                    if (reset) dkb_ww_dirty_clear(b->ww_dirty, sub);
                }
            }
        }
        if (reset && !dkb_ww_armed_get(b->ww_armed, hp) &&
            dkb_ww_dirty_4k_mask_for_16k(b->ww_dirty, hp) == 0u &&
            dkb_ww_16k_has_rw(b->state, hp)) {
            dkb_ww_armed_set(b->ww_armed, hp);
            b->mprotect_ro_calls++;
        }
        cur = sub_hi;
    }
    return got;
}

int main(void) {
    SimBlock b;
    memset(&b, 0, sizeof(b));
    uint64_t pages[16];

    /* 1) Shared 16 KiB page between texture A (+0..8K) and B (+8K..16K). */
    sim_commit(&b, 0x0000, 0x4000);
    /* how=0 (peek without PLAT_WW_FAST) reads without clearing or arming */
    assert(sim_written(&b, 0x0000, 0x2000, pages, 16, 0) == 2);
    assert(pages[0] == 0x0000 && pages[1] == 0x1000);
    assert(!dkb_ww_armed_get(b.ww_armed, 0));

    /* PLAT_WW_RESET on A only: reports A, leaves B dirty, so hp 0 MUST NOT arm yet */
    assert(sim_written(&b, 0x0000, 0x2000, pages, 16, PLAT_WW_RESET) == 2);
    assert(!dkb_ww_armed_get(b.ww_armed, 0));

    /* PLAT_WW_RESET on B: reports B, now all 4 subpages clean -> arms hp 0 */
    assert(sim_written(&b, 0x2000, 0x2000, pages, 16, PLAT_WW_RESET) == 2);
    assert(pages[0] == 0x2000 && pages[1] == 0x3000);
    assert(dkb_ww_armed_get(b.ww_armed, 0));
    assert(sim_written(&b, 0x0000, 0x4000, pages, 16, PLAT_WW_RESET) == 0);

    /* 2) Write fault on armed page disarms and marks all 4 RW subpages dirty. */
    sim_fault_write(&b, 0x1234);
    assert(!dkb_ww_armed_get(b.ww_armed, 0));
    /* max=2 truncation loop (vk_memory.c style) */
    assert(sim_written(&b, 0x0000, 0x4000, pages, 2, PLAT_WW_RESET) == 2);
    assert(pages[0] == 0x0000 && pages[1] == 0x1000);
    assert(!dkb_ww_armed_get(b.ww_armed, 0));
    assert(sim_written(&b, 0x2000, 0x2000, pages, 2, PLAT_WW_RESET) == 2);
    assert(pages[0] == 0x2000 && pages[1] == 0x3000);
    assert(dkb_ww_armed_get(b.ww_armed, 0));

    /* 3) prewrite on armed page disarms and marks dirty. */
    sim_prewrite(&b, 0x3000, 0x1000);
    assert(!dkb_ww_armed_get(b.ww_armed, 0));
    assert(sim_written(&b, 0x0000, 0x4000, pages, 16, PLAT_WW_RESET) == 4);
    assert(dkb_ww_armed_get(b.ww_armed, 0));

    /* 4) Mixed RO + RW 16 KiB page: only RW subpages report, page still arms. */
    memset(&b, 0, sizeof(b));
    sim_commit(&b, 0x4000, 0x4000);
    b.state[4] = ST_READ;
    dkb_ww_dirty_clear(b.ww_dirty, 4);
    assert(sim_written(&b, 0x4000, 0x4000, pages, 16, PLAT_WW_RESET) == 3);
    assert(pages[0] == 0x5000 && pages[1] == 0x6000 && pages[2] == 0x7000);
    assert(dkb_ww_armed_get(b.ww_armed, 1));

    /* 5) how == PLAT_WW_FAST (2) without PLAT_WW_RESET, the value memory.c mem_written_peek
     *    passes with DKB_WW_FAST on (its default): reports the dirty pages but clears no
     *    dirty bit and arms no 16 KiB page, so a later reset still sees every write. */
    memset(&b, 0, sizeof(b));
    sim_commit(&b, 0x8000, 0x4000);
    assert(sim_written(&b, 0x8000, 0x4000, pages, 16, PLAT_WW_FAST) == 4);
    assert(!dkb_ww_armed_get(b.ww_armed, 2));
    /* the dirty bits survived the peek: it reports the same pages again */
    assert(sim_written(&b, 0x8000, 0x4000, pages, 16, PLAT_WW_FAST) == 4);
    assert(!dkb_ww_armed_get(b.ww_armed, 2));
    /* PLAT_WW_FAST | PLAT_WW_RESET (how == 3) keeps the reset behaviour: report, clear, arm */
    assert(sim_written(&b, 0x8000, 0x4000, pages, 16, PLAT_WW_RESET | PLAT_WW_FAST) == 4);
    assert(dkb_ww_armed_get(b.ww_armed, 2));
    /* a peek after the reset reports nothing and leaves the page armed */
    assert(sim_written(&b, 0x8000, 0x4000, pages, 16, PLAT_WW_FAST) == 0);
    assert(dkb_ww_armed_get(b.ww_armed, 2));
    return 0;
}
"""


def test_mem_ps5_write_watch_wiring() -> None:
    mem_c = (PS5_DIR / "dkb_mem_ps5.c").read_text(encoding="utf-8")
    assert '#include "dkb_mem_ww_ps5.h"' in mem_c
    assert "uint64_t ww_armed[2];" in mem_c
    assert "uint64_t ww_dirty[8];" in mem_c
    assert 'cfg_get("DKB_PS5_WRITE_WATCH")' in mem_c
    assert "dkb_ww_armed_get(blk->ww_armed, hp_in_block)" in mem_c
    assert "ww_disarm_range_locked(p_lo, p_hi, 1)" in mem_c
    # v0.6.0 platform.h API: the query takes `int how` and only PLAT_WW_RESET changes behaviour
    assert (
        "uint64_t plat_mem_written(uint64_t addr, uint64_t n, uint64_t *pages, uint64_t max, int how)" in mem_c
    )
    assert "int reset = (how & PLAT_WW_RESET) != 0;" in mem_c
    # PLAT_WW_FAST is ignored cleanly: no code branches on it
    assert "how & PLAT_WW_FAST" not in mem_c
    # Write-watch fault handling must run before demand-commit allocation
    fault_fn = mem_c[mem_c.index("ps5_fault_signal_handler"):]
    assert fault_fn.index("dkb_ww_armed_get(blk->ww_armed, hp)") < fault_fn.index("ensure_unit_backed_locked")

    disp_c = (PS5_DIR / "dkb_display_ps5.c").read_text(encoding="utf-8")
    assert "dkb_ps5_lock_configure();" in disp_c
    assert "dkb_ps5_write_watch_configure();" in disp_c

    fg_c = (PS5_DIR / "dkb_fg_bridge.c").read_text(encoding="utf-8")
    assert "dkb_ps5_ww_fault_count" in fg_c

    plat_h = (PS5_DIR / "dkb_plat_ps5.h").read_text(encoding="utf-8")
    assert "int dkb_ps5_write_watch_enabled(void);" in plat_h
    assert "int dkb_ps5_write_watch_enabled(void)" in mem_c

    # Reset fault repeat tracking after write-watch disarm and freeze thaw hook
    ww_branch = fault_fn[fault_fn.index("if (ww_disarmed)"):]
    assert "tl_last_addr = 0;" in ww_branch[:220]
    assert "tl_last_rip = 0;" in ww_branch[:220]
    fhook_branch = fault_fn[fault_fn.index("if (fhook"):]
    assert "tl_last_addr = 0;" in fhook_branch[:220]
    assert "tl_last_rip = 0;" in fhook_branch[:220]
    assert "tl_repeat_count < 2u" in fault_fn

    repo_root = PS5_DIR.parent
    vk_mem_c = (repo_root / "third_party" / "dkb-pc-recomp" / "runtime" / "vk_memory.c").read_text(encoding="utf-8")
    assert "#elif defined(DKB_PS5)" in vk_mem_c
    assert "dkb_ps5_write_watch_enabled" in vk_mem_c

    vk_rec_c = (repo_root / "third_party" / "dkb-pc-recomp" / "runtime" / "vk_rec.c").read_text(encoding="utf-8")
    assert "#ifdef DKB_PS5" in vk_rec_c
    assert "const int spin_iters = 128;" in vk_rec_c

    vk_tex_c = (repo_root / "third_party" / "dkb-pc-recomp" / "runtime" / "vk_texture.c").read_text(encoding="utf-8")
    assert "#ifdef __AVX2__" in vk_tex_c
    wb_copies_body = vk_tex_c[vk_tex_c.index("static uint64_t wb_copies("):vk_tex_c.index("static void wb_land(")]
    assert "vk_upload_flush" not in wb_copies_body
    wb_poll_body = vk_tex_c[vk_tex_c.index("void vk_texture_wb_poll("):vk_tex_c.index("static int wb_unlocked")]
    assert wb_poll_body.index("unlock();") < wb_poll_body.index("vmaDestroyBuffer")

    mem_rt_c = (repo_root / "third_party" / "dkb-pc-recomp" / "runtime" / "memory.c").read_text(encoding="utf-8")
    assert "if (!frz_lazy || (held && !prb_all_own(x, y)))" in mem_rt_c

    cfg_c = (repo_root / "third_party" / "dkb-pc-recomp" / "runtime" / "cfg.c").read_text(encoding="utf-8")
    for ps5_key in ("PS5_WRITE_WATCH", "PS5_LOCK_WAKE_ONE", "PS5_COMMIT_BATCH_KIB"):
        assert f'"{ps5_key}"' in cfg_c


def test_write_watch_bitmap_and_truncation_c(tmp_path: Path) -> None:
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler available")

    src = tmp_path / "ww_test.c"
    exe = tmp_path / "ww_test"
    src.write_text(_WW_TEST_C, encoding="utf-8")
    subprocess.run([cc, "-O2", "-Wall", "-Wextra", f"-I{PS5_DIR}", str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
