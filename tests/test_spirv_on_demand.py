"""SPIR-V on demand (DKB_SPIRV_STREAM, DKB_SPIRV_HOLD_MB): the real functions of gfx_shader.c, in a host harness."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import SkipTest

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / "third_party/dkb-pc-recomp/runtime"


def _cc() -> str:
    cc = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
    if not cc:
        raise SkipTest("no host C compiler")
    return cc


def _extract_c_fn(text: str, sig_prefix: str) -> str:
    idx = text.index(sig_prefix)
    brace = text.index("{", idx)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1]
    raise AssertionError(f"unclosed function: {sig_prefix}")


def _extract_block(text: str, start_marker: str, end_marker: str) -> str:
    i = text.index(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]


def test_spirv_stream_lru_reflection_and_concurrency():
    src = (RT / "gfx_shader.c").read_text()
    lru_block = _extract_block(
        src,
        "// ---- on-demand SPIR-V streaming from shader-cache.pack",
        "// Reads <key>.spv and <key>.res.json from the pack",
    )
    fn_acquire = _extract_c_fn(src, "const uint32_t *gfx_shader_spirv_acquire(")
    fn_release = _extract_c_fn(src, "void gfx_shader_spirv_release(")
    fn_fnv = _extract_c_fn(src, "uint64_t gfx_shader_spirv_fnv(")
    fn_gs = _extract_c_fn(src, "uint32_t gfx_shader_gs_input_locs(")
    fn_complete = _extract_c_fn(src, "static int spirv_complete(")

    # Structural invariants on real gfx_shader.c
    load = _extract_c_fn(src, "static GfxShader *disk_load_from(")
    assert load.index("spirv_complete(") < load.index("spv_hold_put(") < load.index("s->spirv = NULL;")
    assert "free(s->reflection);" in src
    assert src.count('s->queried_mask = json_slot_mask(js, "tex_queried") | json_slot_mask(js, "img_queried");') == 1
    assert src.count("v->spv_packed = 0") == 3, "all 3 variant paths (inst_c4, gsfb, gsfb_depth) must clear spv_packed"

    harness = f"""
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DKB_PS5 1
#define GFX_STAGE_GS 3
enum {{ PACK_SPV = 1 }};

typedef pthread_mutex_t PlatMutex;
#define PLAT_MUTEX_INIT PTHREAD_MUTEX_INITIALIZER
static inline void plat_mutex_lock(PlatMutex *m) {{ pthread_mutex_lock(m); }}
static inline void plat_mutex_unlock(PlatMutex *m) {{ pthread_mutex_unlock(m); }}
static inline int64_t plat_inc64(volatile int64_t *p) {{ return __atomic_add_fetch(p, 1, __ATOMIC_RELAXED); }}

static int g_cfg_stream = 1;
static const char *g_cfg_hold;
static const char *cfg_get(const char *k) {{
    if (!strcmp(k, "DKB_SPIRV_STREAM")) return g_cfg_stream ? "1" : "0";
    if (!strcmp(k, "DKB_SPIRV_HOLD_MB")) return g_cfg_hold;
    return NULL;
}}
static char g_last_log[512];
static void rt_log(const char *fmt, ...) {{ (void)fmt; g_last_log[0] = 'x'; }}

typedef struct GfxShader {{
    uint8_t key[32];
    uint32_t *spirv;
    uint64_t words;
    int stage;
    uint64_t spirv_fnv;
    uint32_t gs_input_locs;
    uint8_t spv_packed;
    uint8_t gs_input_locs_valid;
}} GfxShader;

static int g_blocks_live, g_blocks_max = 1000;
void *dkb_ps5_dmem_block_alloc(size_t n, int64_t *phys) {{
    if (g_blocks_live >= g_blocks_max) return NULL;
    void *p = malloc(n);
    assert(p);
    memset(p, 0xa5, n);   // direct memory comes uncleared
    *phys = (int64_t)(uintptr_t)p;
    g_blocks_live++;
    return p;
}}
int dkb_ps5_dmem_block_free(void *va, size_t n, int64_t phys) {{
    assert(phys == (int64_t)(uintptr_t)va);
    memset(va, 0x5a, n);  // a reader left behind sees rubbish
    free(va);
    g_blocks_live--;
    return 1;
}}

static uint32_t g_spv_store[8][1024];
static uint64_t g_pack_reads;
static uint8_t *pack_read(uint32_t kind, const uint8_t name[32], uint64_t *size) {{
    assert(kind == PACK_SPV);
    unsigned idx = name[0];
    assert(idx < 8);
    __atomic_add_fetch(&g_pack_reads, 1, __ATOMIC_RELAXED);
    size_t bytes = (idx == 7) ? (1024 * 4) : (256 * 4);
    uint8_t *buf = malloc(bytes + 1);
    assert(buf);
    memcpy(buf, g_spv_store[idx], bytes);
    buf[bytes] = 0;
    *size = bytes;
    return buf;
}}

static uint32_t spirv_gs_input_locs(const uint32_t *w, uint64_t words) {{
    assert(w && words >= 1);
    return w[0] ^ 0x55aa55aau;
}}

{fn_complete}
{lru_block}
{fn_acquire}
{fn_release}
{fn_fnv}
{fn_gs}

static GfxShader g_sh[4];
static void *race_worker(void *arg) {{
    unsigned tid = (unsigned)(uintptr_t)arg;
    for (int i = 0; i < 200; i++) {{
        GfxShader *s = &g_sh[(i + tid) % 4];
        uint64_t words = 0;
        int owned = 0;
        const uint32_t *w = gfx_shader_spirv_acquire(s, &words, &owned);
        assert(w && owned == 1 && words == 256);
        assert(memcmp(w, g_spv_store[s->key[0]], 256 * 4) == 0);
        gfx_shader_spirv_release(w, owned);
        if ((i % 50) == 0 && tid == 0) gfx_shader_spirv_prewarm_end();
    }}
    return NULL;
}}

int main(void) {{
    for (unsigned i = 0; i < 8; i++) {{
        // Valid minimal SPIR-V module: 5-word header + (251 or 1019) OpNop (1-word instruction 0x00010000)
        g_spv_store[i][0] = 0x07230203u;
        g_spv_store[i][1] = 0x00010000u;
        g_spv_store[i][2] = 0u;
        g_spv_store[i][3] = 16u + i;
        g_spv_store[i][4] = 0u;
        for (unsigned j = 5; j < 1024; j++)
            g_spv_store[i][j] = 0x00010000u;
    }}

    // 1. Streamed shader basic acquire/release + precomputed fnv & gs_input_locs
    GfxShader s0 = {{0}};
    s0.key[0] = 0;
    s0.words = 256;
    s0.stage = GFX_STAGE_GS;
    s0.spv_packed = 1;
    s0.spirv = NULL;
    s0.spirv_fnv = spirv_fnv_bytes(g_spv_store[0], 256);
    s0.gs_input_locs = spirv_gs_input_locs(g_spv_store[0], 256);
    s0.gs_input_locs_valid = 1;

    uint64_t reads_before = g_pack_reads;
    assert(gfx_shader_spirv_fnv(&s0) == spirv_fnv_bytes(g_spv_store[0], 256));
    assert(gfx_shader_gs_input_locs(&s0) == (g_spv_store[0][0] ^ 0x55aa55aau));
    assert(g_pack_reads == reads_before); // zero pack reloads for precomputed fields!

    // 2. Prewarm LRU active: 1st acquire reloads, 2nd hits LRU
    __atomic_store_n(&spv_lru_active, 1, __ATOMIC_RELEASE);
    uint64_t w0 = 0; int o0 = 0;
    const uint32_t *p0 = gfx_shader_spirv_acquire(&s0, &w0, &o0);
    assert(p0 && o0 == 1 && w0 == 256 && g_pack_reads == reads_before + 1);
    assert(memcmp(p0, g_spv_store[0], 256 * 4) == 0);
    gfx_shader_spirv_release(p0, o0);

    const uint32_t *p1 = gfx_shader_spirv_acquire(&s0, &w0, &o0);
    assert(p1 && o0 == 1 && w0 == 256 && g_pack_reads == reads_before + 1); // LRU hit!
    assert(spv_stream_lru_hits == 1);
    gfx_shader_spirv_release(p1, o0);

    // 3. Eviction under cap: force spv_lru_bytes close to cap and verify older entry evicts
    spv_lru_bytes = SPV_LRU_CAP - 512;
    GfxShader s1 = s0; s1.key[0] = 1; s1.spirv_fnv = spirv_fnv_bytes(g_spv_store[1], 256);
    const uint32_t *p2 = gfx_shader_spirv_acquire(&s1, &w0, &o0);
    assert(p2 && o0 == 1 && spv_lru_bytes <= SPV_LRU_CAP);
    gfx_shader_spirv_release(p2, o0);
    assert(spv_lru_head && spv_lru_head->key[0] == 1);
    assert(spv_lru_tail == spv_lru_head); // s0 evicted cleanly

    // 4. prewarm_end frees LRU and subsequent acquires reload cleanly
    gfx_shader_spirv_prewarm_end();
    assert(spv_lru_active == 0 && spv_lru_head == NULL && spv_lru_tail == NULL && spv_lru_bytes == 0);
    uint64_t r2 = g_pack_reads;
    const uint32_t *p3 = gfx_shader_spirv_acquire(&s0, &w0, &o0);
    assert(p3 && o0 == 1 && g_pack_reads == r2 + 1);
    gfx_shader_spirv_release(p3, o0);

    // 5. Resident / variant shader returns borrowed pointer (*owned == 0)
    GfxShader v = s0;
    v.spirv = g_spv_store[2];
    v.spv_packed = 0;
    const uint32_t *pv = gfx_shader_spirv_acquire(&v, &w0, &o0);
    assert(pv == g_spv_store[2] && o0 == 0 && w0 == 256);
    gfx_shader_spirv_release(pv, o0); // must not free borrowed buffer

    // 6. Refused variant (spirv == NULL, spv_packed == 0) returns NULL, never reloads parent
    GfxShader bad = s0;
    bad.spirv = NULL;
    bad.spv_packed = 0;
    uint64_t r3 = g_pack_reads;
    assert(gfx_shader_spirv_acquire(&bad, &w0, &o0) == NULL && o0 == 0 && g_pack_reads == r3);

    // 6b. Corrupt reload rejection (bad magic, truncated instruction, bad FNV) must never enter LRU
    __atomic_store_n(&spv_lru_active, 1, __ATOMIC_RELEASE);
    GfxShader corrupt = s0;
    corrupt.key[0] = 5;
    corrupt.spirv_fnv = 0;
    g_spv_store[5][0] = 0xdeadbeefu;
    assert(gfx_shader_spirv_acquire(&corrupt, &w0, &o0) == NULL && o0 == 0 && spv_lru_bytes == 0);
    g_spv_store[5][0] = 0x07230203u;
    g_spv_store[5][10] = 0x00000000u; // invalid 0-word instruction
    assert(gfx_shader_spirv_acquire(&corrupt, &w0, &o0) == NULL && o0 == 0 && spv_lru_bytes == 0);
    g_spv_store[5][10] = 0x00010000u;
    corrupt.spirv_fnv = 0x123456789abcdef0ull; // wrong FNV
    assert(gfx_shader_spirv_acquire(&corrupt, &w0, &o0) == NULL && o0 == 0 && spv_lru_bytes == 0);
    gfx_shader_spirv_prewarm_end();

    // 7. Concurrent race test (4 threads x 200 iterations)
    for (unsigned i = 0; i < 4; i++) {{
        g_sh[i] = s0;
        g_sh[i].key[0] = (uint8_t)i;
        g_sh[i].spirv_fnv = spirv_fnv_bytes(g_spv_store[i], 256);
    }}
    __atomic_store_n(&spv_lru_active, 1, __ATOMIC_RELEASE);
    pthread_t th[4];
    for (uintptr_t i = 0; i < 4; i++) assert(pthread_create(&th[i], NULL, race_worker, (void *)i) == 0);
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    gfx_shader_spirv_prewarm_end();

    // 8. Held modules: no pack read at all, and every block goes back at the end
    uint64_t r8 = g_pack_reads;
    spv_hold_put(s0.key, g_spv_store[0], 1024);
    assert(g_blocks_live == 0);                       // outside the prewarm nothing is held
    spv_lru_active = 1;
    for (unsigned i = 0; i < 4; i++) spv_hold_put(g_sh[i].key, g_spv_store[i], 1024), spv_hold_put(g_sh[i].key, g_spv_store[i], 1024);
    assert(spv_hold_items == 4 && g_blocks_live == 1);
    for (unsigned i = 0; i < 4; i++) {{
        const uint32_t *w = gfx_shader_spirv_acquire(&g_sh[i], &w0, &o0);
        assert(w && o0 == 1 && w0 == 256 && !memcmp(w, g_spv_store[i], 1024));
        gfx_shader_spirv_release(w, o0);
    }}
    assert(g_pack_reads == r8);
    const uint32_t *kept = gfx_shader_spirv_acquire(&g_sh[1], &w0, &o0);
    gfx_shader_spirv_prewarm_end();
    assert(g_blocks_live == 0 && !memcmp(kept, g_spv_store[1], 1024));   // a copy outlives the blocks
    gfx_shader_spirv_release(kept, o0);

    // 9. Readers against the end of the prewarm
    spv_lru_active = 1;
    for (unsigned i = 0; i < 4; i++) spv_hold_put(g_sh[i].key, g_spv_store[i], 1024);
    for (uintptr_t i = 0; i < 4; i++) assert(pthread_create(&th[i], NULL, race_worker, (void *)i) == 0);
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    gfx_shader_spirv_prewarm_end();
    assert(g_blocks_live == 0);

    // 10. Block limit, invalid/small config, no memory, and the off switch
    uint8_t *big = calloc(1, 5u << 20);
    for (int round = 0; round < 3; round++) {{
        g_cfg_hold = round == 0 ? "32" : round == 1 ? NULL : "0";
        g_blocks_max = round == 1 ? 1 : 1000;
        spv_lru_active = 1;
        for (unsigned i = 0; i < 12; i++) {{
            uint8_t key[32] = {{9, 0, (uint8_t)i}};
            spv_hold_put(key, big, 5u << 20);
        }}
        if (round == 0) {{
            /* 32 MiB cap reached (2 blocks, 1 MiB tail left in block 2): a small module still fits! */
            assert(g_blocks_live == 2 && !spv_hold_full);
            assert(spv_hold_items == 6);
            uint8_t small_key[32] = {{9, 1, 0}};
            spv_hold_put(small_key, g_spv_store[0], 1024);
            assert(spv_hold_items == 7);
        }} else {{
            assert(g_blocks_live == (round == 1 ? 1 : 0) && spv_hold_full);
            assert(spv_hold_items == 3 * g_blocks_live);
        }}
        uint64_t r = g_pack_reads;
        const uint32_t *w = gfx_shader_spirv_acquire(&g_sh[2], &w0, &o0);
        assert(w && g_pack_reads == r + 1);
        gfx_shader_spirv_release(w, o0);
        gfx_shader_spirv_prewarm_end();
        assert(g_blocks_live == 0 && !spv_hold_full);
    }}
    /* Invalid config falls back to default (32 blocks); small positive MB rounds up to 1 block. */
    g_blocks_max = 1000;
    g_cfg_hold = "abc";
    assert(spv_hold_max_blocks() == 32);
    g_cfg_hold = "8";
    assert(spv_hold_max_blocks() == 1);
    g_cfg_hold = "16mb";
    assert(spv_hold_max_blocks() == 32);
    g_cfg_hold = "0";
    assert(spv_hold_max_blocks() == 0);
    g_cfg_hold = NULL;
    free(big);
    puts("OK");
    return 0;
}}
"""
    cc = _cc()
    with tempfile.TemporaryDirectory() as td:
        cpath = Path(td) / "t.c"
        exe = Path(td) / "t"
        cpath.write_text(harness)
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-pthread", str(cpath), "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True)
        assert out.stdout.strip() == "OK"
    # Also run under ThreadSanitizer when supported on the host compiler.
    with tempfile.TemporaryDirectory() as td:
        cpath = Path(td) / "t.c"
        exe = Path(td) / "t"
        cpath.write_text(harness)
        tsan = subprocess.run([cc, "-O1", "-g", "-fsanitize=thread", "-pthread", str(cpath), "-o", str(exe)],
                              capture_output=True, text=True)
        if tsan.returncode == 0:
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
            assert run.returncode == 0 and run.stdout.strip() == "OK", run.stdout + run.stderr
