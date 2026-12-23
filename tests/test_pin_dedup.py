"""Host tests for DKB_PIN_DEDUP: texture pins shared by content in tex_pin (no device).

DKB_PIN_DEDUP keys the pin table by the texture's content instead of its initialization serial, so the transient
textures the game finalizes and initializes again every frame share one host copy. The literal 0 turns it off
(on by default on the PS5 build, off unless set elsewhere); off, the key is the serial, as before. The real
tex_pin, pin_val_key_init, pin_dedup_init and pin_stats_line are compiled here against the real nvn_hmap.h.
"""

import shutil
import subprocess
from pathlib import Path
from unittest import SkipTest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "third_party/dkb-pc-recomp/runtime"

PIN_FAKE = r"""
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "nvn_hmap.h"   // the real table

// The layout types of nvn_obj.h, verbatim apart from the comments: the key's memcmp covers the descriptor
// bit for bit, so the fake must pack it the way the real one does.
typedef struct {
    int target, format, flags, samples;
    uint32_t width, height, depth, levels, stride;
    signed int pkg_block_h:8; unsigned int swizzle_r:3,swizzle_g:3,swizzle_b:3,swizzle_a:3,swizzle_pad:12;
} nvn_texdesc;
typedef struct { uint64_t size, layer_size; uint32_t align, layers, bpb; unsigned tileH, tileD; } nvn_texlayout;
typedef struct { uint32_t magic, flags; uint8_t *mem; uint64_t size; uint8_t *game_mem, *host; uint64_t span; } pool_t;
typedef struct {
    uint32_t magic; nvn_texdesc d; uint8_t has_layout, layout[8];
    nvn_texlayout L; uint8_t *mem; pool_t *pool; int64_t off;
    uint64_t serial;
} tex_t;
typedef tex_t NVNtexture;   // tex_pin casts the handle to it

typedef int PlatMutex;
#define PLAT_MUTEX_INIT 0
__attribute__((unused)) static void plat_mutex_lock(PlatMutex *m) { (void)m; }
__attribute__((unused)) static void plat_mutex_unlock(PlatMutex *m) { (void)m; }
__attribute__((unused)) static void plat_mutex_lock_shared(PlatMutex *m) { (void)m; }
__attribute__((unused)) static void plat_mutex_unlock_shared(PlatMutex *m) { (void)m; }
__attribute__((unused)) static const char *cfg_next;
__attribute__((unused)) static const char *cfg_get(const char *k) { (void)k; return cfg_next; }
__attribute__((unused)) static char lines[8][512];
__attribute__((unused)) static unsigned nlines;
__attribute__((unused)) static void rt_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(lines[nlines++ % 8], sizeof *lines, fmt, ap);
    va_end(ap);
}
__attribute__((unused)) static void rt_fatal(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    exit(9);
}
__attribute__((unused)) static pool_t the_pool, other_pool;
__attribute__((unused)) static uint8_t storage[4096];
__attribute__((unused)) static tex_t make_tex(void) {
    tex_t t;
    memset(&t, 0, sizeof t);
    t.d.target = 1, t.d.format = 0x25, t.d.flags = 0, t.d.samples = 1;
    t.d.width = 256, t.d.height = 256, t.d.depth = 1, t.d.levels = 1, t.d.stride = 1024;
    t.mem = storage, t.pool = &the_pool, t.off = 64;
    return t;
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


def pin_parts() -> str:
    """The real pin block, from the table's declaration through tex_pin."""
    return extract((RUNTIME / "nvn_api_cmd.c").read_text(), "static PlatMutex pin_lock",
                   "plat_mutex_unlock(&pin_lock);\n    return r;")


def test_off_literal_thousand_distinct_serials(tmp_path) -> None:
    # DKB_PIN_DEDUP=0: pins are keyed by serial, so a thousand objects holding the same content make a thousand
    # copies, and each returns its own serial.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "0";
    for (int i = 0; i < 1000; i++) {
        tex_t t = make_tex();
        t.serial = (uint64_t)i + 1;
        const tex_t *r = tex_pin(&t);
        if (!r || r->serial != t.serial) { printf("cycle %d: the copy is missing or carries another serial\n", i); fails++; }
    }
    if (pins.n != 1000 || g_pin_live != 1000 || g_pin_misses != 1000 || g_pin_hits != 0) {
        printf("pins.n %u live %llu misses %llu hits %llu\n", pins.n, (unsigned long long)g_pin_live,
               (unsigned long long)g_pin_misses, (unsigned long long)g_pin_hits);
        fails++;
    }
    if (strcmp(lines[0], "nvn: texture pin dedup: by serial (DKB_PIN_DEDUP)")) {
        printf("boot line: %s\n", lines[0]);
        fails++;
    }
    nvn_pin_stats_log(600);
    if (!strstr(lines[1], "pin-stats: frame=600 dedup=0 live=1000 ")) {
        printf("stats line: %s\n", lines[1]);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])


def test_on_thousand_cycles_share_one_copy(tmp_path) -> None:
    # DKB_PIN_DEDUP=1: a thousand Finalize+Initialize cycles of one content (fresh serials, as the game's
    # transient textures re-initialize) file under one key: the first pins, the other 999 hit the same copy.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "1";
    const tex_t *first = NULL;
    for (int i = 0; i < 1000; i++) {
        tex_t t = make_tex();   // the same content each time
        t.serial = (uint64_t)i + 1;
        const tex_t *r = tex_pin(&t);
        if (!i) first = r;
        else if (r != first) { printf("cycle %d handed out another copy\n", i); fails++; }
    }
    if (pins.n != 1 || g_pin_live != 1 || g_pin_misses != 1 || g_pin_hits != 999) {
        printf("pins.n %u live %llu misses %llu hits %llu\n", pins.n, (unsigned long long)g_pin_live,
               (unsigned long long)g_pin_misses, (unsigned long long)g_pin_hits);
        fails++;
    }
    if (strcmp(lines[0], "nvn: texture pin dedup: content-interned (DKB_PIN_DEDUP)")) {
        printf("boot line: %s\n", lines[0]);
        fails++;
    }
    char want[256];
    snprintf(want, sizeof want, "pin-stats: frame=600 dedup=1 live=1 bytes=%llu hits=999 misses=1",
             (unsigned long long)(sizeof(tex_t)));
    nvn_pin_stats_log(600);
    if (strcmp(lines[1], want)) { printf("got  %s\nwant %s\n", lines[1], want); fails++; }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])


def test_distinct_content_distinct_entries(tmp_path) -> None:
    # mem, a descriptor field, the pool, the offset and the captured layout bytes each make their own entry; the
    # same content twice (through two objects, different serials) shares the first copy.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "1";
    static const uint8_t layout_a[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    tex_t base = make_tex();
    base.serial = 1;
    const tex_t *r0 = tex_pin(&base);
    const tex_t *r[5];
    const char *what[5] = {"mem", "d.format", "pool", "off", "layout"};
    for (int i = 0; i < 5; i++) {
        tex_t v = base;
        v.serial = (uint64_t)i + 2;
        switch (i) {
        case 0: v.mem = storage + 8; break;
        case 1: v.d.format = 0x26; break;
        case 2: v.pool = &other_pool; break;
        case 3: v.off = 128; break;
        case 4: v.has_layout = 1; memcpy(v.layout, layout_a, 8); break;
        }
        r[i] = tex_pin(&v);
        if (r[i] == r0) { printf("%s: the variant shares the base copy\n", what[i]); fails++; }
        for (int j = 0; j < i; j++)
            if (r[i] == r[j]) { printf("%s: shares %s's copy\n", what[i], what[j]); fails++; }
    }
    tex_t again = base;   // the same content through another object: the same entry
    again.serial = 99;
    const tex_t *r9 = tex_pin(&again);
    if (r9 != r0) { puts("the same content made a second entry"); fails++; }
    if (pins.n != 6 || g_pin_misses != 6 || g_pin_hits != 1) {
        printf("pins.n %u misses %llu hits %llu\n", pins.n, (unsigned long long)g_pin_misses,
               (unsigned long long)g_pin_hits);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])


def test_swizzle_pad_and_unused_layout_normalize(tmp_path) -> None:
    # swizzle_pad is not part of the content, and neither are the layout bytes of a builder without a layout:
    # dirty values of either normalize to the same entry, while captured layout bytes (has_layout 1) still do.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "1";
    static const uint8_t dirty_a[8] = {0xAA, 0xAA, 0xAA, 0xAA, 0xAA, 0xAA, 0xAA, 0xAA};
    static const uint8_t dirty_b[8] = {0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55, 0x55};
    static const uint8_t lay_a[8] = {1, 0, 0, 0, 0, 0, 0, 0};
    static const uint8_t lay_b[8] = {2, 0, 0, 0, 0, 0, 0, 0};
    tex_t a = make_tex();
    a.serial = 1, a.has_layout = 0, a.d.swizzle_pad = 0xABC;
    memcpy(a.layout, dirty_a, 8);
    const tex_t *r1 = tex_pin(&a);
    tex_t b = make_tex();
    b.serial = 2, b.has_layout = 0, b.d.swizzle_pad = 0x999;
    memcpy(b.layout, dirty_b, 8);
    const tex_t *r2 = tex_pin(&b);
    if (r1 != r2) { puts("a dirty swizzle_pad and dirty unused layout bytes made a second entry"); fails++; }
    tex_t c = make_tex();
    c.serial = 3, c.has_layout = 1, c.d.swizzle_pad = 0xABC;
    memcpy(c.layout, lay_a, 8);
    const tex_t *r3 = tex_pin(&c);
    tex_t d = make_tex();
    d.serial = 4, d.has_layout = 1, d.d.swizzle_pad = 0x999;
    memcpy(d.layout, lay_b, 8);
    const tex_t *r4 = tex_pin(&d);
    if (r3 == r4) { puts("captured layout bytes did not distinguish two entries"); fails++; }
    tex_t e = make_tex();
    e.serial = 5, e.has_layout = 1, e.d.swizzle_pad = 0x111;   // dirty pad again, same captured bytes
    memcpy(e.layout, lay_a, 8);
    const tex_t *r5 = tex_pin(&e);
    if (r3 != r5) { puts("a dirty swizzle_pad split entries with the same captured layout"); fails++; }
    if (pins.n != 3 || g_pin_live != 3 || g_pin_misses != 3 || g_pin_hits != 2) {
        printf("pins.n %u live %llu misses %llu hits %llu\n", pins.n, (unsigned long long)g_pin_live,
               (unsigned long long)g_pin_misses, (unsigned long long)g_pin_hits);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])


def test_pin_stats_line_511(tmp_path) -> None:
    # The literal format, and the 511-byte contract with every field at its maximum: "[host] ", the line and the
    # newline together stay inside 511, and the line fits the 256-byte buffer it is printed into.
    line = extract((RUNTIME / "nvn_api_cmd.c").read_text(), "static int pin_stats_line(char *buf")
    run_probe(tmp_path, PIN_FAKE + line + r"""
static int fails;
int main(void) {
    char buf[256];
    int n = pin_stats_line(buf, sizeof buf, 600, 1, 42, 999, 1);
    char want[256];
    snprintf(want, sizeof want, "pin-stats: frame=600 dedup=1 live=42 bytes=%llu hits=999 misses=1",
             (unsigned long long)(42 * (uint64_t)sizeof(tex_t)));
    if (strcmp(buf, want)) { printf("got  %s\nwant %s\n", buf, want); fails++; }
    n = pin_stats_line(buf, sizeof buf, ~(uint64_t)0, INT_MIN, ~(uint64_t)0, ~(uint64_t)0, ~(uint64_t)0);
    int total = n + 8;   // "[host] " and the newline that rt_log adds
    if (total > 511) { printf("the line is %d bytes at its maxima, want 511 or fewer\n", total); fails++; }
    if (n >= 256) { printf("the line overflowed its 256-byte buffer (%d)\n", n); fails++; }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])


def test_cfg_key_registered() -> None:
    cfg_text = (RUNTIME / "cfg.c").read_text(encoding="utf-8")
    known_start = cfg_text.index("static const char *const known[] = {")
    known_block = cfg_text[known_start:cfg_text.index("};", known_start)]
    sec_start = cfg_text.index("static const struct { const char *key, *section; } sections[] = {")
    sec_block = cfg_text[sec_start:cfg_text.index("};", sec_start)]
    assert '"PIN_DEDUP"' in known_block, "PIN_DEDUP missing from known[] in cfg.c"
    assert '{"PIN_DEDUP", "performance"}' in sec_block, "PIN_DEDUP is not a performance key in cfg.c"
    nvn_h = (RUNTIME / "nvn_api.h").read_text()
    assert "void nvn_pin_stats_log(uint64_t frame);" in nvn_h, "nvn_pin_stats_log is not declared in nvn_api.h"


def test_ps5_default_on_and_literal_off(tmp_path) -> None:
    # The configuration the console ships with, compiled with DKB_PS5: dedup defaults on with no key at all
    # (the transient textures share one copy), and the literal 0 still pins by serial there.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = NULL;   // DKB_PIN_DEDUP unset: the PS5 build defaults to content-interned
    for (int i = 0; i < 1000; i++) {
        tex_t t = make_tex();
        t.serial = (uint64_t)i + 1;
        tex_pin(&t);
    }
    if (pins.n != 1 || g_pin_live != 1 || g_pin_misses != 1 || g_pin_hits != 999) {
        printf("pins.n %u live %llu misses %llu hits %llu\n", pins.n, (unsigned long long)g_pin_live,
               (unsigned long long)g_pin_misses, (unsigned long long)g_pin_hits);
        fails++;
    }
    if (strcmp(lines[0], "nvn: texture pin dedup: content-interned (DKB_PIN_DEDUP)")) {
        printf("boot line: %s\n", lines[0]);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME), "-DDKB_PS5=1"])
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "0";   // DKB_PIN_DEDUP=0: by serial on the PS5 build too
    for (int i = 0; i < 100; i++) {
        tex_t t = make_tex();
        t.serial = (uint64_t)i + 1;
        tex_pin(&t);
    }
    if (pins.n != 100 || g_pin_live != 100 || g_pin_hits != 0) {
        printf("pins.n %u live %llu hits %llu\n", pins.n, (unsigned long long)g_pin_live,
               (unsigned long long)g_pin_hits);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME), "-DDKB_PS5=1"])


def test_non_ps5_empty_and_on_latch_once(tmp_path) -> None:
    # A raw strcmp("", "0") < 0 must NOT stay negative in pin_mode_ready
    # (which would re-enter exclusive lock and re-log on every pin), and "on" must normalize to 1.
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "";
    for (int i = 0; i < 5; i++) {
        tex_t t = make_tex();
        t.serial = (uint64_t)i + 1;
        tex_pin(&t);
    }
    if (pin_mode_ready != 0 || pins.n != 5 || nlines != 1) {
        printf("empty: mode=%d pins=%u nlines=%u\n", pin_mode_ready, pins.n, nlines);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])
    run_probe(tmp_path, PIN_FAKE + pin_parts() + r"""
#include "nvn_hmap.h"
static int fails;
int main(void) {
    cfg_next = "on";
    for (int i = 0; i < 5; i++) {
        tex_t t = make_tex();
        t.serial = (uint64_t)i + 1;
        tex_pin(&t);
    }
    if (pin_mode_ready != 1 || pins.n != 1 || nlines != 1) {
        printf("on: mode=%d pins=%u nlines=%u\n", pin_mode_ready, pins.n, nlines);
        fails++;
    }
    return fails;
}
""", cc_args=["-I", str(RUNTIME)])

