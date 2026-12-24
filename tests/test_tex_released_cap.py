"""Host probes for the released-texture byte cap and the VMA block size (no device).

DKB_TEX_RELEASED_MB (256 MiB by default on the PS5 build, off elsewhere) bounds the memory of released textures, and
DKB_TEX_OVERWRITTEN lets the ones a newer write covered go too; both run from sweep_released and sweep_pressure in
vk_texture.c. DKB_VMA_BLOCK_MB (16 by default on the PS5 build) is the VMA's preferredLargeHeapBlockSize.
"""

import re
import shutil
import subprocess
from pathlib import Path
from unittest import SkipTest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "third_party/dkb-pc-recomp/runtime"

TEX_FAKE = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct Tex {
    struct { int mirrored, gpu_owned; } pub;
    int gpu_dirty, released;
    struct { uint64_t addr; } key;
    struct { struct { uint64_t size; } L; } t;
    uint64_t wr_fence, alloc_bytes, gpu_frame, rel_frame;
    struct Tex *rel_prev, *rel_next;
    int dropped;
} Tex;
static int nreleased;
__attribute__((unused)) static Tex *rel_head, *rel_tail;
__attribute__((unused)) static struct { uint32_t n, cap; Tex **vals; } by_key;
__attribute__((unused)) static struct { uint64_t frames; } gfx_counters;
__attribute__((unused)) static int tex_frozen;
typedef void *VkCommandBuffer;
__attribute__((unused)) static const char *cfg_next;
__attribute__((unused)) static const char *cfg_get(const char *k) { (void)k; return cfg_next; }
__attribute__((unused)) static char last_log[1024];
__attribute__((unused)) static unsigned n_log;
__attribute__((unused)) static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(last_log, sizeof last_log, fmt, ap);
    n_log++;
    va_end(ap);
}
__attribute__((unused)) static int locked;
__attribute__((unused)) static void lock(void) { locked++; }
__attribute__((unused)) static void unlock(void) { locked--; }
static void rel_append(Tex *e);
static void rel_unlink(Tex *e);
__attribute__((unused)) static int destroy_calls;
__attribute__((unused)) static void destroy_tex(Tex *e) {   // the real one unlinks released entries; this keeps the same contract
    if (e->released) nreleased--, rel_unlink(e);
    e->dropped = 1, destroy_calls++;
}
__attribute__((unused)) static void init_image(Tex *e, VkCommandBuffer cb) { (void)e, (void)cb; }
__attribute__((unused)) static void tex_gen_bump(uint64_t addr) { (void)addr; }
__attribute__((unused)) static void vk_spec_world_changed(void) {}
__attribute__((unused)) static void release(Tex *e) {
    if (!e->released) e->released = 1, nreleased++, rel_append(e);
}
"""


def run_probe(tmp_path: Path, src: str, cc_args=()) -> str:
    cc = shutil.which("clang") or shutil.which("cc")
    if not cc:
        raise SkipTest("Needs a host C compiler")
    exe = tmp_path / "probe"
    proc = subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Werror", *cc_args, "-x", "c", "-", "-o", exe],
                          input=src, text=True, capture_output=True)
    if proc.returncode:
        raise AssertionError(f"probe did not compile:\n{proc.stderr[-3000:]}")
    run = subprocess.run([exe], timeout=10, capture_output=True, text=True)
    if run.returncode or run.stdout:
        raise AssertionError(f"probe exit {run.returncode}:\n{run.stdout}{run.stderr}")
    return run.stdout


def extract(text: str, start: str, last: str | None = None) -> str:
    at = text.index(start)
    end = text.index("\n}\n", text.index(last, at) if last else at) + 3
    return text[at:end]


def part(name: str) -> str:
    """One extracted piece of vk_texture.c, by name: the real code under test, in file order."""
    src = (RUNTIME / "vk_texture.c").read_text()
    blocks = {
        "rel": ("static uint64_t rel_own_bytes;", "e->rel_prev = e->rel_next = NULL;"),
        "cap": ("static uint64_t tex_released_cap(void)", None),
        "over": ("static int tex_overwritten_on(void)", None),
        "drop": ("#define WRITER_SPAN", "free(w), free(gone);"),
        "sweep": ("#define RELEASED_MAX 2048", None),
        "remake": ("static void astc_reformat_done(Tex *e, VkCommandBuffer cb, uint64_t old_bytes) {", None),
    }
    start, last = blocks[name]
    return extract(src, start, last)


def test_drop_overwritten_writer_rules(tmp_path) -> None:
    # A released unmirrored entry whose storage a newer write fully covers goes; a partial overlap, a non-overlapping
    # writer, an older or equal fence, and a writer outside the WRITER_SPAN window leave it. The window's edge is
    # exact: a writer starting at lo - WRITER_SPAN + 0x40000 covers e whole, one at lo - WRITER_SPAN - 8 ends before f.
    run_probe(tmp_path, TEX_FAKE + part("rel") + part("cap") + part("over") + part("drop") + r"""
static int fails;
static void expect_u64(uint64_t got, uint64_t want, const char *what) {
    if (got != want) { printf("%s = %llu, want %llu\n", what, (unsigned long long)got, (unsigned long long)want); fails++; }
}
int main(void) {
    enum { KB = 1024, M = 1024 * KB };
    cfg_next = "4";                           // DKB_TEX_RELEASED_MB=4: the cap is 4 MiB
    gfx_counters.frames = 1000;
    static Tex w1, w2, w3, a, b, c, d, e, f, g, p;
    uint64_t eaddr = WRITER_SPAN + 0x8000, faddr = eaddr + 0x100000;
    w1 = (Tex){.key = {0x100000}, .t = {{0x40000}}, .wr_fence = 10};                       // covers a, c and d whole
    w2 = (Tex){.key = {eaddr - WRITER_SPAN + 0x40000}, .t = {{WRITER_SPAN}}, .wr_fence = 10};    // [0x48000, e+0x40000): covers e whole, p partially
    w3 = (Tex){.key = {faddr - WRITER_SPAN - 8}, .t = {{WRITER_SPAN}}, .wr_fence = 10};    // 8 before the window edge: ends before f
    a = (Tex){.key = {0x100000}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 5};
    b = (Tex){.key = {0xF0000000}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 5};   // no writer in its window
    c = (Tex){.key = {0x100000}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 10};    // equal fence
    d = (Tex){.key = {0x100000}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 12};    // newer than w1
    e = (Tex){.key = {eaddr}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 5};
    f = (Tex){.key = {faddr}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 5};
    g = (Tex){.key = {0xE0000000}, .t = {{8 * M}}, .alloc_bytes = 8 * M, .wr_fence = 5};        // no writer in its window
    p = (Tex){.key = {0x30000}, .t = {{0x40000}}, .alloc_bytes = 256 * KB, .wr_fence = 5};      // [0x30000, 0x70000): only half covered by w2
    static Tex *order[] = {&a, &b, &c, &d, &e, &f, &g, &p};
    for (unsigned i = 0; i < sizeof order / sizeof *order; i++) release(order[i]);
    static Tex *vals[] = {&w1, &w2, &w3, NULL};
    by_key.vals = vals, by_key.n = by_key.cap = 3;
    expect_u64(rel_own_bytes, 8 * M + 7 * 256 * KB, "rel_b after the releases");
    if (!tex_overwritten_on()) { puts("the overwritten drop did not come on with the key set"); fails++; }
    drop_overwritten_if_due(tex_released_cap(), 0);   // ov_last_frame 0, frame 1000: the gate is open
    if (!a.dropped) { puts("a: a newer write covered it, it stayed"); fails++; }
    if (!e.dropped) { puts("e: the writer at the window's inside edge covers it, it stayed"); fails++; }
    if (b.dropped) { puts("b: no writer in its window, it went"); fails++; }
    if (c.dropped) { puts("c: the writer's fence is equal, not newer, it went"); fails++; }
    if (d.dropped) { puts("d: its fence is newer than the writer's, it went"); fails++; }
    if (f.dropped) { puts("f: the writer at the window's outside edge ends before it, it went"); fails++; }
    if (g.dropped) { puts("g: no writer in its window, it went"); fails++; }
    if (p.dropped) { puts("p: only partially overlapped by w1, it went"); fails++; }
    expect_u64((uint64_t)destroy_calls, 2, "destroy calls");
    expect_u64((uint64_t)nreleased, 6, "nreleased");
    expect_u64(rel_own_bytes, 8 * M + 5 * 256 * KB, "rel_b after the drops");
    expect_u64(ov_drop_n, 2, "ov_drop_n");
    expect_u64(ov_drop_b, 2 * 256 * KB, "ov_drop_b");
    expect_u64(ov_searched_at, rel_own_bytes, "ov_searched_at");
    expect_u64(ov_last_frame, 1000, "ov_last_frame");
    if (locked != 0) { printf("lock leaked\n"); fails++; }
    return fails;
}
""")


def test_rel_keep_boundary(tmp_path) -> None:
    # rel_keep spares an unmirrored GPU-written release for REL_HOT frames, and only up to REL_KEEP_OVER: at
    # frame 1000 a write of frame 401 (age 600) is kept, frame 400 (age 601) goes; 16 MiB exactly is kept,
    # 16 MiB + 8 goes; a dirty one counts as GPU-written, one never written (gpu_frame 0) does not.
    run_probe(tmp_path, TEX_FAKE + part("rel") + part("cap") + part("over") + part("drop") + r"""
static int fails;
static void expect_u64(uint64_t got, uint64_t want, const char *what) {
    if (got != want) { printf("%s = %llu, want %llu\n", what, (unsigned long long)got, (unsigned long long)want); fails++; }
}
int main(void) {
    enum { M = 1024 * 1024 };
    cfg_next = "4";
    gfx_counters.frames = 1000;
    static Tex w, kept_age600, dropped_age601, kept_16m, dropped_16m, kept_dirty, dropped_never;
    w = (Tex){.key = {0x200000}, .t = {{32 * M}}, .wr_fence = 10};
    kept_age600 = (Tex){.key = {0x200000}, .t = {{16 * M}}, .alloc_bytes = 16 * M, .wr_fence = 5,
                        .gpu_frame = 401, .pub = {.gpu_owned = 1}};
    dropped_age601 = (Tex){.key = {0x200000}, .t = {{16 * M}}, .alloc_bytes = 16 * M, .wr_fence = 5,
                           .gpu_frame = 400, .pub = {.gpu_owned = 1}};
    kept_16m = (Tex){.key = {0x200000}, .t = {{16 * M}}, .alloc_bytes = 16 * M, .wr_fence = 5,
                     .gpu_frame = 999, .pub = {.gpu_owned = 1}};
    dropped_16m = (Tex){.key = {0x200000}, .t = {{16 * M + 8}}, .alloc_bytes = 16 * M + 8, .wr_fence = 5,
                        .gpu_frame = 999, .pub = {.gpu_owned = 1}};
    kept_dirty = (Tex){.key = {0x200000}, .t = {{16 * M}}, .alloc_bytes = 16 * M, .wr_fence = 5,
                       .gpu_frame = 999, .gpu_dirty = 1};
    dropped_never = (Tex){.key = {0x200000}, .t = {{16 * M}}, .alloc_bytes = 16 * M, .wr_fence = 5, .gpu_frame = 0,
                          .pub = {.gpu_owned = 1}};
    static Tex *order[] = {&kept_age600, &dropped_age601, &kept_16m, &dropped_16m, &kept_dirty, &dropped_never};
    for (unsigned i = 0; i < sizeof order / sizeof *order; i++) release(order[i]);
    static Tex *vals[] = {&w, NULL};
    by_key.vals = vals, by_key.n = by_key.cap = 1;
    if (!rel_keep(&kept_age600, 1000) || rel_keep(&dropped_age601, 1000) ||
        !rel_keep(&kept_16m, 1000) || !rel_keep(&kept_dirty, 1000) || rel_keep(&dropped_never, 1000)) {
        puts("rel_keep answered otherwise than the frame and dirty rules say"); fails++;
    }
    if (!tex_overwritten_on()) { puts("the overwritten drop did not come on with the key set"); fails++; }
    drop_overwritten_if_due(tex_released_cap(), 0);
    if (kept_age600.dropped) { puts("age 600 was dropped"); fails++; }
    if (kept_16m.dropped) { puts("16 MiB was dropped"); fails++; }
    if (kept_dirty.dropped) { puts("a dirty recent small release was dropped"); fails++; }
    if (!dropped_age601.dropped) { puts("age 601 stayed"); fails++; }
    if (!dropped_16m.dropped) { puts("16 MiB + 8 stayed"); fails++; }
    if (!dropped_never.dropped) { puts("an entry the GPU never wrote stayed"); fails++; }
    expect_u64((uint64_t)destroy_calls, 3, "destroy calls");
    expect_u64(ov_drop_b, 2 * 16 * M + 8 + 16 * M, "ov_drop_b");
    expect_u64(ov_drop_n, 3, "ov_drop_n");
    return fails;
}
""")


def test_recreatable_dropped_by_cap_sweep_first(tmp_path) -> None:
    # sweep_released's cap sweep takes the oldest recreatable ones first, at most PRESSURE_STEP of them, and
    # drop_overwritten skips a recreatable release even when a newer write covers it (its mirror comes back).
    run_probe(tmp_path, TEX_FAKE + part("rel") + part("cap") + part("over") + part("drop") + part("sweep") + r"""
static int fails;
static void expect_u64(uint64_t got, uint64_t want, const char *what) {
    if (got != want) { printf("%s = %llu, want %llu\n", what, (unsigned long long)got, (unsigned long long)want); fails++; }
}
int main(void) {
    enum { M = 1024 * 1024, KB = 1024 };
    cfg_next = "4";
    gfx_counters.frames = 1000;
    static Tex w, last, extra;
    static Tex rec[40];   // 40 recreatable releases of 1 MiB, the oldest first: 40 MiB against the 4 MiB cap
    w = (Tex){.key = {0x300000}, .t = {{M}}, .wr_fence = 10};
    last = (Tex){.key = {0x300000}, .t = {{256 * KB}}, .alloc_bytes = 256 * KB, .wr_fence = 12,
                 .pub = {.gpu_owned = 1}};   // the GPU wrote it last, after w: not recreatable, and w's fence is older
    for (int i = 0; i < 40; i++) {
        rec[i] = (Tex){.key = {0x500000 + (uint64_t)i * M}, .t = {{M}}, .alloc_bytes = M,
                       .wr_fence = 5, .pub = {.mirrored = 1}};
        release(&rec[i]);
    }
    release(&last);
    static Tex *vals[] = {&w, NULL};
    by_key.vals = vals, by_key.n = by_key.cap = 1;
    sweep_released();   // the step cuts the pass at 32: rec[0..31] go, the byte total is still over the cap
    for (int i = 0; i < 32; i++) if (!rec[i].dropped) { printf("recreatable %d stayed\n", i); fails++; }
    for (int i = 32; i < 40; i++) if (rec[i].dropped) { printf("recreatable %d went past the step\n", i); fails++; }
    if (last.dropped) { puts("the GPU-written release went in the count sweep"); fails++; }
    expect_u64((uint64_t)nreleased, 9, "nreleased");
    expect_u64(rel_own_bytes, 8 * M + 256 * KB, "rel_b");
    // Now over the cap again, with a recreatable release a newer write covers: only drop_overwritten could take
    // it, and it must skip it.
    extra = (Tex){.key = {0x300000}, .t = {{8 * M}}, .alloc_bytes = 8 * M, .wr_fence = 5, .pub = {.mirrored = 1}};
    release(&extra);
    expect_u64(rel_own_bytes, 8 * M + 256 * KB + 8 * M, "rel_b with the extra");
    drop_overwritten_if_due(tex_released_cap(), 0);
    if (extra.dropped) { puts("a recreatable release was dropped by drop_overwritten"); fails++; }
    expect_u64((uint64_t)destroy_calls, 32, "destroy calls");
    expect_u64(ov_drop_n, 0, "ov_drop_n");   // the drop ran (the gate was open) and found nothing to drop
    expect_u64(ov_drop_b, 0, "ov_drop_b");
    expect_u64(ov_searched_at, rel_own_bytes, "ov_searched_at");
    expect_u64(ov_last_frame, 1000, "ov_last_frame");
    return fails;
}
""")


def test_rel_own_bytes_accounting(tmp_path) -> None:
    # rel_own_bytes follows release, takeback, destroy and the ASTC remake: a released entry's remake moves the
    # total by new - old, a live entry's leaves it alone, and rel_unlink clamps at 0.
    run_probe(tmp_path, TEX_FAKE + part("rel") + part("remake") + r"""
static int fails;
static void expect_u64(uint64_t got, uint64_t want, const char *what) {
    if (got != want) { printf("%s = %llu, want %llu\n", what, (unsigned long long)got, (unsigned long long)want); fails++; }
}
int main(void) {
    enum { M = 1024 * 1024 };
    cfg_next = "256";
    static Tex a, b, live;
    a = (Tex){.key = {0x1000}, .t = {{2 * M}}, .alloc_bytes = 2 * M};
    b = (Tex){.key = {0x2000}, .t = {{4 * M}}, .alloc_bytes = 4 * M};
    live = (Tex){.key = {0x3000}, .t = {{2 * M}}, .alloc_bytes = 2 * M};
    release(&a), release(&b);
    expect_u64(rel_own_bytes, 6 * M, "rel_b after the releases");
    a.released = 0, nreleased--;   // the takeback: the game names it again, released clears, then the bytes leave
    rel_unlink(&a);
    expect_u64(rel_own_bytes, 4 * M, "rel_b after the takeback");
    release(&a);
    destroy_tex(&a);   // a released entry destroyed goes through rel_unlink, as the real destroy_tex does
    expect_u64(rel_own_bytes, 4 * M, "rel_b after the destroy");
    b.alloc_bytes = 1 * M;   // the remake: the new image is smaller, vk_astc_bc1.c wrote alloc_bytes already
    astc_reformat_done(&b, NULL, 4 * M);
    expect_u64(rel_own_bytes, 1 * M, "rel_b after the released remake");
    astc_reformat_done(&live, NULL, 2 * M);   // a live entry is not in the released total at all
    expect_u64(rel_own_bytes, 1 * M, "rel_b after the live remake");
    rel_own_bytes = 1 * M, b.alloc_bytes = 4 * M;   // the clamp: unlinking more than the total holds
    rel_unlink(&b);
    expect_u64(rel_own_bytes, 0, "rel_b clamped at 0");
    return fails;
}
""")


def cap_probe(tmp_path, mb, ov, want_gone, what, cap_want=None, over_want=None, ps5=False) -> None:
    """One scenario per probe: tex_released_cap and tex_overwritten_on cache their answer on the first call,
    so a probe process can only test the config it boots with. mb/ov: None for unset, a C string literal for
    set; cap_want/over_want: assert the cached helper answers directly before the sweep."""
    fake_and_parts = TEX_FAKE.replace(
        'static const char *cfg_get(const char *k) { (void)k; return cfg_next; }',
        'static const char *cfg_ov_next;\n'
        'static const char *cfg_get(const char *k) { (void)k; return !strcmp(k, "DKB_TEX_OVERWRITTEN") ? cfg_ov_next : cfg_next; }'
    ) + part("rel") + part("cap") + part("over") + part("drop") + part("sweep")
    body = r"""
static int fails;
int main(void) {
    enum { M = 1024 * 1024 };
    const char *what = "%WHAT%";
    cfg_next = %MB%;
    cfg_ov_next = %OV%;
    gfx_counters.frames = 1000;
    %ASSERTS%
    static Tex w, cover[40];
    w = (Tex){.key = {0x100000}, .t = {{320 * M}}, .wr_fence = 10};
    for (int i = 0; i < 40; i++) {   // 40 unmirrored releases of 8 MiB, all under w: 320 MiB over any small cap
        cover[i] = (Tex){.key = {0x100000 + (uint64_t)i * 8 * M}, .t = {{8 * M}}, .alloc_bytes = 8 * M, .wr_fence = 5};
        release(&cover[i]);
    }
    static Tex *vals[] = {&w, NULL};
    by_key.vals = vals, by_key.n = by_key.cap = 1;
    sweep_released();
    int gone = 0;
    for (int i = 0; i < 40; i++) gone += cover[i].dropped;
    if (gone != %WANT%) { printf("%s: %d releases went, want %WANT%\n", what, gone); fails++; }
    if (gone) {   // the drop ran: its totals say the same, and the search marks stand where it left them
        if (ov_drop_n != (uint64_t)gone || ov_drop_b != (uint64_t)gone * 8 * M) {
            printf("%s: ov_drop_n %llu ov_drop_b %llu\n", what, (unsigned long long)ov_drop_n,
                   (unsigned long long)ov_drop_b);
            fails++;
        }
        if (ov_searched_at != rel_own_bytes || ov_last_frame != gfx_counters.frames) {
            puts("the search marks did not land where the drop left them");
            fails++;
        }
    }
    return fails;
}
"""
    c_str = lambda v: "NULL" if v is None else '"' + v + '"'
    body = (body.replace("%MB%", c_str(mb)).replace("%OV%", c_str(ov)).replace("%WANT%", str(want_gone))
                .replace("%WHAT%", what))
    if cap_want is None and over_want is None:
        body = body.replace("%ASSERTS%", "")
    else:
        cap_want = "0" if cap_want is None else cap_want
        over_want = "0" if over_want is None else over_want
        body = body.replace("%ASSERTS%", rf"""
    if (tex_released_cap() != ({cap_want})) {{ printf("cap = %llu, want {cap_want}\n", (unsigned long long)tex_released_cap()); fails++; }}
    if (tex_overwritten_on() != ({over_want})) {{ printf("overwritten = %d, want {over_want}\n", tex_overwritten_on()); fails++; }}
""")
    run_probe(tmp_path, fake_and_parts + body, cc_args=["-DDKB_PS5=1"] if ps5 else ())


def test_off_literals_and_defaults(tmp_path) -> None:
    # DKB_TEX_RELEASED_MB=0 turns the cap off on every host (the release path of drop_overwritten included) and
    # unset means off on this host; an out-of-range or non-numeric MiB value falls back to the default (off
    # here, 256 MiB on the PS5 build, probed below); DKB_TEX_OVERWRITTEN=0 turns the overwritten drop off
    # while =1 leaves it on. One probe per scenario: both helpers cache their answer on the first call.
    for mb, ov, want, cap_want, over_want, what in [
        ("0", "1", 0, "0", "1", "DKB_TEX_RELEASED_MB=0 turns the cap off"),
        (None, "1", 0, "0", "1", "unset means off on this host"),
        ("9999", "1", 0, "0", "1", "MiB past 4096 falls back to the default (off here)"),
        ("12abc", "1", 0, "0", "1", "a non-number falls back to the default (off here)"),
        ("4", "0", 0, None, None, "DKB_TEX_OVERWRITTEN=0 turns the overwritten drop off"),
        ("4", "1", 40, None, None, "cap and drop on: every covered release goes"),
    ]:
        cap_probe(tmp_path, mb, ov, want, what, cap_want, over_want)


def test_ps5_defaults(tmp_path) -> None:
    # The configuration the console ships with, compiled with DKB_PS5: the cap defaults to 256 MiB and the
    # overwritten drop to on with no key at all, the literal 0 still turns each off, 4096 is the inclusive top
    # of the range, and out-of-range or negative values fall back to the 256 MiB default. The first probe runs
    # the default end to end: 320 MiB of covered releases against the 256 MiB cap go until the cap holds
    # (320 - 256 = 64 MiB, exactly 8 of the 8 MiB releases).
    cap_probe(tmp_path, None, None, 8, "PS5 defaults: the 256 MiB cap takes covered releases until it holds",
              cap_want="256ull << 20", over_want="1", ps5=True)
    cap_probe(tmp_path, "0", "0", 0, "PS5: the literal 0 turns the cap and the drop off",
              cap_want="0", over_want="0", ps5=True)
    cap_probe(tmp_path, "4096", "1", 0, "PS5: 4096 MiB is the inclusive top of the range",
              cap_want="4096ull << 20", over_want="1", ps5=True)
    cap_probe(tmp_path, "9999", "1", 8, "PS5: MiB past 4096 falls back to the 256 MiB default",
              cap_want="256ull << 20", over_want="1", ps5=True)
    cap_probe(tmp_path, "-5", "1", 8, "PS5: a negative MiB falls back to the 256 MiB default",
              cap_want="256ull << 20", over_want="1", ps5=True)


def test_gpu_dirty_protected_and_non_ps5_latch(tmp_path) -> None:
    # A gpu_dirty mirrored texture (large/old) is skipped by drop_overwritten
    # so a pending write-back is never dropped. An empty key latches at 0 (no re-log) on non-PS5.
    run_probe(tmp_path, TEX_FAKE + part("rel") + part("cap") + part("over") + part("drop") + r"""
static int fails;
int main(void) {
    enum { M = 1024 * 1024 };
    cfg_next = "4";
    gfx_counters.frames = 1000;
    static Tex w, dirty_old_big;
    w = (Tex){.key = {0x200000}, .t = {{64 * M}}, .wr_fence = 10};
    dirty_old_big = (Tex){.key = {0x200000}, .t = {{32 * M}}, .alloc_bytes = 32 * M, .wr_fence = 5,
                          .gpu_frame = 100, .gpu_dirty = 1, .pub = {.mirrored = 1, .gpu_owned = 1}};
    release(&dirty_old_big);
    static Tex *vals[] = {&w, NULL};
    by_key.vals = vals, by_key.n = by_key.cap = 1;
    if (!tex_overwritten_on()) { puts("the overwritten drop did not come on"); fails++; }
    drop_overwritten_if_due(tex_released_cap(), 0);
    if (dirty_old_big.dropped || ov_drop_n != 0) { puts("gpu_dirty mirrored entry was dropped"); fails++; }
    return fails;
}
""")
    fake_and_parts = TEX_FAKE.replace(
        'static const char *cfg_get(const char *k) { (void)k; return cfg_next; }',
        'static const char *cfg_get(const char *k) { (void)k; return ""; }'
    ) + part("rel") + part("over")
    run_probe(tmp_path, fake_and_parts + r"""
static int fails;
int main(void) {
    int a = tex_overwritten_on();
    int b = tex_overwritten_on();
    if (a != 0 || b != 0 || n_log != 1) {
        printf("empty latch: a=%d b=%d n_log=%u\n", a, b, n_log);
        fails++;
    }
    return fails;
}
""")


def test_sweep_pressure_wiring() -> None:
    # The overwritten rule in sweep_pressure must not be held back by the budget path: it stands right after the
    # rel_head/tex_frozen check and before the `submit_epoch & 7` return, on its own 64-submit cadence, so a
    # build with DKB_TEX_VRAM_PRESSURE=0 or a quiet budget still gets it.
    src = (RUNTIME / "vk_texture.c").read_text()
    body = extract(src, "static void sweep_pressure(void) {")
    at = body.index("if (!rel_head || tex_frozen) return;")
    drop_at = body.index("drop_overwritten_if_due(cap, 0);")
    budget_at = body.index("if (!vram_pressure || submit_epoch & 7) return;")
    assert at < drop_at < budget_at, "the overwritten rule is not between the head check and the budget check"
    gate = "if (tex_overwritten_on() && cap > 0 && rel_own_bytes > cap && !(submit_epoch & 63))"
    assert gate in body[drop_at - 300:drop_at], "the pressure call site lost its gate or its 64-submit cadence"
    assert "if (!vram_pressure || submit_epoch & 7) return;   // the budget query every 8 submits" in body
    # The release-path call keeps its own gate (the cap and the key, no epoch cadence).
    rel = extract(src, "static void sweep_released(void) {")
    assert "if (tex_overwritten_on() && cap > 0 && rel_own_bytes > cap) drop_overwritten_if_due(cap, 1);" in rel


def test_vma_block_mb_parse(tmp_path) -> None:
    # Digits only; 0 keeps the VMA's own default whatever the build's default is; ill-formed or out of
    # the 1..256 range falls back to the default passed in.
    parse = extract((RUNTIME / "vk_device.c").read_text(), "static VkDeviceSize vma_block_mb(")
    run_probe(tmp_path, r"""
#include <stdio.h>
typedef unsigned long long VkDeviceSize;
""" + parse + r"""
static int fails;
static void check(const char *s, VkDeviceSize deflt, VkDeviceSize want) {
    VkDeviceSize got = vma_block_mb(s, deflt);
    if (got != want) {
        printf("vma_block_mb(%s, %llu) = %llu, want %llu\n", s ? s : "(null)",
               (unsigned long long)deflt, (unsigned long long)got, (unsigned long long)want);
        fails++;
    }
}
int main(void) {
    check(NULL, 16, 16); check(NULL, 0, 0); check("", 16, 16);
    check("0", 16, 0);                       // 0 = the VMA's own default, not the build's
    check("1", 0, 1); check("16", 0, 16); check("256", 0, 256); check("016", 0, 16); check("000", 0, 0);
    check("257", 16, 16); check("999", 0, 0);
    check("-1", 16, 16); check("+1", 16, 16); check("1.5", 16, 16); check("0x10", 16, 16);
    check("abc", 16, 16); check(" 16", 16, 16); check("16 ", 16, 16);
    check("99999999999999999999", 16, 16);   // 20 digits: out of range, not an overflow
    return fails;
}
""")


def test_ps5_default_is_16_and_elsewhere_0(tmp_path) -> None:
    # The default block out of vk_device.c's create_device: 16 MiB under DKB_PS5, the VMA's default
    # (0) everywhere else.
    dev = (RUNTIME / "vk_device.c").read_text()
    m = re.search(r"#if defined\(DKB_PS5\)\s*VkDeviceSize vma_block_deflt", dev)
    assert m, "no DKB_PS5 default block for the VMA block size in vk_device.c"
    at = m.start()
    block = dev[at:dev.index("#endif", at) + 6]
    for cc_args, want in ((("-DDKB_PS5=1",), 16), ((), 0)):
        run_probe(tmp_path, r"""
typedef unsigned long long VkDeviceSize;
int main(void) {
""" + block + r"""
    return vma_block_deflt == """ + str(want) + r""" ? 0 : 1;
}
""", cc_args=cc_args)


def test_block_size_follows_the_key(tmp_path) -> None:
    # vk_headroom.c's block_size reads the same value the allocator got (vk_device.c's accessor): with
    # the key at 0 it is today's fixed 256 MiB, with 16 it is 16 MiB, small heaps keep an eighth.
    body = extract((RUNTIME / "vk_headroom.c").read_text(), "static VkDeviceSize block_size(")
    run_probe(tmp_path, r"""
#include <stdio.h>
#include <stdint.h>
typedef unsigned long long VkDeviceSize;
typedef struct { unsigned heapIndex; } MemType;
typedef struct { VkDeviceSize size; unsigned flags; } MemHeap;
typedef struct { MemHeap memoryHeaps[3]; MemType memoryTypes[3]; } MemProps;
typedef struct { MemProps mem_props; } VkCtx;
#define HR_SMALL_HEAP (1ull << 30)
static VkDeviceSize key_bytes;
static VkDeviceSize vk_vma_block_bytes(void) { return key_bytes; }
""" + body + r"""
static int fails;
static void check(VkDeviceSize heap_size, VkDeviceSize key, VkDeviceSize want) {
    VkCtx c;
    c.mem_props.memoryHeaps[0] = (MemHeap){heap_size, 2};
    c.mem_props.memoryHeaps[1] = (MemHeap){0, 0};
    c.mem_props.memoryTypes[0] = (MemType){0};
    c.mem_props.memoryTypes[1] = (MemType){1};
    key_bytes = key;
    VkDeviceSize got = block_size(&c, 0);
    if (got != want) {
        printf("block_size(heap %llu, key %llu) = %llu, want %llu\n", (unsigned long long)heap_size,
               (unsigned long long)key, (unsigned long long)got, (unsigned long long)want);
        fails++;
    }
}
int main(void) {
    check(8ull << 30, 0, 256ull << 20);      // OFF literal: today's fixed VMA default
    check(8ull << 30, 16ull << 20, 16ull << 20);
    check(8ull << 30, 1ull << 20, 1ull << 20);
    check(1ull << 30, 16ull << 20, (1ull << 30) / 8);   // a small heap keeps an eighth either way
    return fails;
}
""")


def test_wiring_and_boot_line() -> None:
    dev = (RUNTIME / "vk_device.c").read_text()
    # The field comes from the one source (the file's static the accessor returns), so the key at 0
    # leaves today's zero field byte for byte.
    m = re.search(r"\.preferredLargeHeapBlockSize = (\w+)", dev)
    assert m, "VmaAllocatorCreateInfo has no preferredLargeHeapBlockSize"
    assert m.group(1) == "g_vma_block_bytes"
    # One boot line that says the value in use, next to the allocator it configures.
    at = dev.index('vma_block_mb(cfg_get("DKB_VMA_BLOCK_MB")')
    assert "rt_log(" in dev[at:dev.index("VmaAllocatorCreateInfo", at)]
    head = (RUNTIME / "vk_headroom.c").read_text()
    assert "vk_vma_block_bytes()" in head[head.index("static VkDeviceSize block_size("):]


def test_cfg_keys_registered() -> None:
    cfg = (RUNTIME / "cfg.c").read_text(encoding="utf-8")
    known = cfg[cfg.index("static const char *const known[] = {"):]
    known = known[:known.index("};")]
    for key in ("TEX_RELEASED_MB", "TEX_OVERWRITTEN", "VMA_BLOCK_MB"):
        assert f'"{key}"' in known, key
        assert f'{{"{key}", "performance"}}' in cfg, key
