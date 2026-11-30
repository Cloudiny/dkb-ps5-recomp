# dkb-ps5-recomp — Phase 3 tests for DualSense 1P/2P, libSceAudioOut 240<->256, VP9 libavcodec, and SDL3 shim.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
BUILD_RUNTIME_SCRIPT = SCRIPTS_DIR / "build_runtime_ps5.py"
BUILD_DKB_SCRIPT = SCRIPTS_DIR / "build_dkb_ps5.py"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME = (_VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")) / "runtime"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
CLANG = TOOLS_DIR / "clang"
LLVM_NM = TOOLS_DIR / "llvm-nm"

VULKAN_ARCHIVE = PROJECT_ROOT / "build" / "libdkbrt_ps5.a"
VULKAN_MANIFEST = PROJECT_ROOT / "build" / "vulkan" / "runtime_manifest.json"
VULKAN_LINK_DIR = PROJECT_ROOT / "build" / "vulkan" / "link_check"
VULKAN_LINK_ELF = VULKAN_LINK_DIR / "link_check.elf"
VULKAN_LINK_MAP = VULKAN_LINK_DIR / "link_check.map"
VULKAN_LINK_RSP = VULKAN_LINK_DIR / "link.rsp"

PHASE3_SOURCES: tuple[str, ...] = (
    "dkb_input_ps5.c",
    "dkb_audio_ps5.c",
    "dkb_video_ps5.c",
    "dkb_sdl_shim.c",
)

STRONG_REQUIRED_SYMBOLS: tuple[str, ...] = (
    "vpx_codec_decode",
    "vpx_codec_vp9_dx",
    "vpx_codec_dec_init_ver",
    "vpx_codec_control_",
    "vpx_codec_get_frame",
    "vpx_codec_destroy",
    "vpx_codec_error",
    "vpx_codec_err_to_string",
    "SDL_Init",
    "SDL_OpenAudioDeviceStream",
    "SDL_PutAudioStreamData",
    "SDL_GetAudioStreamQueued",
    "SDL_GetGamepads",
    "SDL_OpenGamepad",
    "SDL_GetGamepadButton",
    "SDL_GetGamepadAxis",
    "SDL_GetGamepadSensorData",
    "SDL_RumbleGamepad",
    "SDL_PollEvent",
    "text_entry_run",
    "dkb_pad_poll",
    "dkb_pad_set_rumble_timed",
    "dkb_watchdog_start",
    "dkb_fg_bridge_note_frame",
)


def _load_target_flags() -> list[str]:
    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"
    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    return [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]


def _depfile_usr_include_leaks(dep_path: Path) -> list[str]:
    raw = dep_path.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    _, _, rhs = raw.partition(":")
    return [tok for tok in rhs.split() if tok.startswith("/usr/include/")]


def _unresolved_u_imports(elf: Path) -> list[str]:
    exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())
    nm_res = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
        capture_output=True,
        text=True,
        check=True,
    )
    unresolved: list[str] = []
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            sym = parts[1].split("@")[0]
            if sym not in exported:
                unresolved.append(sym)
    return sorted(set(unresolved))


def _archive_symbol_kinds(archive: Path) -> dict[str, set[str]]:
    nm_res = subprocess.run(
        [str(LLVM_NM), "--defined-only", "-g", str(archive)],
        capture_output=True,
        text=True,
        check=True,
    )
    kinds: dict[str, set[str]] = {}
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3:
            _, kind, sym = parts
            kinds.setdefault(sym, set()).add(kind)
    return kinds


def test_phase3_sources_license_hygiene_and_strict_ps5_cross_compile(tmp_path: Path) -> None:
    from test_naming_hygiene import LEGACY_PATTERN

    target_flags = _load_target_flags()
    extra_inc: list[str] = [f"-I{PS5_DIR}", f"-I{PS5_INCLUDE_DIR}"]
    if UPSTREAM_RUNTIME.is_dir():
        extra_inc.extend(
            [
                f"-I{UPSTREAM_RUNTIME}",
                f"-I{UPSTREAM_RUNTIME / 'platform'}",
            ]
        )
    if STAGED_HEADERS_DIR.is_dir():
        extra_inc.extend(["-isystem", str(STAGED_HEADERS_DIR)])

    for name in PHASE3_SOURCES:
        src = PS5_DIR / name
        assert src.is_file(), f"Missing Phase 3 source: {src}"
        text = src.read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: GPL-3.0-or-later" in text, (
            f"{name} missing SPDX-License-Identifier: GPL-3.0-or-later"
        )
        match = LEGACY_PATTERN.search(text)
        assert match is None, f"Legacy token '{match.group(0)}' found in {name}"

        obj = tmp_path / f"{src.stem}.o"
        dep = tmp_path / f"{src.stem}.d"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DDKB_PS5=1",
            "-DDKB_PS5_VULKAN=1",
            *extra_inc,
            "-MD",
            "-MF",
            str(dep),
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"PS5 cross-compile failed for {name} (rc={res.returncode}):\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0
        assert dep.is_file()
        leaks = _depfile_usr_include_leaks(dep)
        assert leaks == [], f"Host /usr/include/ leakage in {name}: {leaks}"

    # Verify dkb_input_ps5.c and dkb_audio_ps5.c also compile standalone in Phase 0 smoke mode (-I ps5 only)
    for smoke_name in ("dkb_input_ps5.c", "dkb_audio_ps5.c"):
        src = PS5_DIR / smoke_name
        obj = tmp_path / f"smoke_{src.stem}.o"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"Phase 0 smoke compile failed for {smoke_name}:\n{res.stdout}\n{res.stderr}"
        )


def test_audio_ring_240_to_256_adapter_bit_exact_on_host(tmp_path: Path) -> None:
    audio_src = PS5_DIR / "dkb_audio_ps5.c"
    assert audio_src.is_file(), f"Missing {audio_src}"

    host_cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert host_cc is not None, "No host C compiler found for audio ring unit test"

    harness_c = tmp_path / "test_audio_ring.c"
    harness_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DKB_PS5_HOST_TEST 1
#include "dkb_audio_ps5.c"

static int16_t gen_sample(uint64_t frame_idx, int ch) {
    /* Deterministic non-repeating pattern covering positive & negative int16 range */
    uint32_t v = (uint32_t)((frame_idx * 131u + (uint64_t)ch * 17389u) ^ (frame_idx >> 3));
    return (int16_t)((v & 0xFFFFu) - 32768u);
}

static int run_chunk_test(uint32_t push_frames, uint32_t iterations) {
    DkbAudioRing ring;
    dkb_audio_ring_init(&ring);

    int16_t *in_buf = (int16_t *)malloc((size_t)push_frames * 2u * sizeof(int16_t));
    int16_t out_grain[256 * 2];
    if (!in_buf) return 1;

    uint64_t pushed_total = 0;
    uint64_t popped_total = 0;
    uint32_t grains_out = 0;

    for (uint32_t it = 0; it < iterations; ++it) {
        for (uint32_t i = 0; i < push_frames; ++i) {
            in_buf[i * 2u + 0u] = gen_sample(pushed_total + i, 0);
            in_buf[i * 2u + 1u] = gen_sample(pushed_total + i, 1);
        }
        uint32_t pushed = dkb_audio_ring_push_s16(&ring, in_buf, push_frames);
        if (pushed != push_frames) {
            fprintf(stderr, "push_frames=%u iter=%u: expected %u pushed, got %u\n",
                    push_frames, it, push_frames, pushed);
            free(in_buf);
            return 2;
        }
        pushed_total += pushed;

        while (dkb_audio_ring_available(&ring) >= 256u) {
            int ok = dkb_audio_ring_pop_grain_256(&ring, out_grain);
            if (!ok) {
                fprintf(stderr, "pop_grain_256 failed when available >= 256\n");
                free(in_buf);
                return 3;
            }
            for (uint32_t i = 0; i < 256u; ++i) {
                int16_t exp_l = gen_sample(popped_total + i, 0);
                int16_t exp_r = gen_sample(popped_total + i, 1);
                if (out_grain[i * 2u + 0u] != exp_l || out_grain[i * 2u + 1u] != exp_r) {
                    fprintf(stderr,
                            "mismatch at push=%u frame=%llu: got (%d,%d) expected (%d,%d)\n",
                            push_frames, (unsigned long long)(popped_total + i),
                            out_grain[i * 2u + 0u], out_grain[i * 2u + 1u], exp_l, exp_r);
                    free(in_buf);
                    return 4;
                }
            }
            popped_total += 256u;
            grains_out++;
        }
    }

    uint32_t rem = dkb_audio_ring_available(&ring);
    if (popped_total + rem != pushed_total) {
        fprintf(stderr, "conservation mismatch: popped=%llu rem=%u pushed=%llu\n",
                (unsigned long long)popped_total, rem, (unsigned long long)pushed_total);
        free(in_buf);
        return 5;
    }

    /* Verify remaining tail frames are also bit-exact */
    if (rem > 0) {
        int16_t tail[256 * 2];
        uint32_t got = dkb_audio_ring_pop_s16(&ring, tail, rem);
        if (got != rem) {
            free(in_buf);
            return 6;
        }
        for (uint32_t i = 0; i < rem; ++i) {
            int16_t exp_l = gen_sample(popped_total + i, 0);
            int16_t exp_r = gen_sample(popped_total + i, 1);
            if (tail[i * 2u + 0u] != exp_l || tail[i * 2u + 1u] != exp_r) {
                free(in_buf);
                return 7;
            }
        }
    }

    if (dkb_audio_ring_available(&ring) != 0u) {
        free(in_buf);
        return 8;
    }

    printf("PASS push=%u iters=%u total=%llu grains=%u rem=%u\n",
           push_frames, iterations, (unsigned long long)pushed_total, grains_out, rem);
    free(in_buf);
    return 0;
}

int main(void) {
    if (dkb_audio_probe_init() != 1) {
        fprintf(stderr, "dkb_audio_probe_init() != 1\n");
        return 10;
    }
    if (dkb_audio_reported_period() != 480) {
        fprintf(stderr, "expected reported period 480, got %d\n", dkb_audio_reported_period());
        return 11;
    }
    int rc = run_chunk_test(240u, 50u);
    if (rc != 0) return rc;
    rc = run_chunk_test(480u, 50u);
    if (rc != 0) return rc;

    /* Test F32 stereo push + clamping + NaN guard + pop_grain_256 */
    DkbAudioRing ring;
    dkb_audio_ring_init(&ring);
    float f32[256 * 2];
    const float nan_val = 0.0f / 0.0f;
    for (uint32_t i = 0; i < 256u; ++i) {
        f32[i * 2u + 0u] = (i == 0) ? 1.5f : (i == 1) ? -1.5f : (i == 2) ? nan_val : 0.5f;
        f32[i * 2u + 1u] = (i == 0) ? -1.0f : (i == 2) ? nan_val : 0.25f;
    }
    if (dkb_audio_ring_push_f32(&ring, f32, 256u, 2) != 256u) return 12;
    int16_t out[256 * 2];
    if (!dkb_audio_ring_pop_grain_256(&ring, out)) return 13;
    if (out[0] != 32767 || out[1] != -32767 || out[2] != -32767 || out[4] != 0 || out[5] != 0) {
        fprintf(stderr, "clamp/NaN check failed: %d %d %d %d %d\n",
                out[0], out[1], out[2], out[4], out[5]);
        return 14;
    }
    printf("PASS f32_clamp\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_audio_ring"
    compile_res = subprocess.run(
        [
            host_cc,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            str(harness_c),
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_res.returncode == 0, (
        f"Host audio ring test compile failed:\n{compile_res.stdout}\n{compile_res.stderr}"
    )

    run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run_res.returncode == 0, (
        f"Host audio ring test failed (rc={run_res.returncode}):\n"
        f"stdout:\n{run_res.stdout}\nstderr:\n{run_res.stderr}"
    )
    assert "PASS push=240 iters=50 total=12000 grains=46 rem=224" in run_res.stdout
    assert "PASS push=480 iters=50 total=24000 grains=93 rem=192" in run_res.stdout
    assert "PASS f32_clamp" in run_res.stdout


def test_vulkan_runtime_links_phase3_peripherals_with_strong_symbols() -> None:
    res = subprocess.run(
        [sys.executable, str(BUILD_RUNTIME_SCRIPT), "--mode", "vulkan", "--link-check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"build_runtime_ps5.py --mode vulkan --link-check failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )

    assert VULKAN_MANIFEST.is_file(), f"Missing {VULKAN_MANIFEST}"
    manifest = json.loads(VULKAN_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["failed_count"] == 0
    compiled_names = {Path(p).name for p in manifest["compiled"]}
    for name in PHASE3_SOURCES:
        assert name in compiled_names, f"Phase 3 TU missing from Vulkan runtime manifest: {name}"

    assert VULKAN_ARCHIVE.is_file()
    sym_kinds = _archive_symbol_kinds(VULKAN_ARCHIVE)
    for sym in STRONG_REQUIRED_SYMBOLS:
        kinds = sym_kinds.get(sym, set())
        assert "T" in kinds, f"Expected STRONG 'T' definition for {sym} in {VULKAN_ARCHIVE}, got {kinds}"
        assert "W" not in kinds, f"Found unexpected WEAK 'W' definition for {sym} in {VULKAN_ARCHIVE}: {kinds}"

    assert VULKAN_LINK_ELF.is_file()
    assert _unresolved_u_imports(VULKAN_LINK_ELF) == []

    # Verify FFmpeg + RADV + zstd + opus + ps5platform are wired into link.rsp and linked
    assert VULKAN_LINK_RSP.is_file()
    rsp_text = VULKAN_LINK_RSP.read_text(encoding="utf-8")
    for required_lib in (
        "libavcodec.a",
        "libdav1d.a",
        "libavutil.a",
        "libvulkan_radeon.ps5.a",
        "libzstd.a",
        "opus_",
        "libps5platform.a",
    ):
        assert required_lib in rsp_text, f"Missing {required_lib} in {VULKAN_LINK_RSP}"

    assert VULKAN_LINK_MAP.is_file()
    map_text = VULKAN_LINK_MAP.read_text(encoding="utf-8", errors="replace")
    assert "libavcodec.a" in map_text, "libavcodec.a objects were not pulled into link_check.elf"
    assert "libavutil.a" in map_text, "libavutil.a objects were not pulled into link_check.elf"

    # Verify real PS5 SDK peripheral imports are present in the linked ELF
    nm_dyn = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(VULKAN_LINK_ELF)],
        capture_output=True,
        text=True,
        check=True,
    )
    dyn_syms = {
        parts[1].split("@")[0]
        for line in nm_dyn.stdout.splitlines()
        if len(parts := line.split()) == 2 and parts[0] == "U"
    }
    for sce_sym in ("scePadReadState", "sceAudioOutOutput", "sceUserServiceGetLoginUserIdList"):
        assert sce_sym in dyn_syms, f"Expected PS5 SDK import {sce_sym} in {VULKAN_LINK_ELF}"


def test_vp9_get_frame_retains_planes_after_null_terminator_on_host(tmp_path: Path) -> None:
    video_src = PS5_DIR / "dkb_video_ps5.c"
    assert video_src.is_file(), f"Missing {video_src}"

    host_cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert host_cc is not None, "No host C compiler found for VP9 frame lifetime unit test"

    harness_c = tmp_path / "test_vp9_lifetime.c"
    harness_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DKB_PS5_HOST_TEST 1
#include "dkb_video_ps5.c"

struct AVCodec { int dummy; };
struct AVCodecContext {
    int queued_frames;
    int next_tag;
};

typedef struct MockAVPacket {
    DkbAVPacketHead head;
} MockAVPacket;

typedef struct MockAVFrame {
    DkbAVFrameHead head;
    uint8_t *owned_buf;
    size_t owned_sz;
    int alive;
    int unref_count;
} MockAVFrame;

const AVCodec ff_vp9_decoder = { 1 };
static int g_frame_allocs = 0;
static int g_frame_frees = 0;

AVCodecContext *avcodec_alloc_context3(const AVCodec *codec) {
    (void)codec;
    return (AVCodecContext *)calloc(1, sizeof(AVCodecContext));
}
int avcodec_open2(AVCodecContext *avctx, const AVCodec *codec, AVDictionary **options) {
    (void)avctx; (void)codec; (void)options;
    return 0;
}
void avcodec_free_context(AVCodecContext **avctx) {
    if (avctx && *avctx) {
        free(*avctx);
        *avctx = NULL;
    }
}
void avcodec_flush_buffers(AVCodecContext *avctx) {
    if (avctx) avctx->queued_frames = 0;
}
void *av_packet_alloc(void) {
    return calloc(1, sizeof(MockAVPacket));
}
void av_packet_unref(void *pkt) {
    MockAVPacket *p = (MockAVPacket *)pkt;
    if (!p) return;
    free(p->head.data);
    memset(&p->head, 0, sizeof(p->head));
}
void av_packet_free(void **pkt) {
    if (pkt && *pkt) {
        av_packet_unref(*pkt);
        free(*pkt);
        *pkt = NULL;
    }
}
int av_new_packet(void *pkt, int size) {
    MockAVPacket *p = (MockAVPacket *)pkt;
    if (!p || size <= 0) return -1;
    p->head.data = (uint8_t *)calloc(1, (size_t)size);
    if (!p->head.data) return -12;
    p->head.size = size;
    return 0;
}
AVFrame *av_frame_alloc(void) {
    g_frame_allocs++;
    return (AVFrame *)calloc(1, sizeof(MockAVFrame));
}
void av_frame_unref(AVFrame *frame) {
    MockAVFrame *mf = (MockAVFrame *)frame;
    if (!mf) return;
    mf->unref_count++;
    if (mf->owned_buf) {
        /* Poison memory before free so any use-after-unref fails immediately. */
        memset(mf->owned_buf, 0xDD, mf->owned_sz);
        free(mf->owned_buf);
        mf->owned_buf = NULL;
        mf->owned_sz = 0;
    }
    memset(&mf->head, 0, sizeof(mf->head));
    mf->alive = 0;
}
void av_frame_free(AVFrame **frame) {
    if (frame && *frame) {
        av_frame_unref(*frame);
        free(*frame);
        *frame = NULL;
        g_frame_frees++;
    }
}
int av_opt_set(void *obj, const char *name, const char *val, int search_flags) {
    (void)obj; (void)name; (void)val; (void)search_flags;
    return 0;
}
int av_opt_set_int(void *obj, const char *name, int64_t val, int search_flags) {
    (void)obj; (void)name; (void)val; (void)search_flags;
    return 0;
}
int av_strerror(int errnum, char *errbuf, size_t errbuf_size) {
    if (errbuf && errbuf_size > 0) {
        snprintf(errbuf, errbuf_size, "err=%d", errnum);
    }
    return 0;
}
void av_log_set_level(int level) { (void)level; }

int avcodec_send_packet(AVCodecContext *avctx, const void *avpkt) {
    if (!avctx || !avpkt) return 0;
    const DkbAVPacketHead *ph = (const DkbAVPacketHead *)avpkt;
    /* First byte encodes how many frames this packet/superframe emits. */
    avctx->queued_frames = (ph->size > 0 && ph->data != NULL) ? (int)ph->data[0] : 1;
    return 0;
}

int avcodec_receive_frame(AVCodecContext *avctx, AVFrame *frame) {
    if (!avctx || !frame || avctx->queued_frames <= 0) {
        return DKB_AVERROR_EAGAIN_LINUX;
    }
    avctx->queued_frames--;
    avctx->next_tag++;
    MockAVFrame *mf = (MockAVFrame *)frame;
    const uint8_t tag = (uint8_t)(0x40 + avctx->next_tag);
    const size_t y_sz = 16u * 16u;
    const size_t uv_sz = 8u * 8u;
    mf->owned_sz = y_sz + uv_sz * 2u;
    mf->owned_buf = (uint8_t *)malloc(mf->owned_sz);
    if (!mf->owned_buf) return DKB_AVERROR_ENOMEM;
    memset(mf->owned_buf, tag, y_sz);
    memset(mf->owned_buf + y_sz, (uint8_t)(tag + 1u), uv_sz);
    memset(mf->owned_buf + y_sz + uv_sz, (uint8_t)(tag + 2u), uv_sz);

    mf->head.data[0] = mf->owned_buf;
    mf->head.data[1] = mf->owned_buf + y_sz;
    mf->head.data[2] = mf->owned_buf + y_sz + uv_sz;
    mf->head.linesize[0] = 16;
    mf->head.linesize[1] = 8;
    mf->head.linesize[2] = 8;
    mf->head.width = 16;
    mf->head.height = 16;
    mf->head.format = DKB_AV_PIX_FMT_YUV420P;
    mf->alive = 1;
    return 0;
}

static int verify_packet_loop(vpx_codec_ctx_t *ctx, uint8_t frame_count, uint8_t expected_tag) {
    uint8_t pkt[4] = { frame_count, 0xAA, 0xBB, 0xCC };
    if (vpx_codec_decode(ctx, pkt, (unsigned int)sizeof(pkt), NULL, 0) != VPX_CODEC_OK) {
        return 1;
    }

    /* Exact ov_codec.c:135-138 consumption pattern: loop until NULL, then read img->planes[0..2]. */
    vpx_codec_iter_t it = NULL;
    const vpx_image_t *img = NULL, *f = NULL;
    while ((f = vpx_codec_get_frame(ctx, &it))) img = f;

    if (img == NULL) return 2;
    if (img->d_w != 16u || img->d_h != 16u) return 3;
    if (!img->planes[0] || !img->planes[1] || !img->planes[2]) return 4;

    DkbVpxPriv *priv = (DkbVpxPriv *)ctx->priv;
    MockAVFrame *active = (MockAVFrame *)priv->frame;
    if (!active || !active->alive || active->owned_buf == NULL) return 5;
    if (img->planes[0] != active->head.data[0]) return 6;
    if (img->planes[0][0] != expected_tag ||
        img->planes[1][0] != (uint8_t)(expected_tag + 1u) ||
        img->planes[2][0] != (uint8_t)(expected_tag + 2u)) {
        fprintf(stderr, "plane data corrupted: got (%#x,%#x,%#x) expected (%#x,%#x,%#x)\n",
                img->planes[0][0], img->planes[1][0], img->planes[2][0],
                expected_tag, (unsigned)(expected_tag + 1u), (unsigned)(expected_tag + 2u));
        return 7;
    }
    return 0;
}

int main(void) {
    vpx_codec_ctx_t ctx;
    vpx_codec_dec_cfg_t cfg = { 4u, 16u, 16u };
    if (vpx_codec_dec_init(&ctx, vpx_codec_vp9_dx(), &cfg, 0) != VPX_CODEC_OK) {
        return 10;
    }
    /* Single-frame packet -> tag 0x41 */
    int rc = verify_packet_loop(&ctx, 1u, 0x41u);
    if (rc != 0) return 20 + rc;
    /* 2-frame superframe -> tags 0x42 (replaced), 0x43 (kept alive after terminating NULL) */
    rc = verify_packet_loop(&ctx, 2u, 0x43u);
    if (rc != 0) return 40 + rc;

    if (vpx_codec_destroy(&ctx) != VPX_CODEC_OK) return 60;
    if (g_frame_allocs != 2 || g_frame_frees != 2) {
        fprintf(stderr, "frame leak: allocs=%d frees=%d\n", g_frame_allocs, g_frame_frees);
        return 61;
    }
    printf("PASS vp9_frame_lifetime allocs=%d frees=%d\n", g_frame_allocs, g_frame_frees);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_vp9_lifetime"
    compile_res = subprocess.run(
        [
            host_cc,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            f"-I{PS5_INCLUDE_DIR}",
            str(harness_c),
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_res.returncode == 0, (
        f"Host VP9 lifetime test compile failed:\n{compile_res.stdout}\n{compile_res.stderr}"
    )

    run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run_res.returncode == 0, (
        f"Host VP9 lifetime test failed (rc={run_res.returncode}):\n"
        f"stdout:\n{run_res.stdout}\nstderr:\n{run_res.stderr}"
    )
    assert "PASS vp9_frame_lifetime allocs=2 frees=2" in run_res.stdout


def test_dualsense_rumble_timed_expiry_on_host(tmp_path: Path) -> None:
    input_src = PS5_DIR / "dkb_input_ps5.c"
    assert input_src.is_file(), f"Missing {input_src}"

    host_cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert host_cc is not None, "No host C compiler found for DualSense rumble unit test"

    harness_c = tmp_path / "test_pad_rumble.c"
    harness_c.write_text(
        r"""
#define _POSIX_C_SOURCE 200809L
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "dkb_input_ps5.c"

static int g_vib_calls = 0;
static DkbPs5PadVibration g_last_vib = { 0u, 0u };

int32_t sceUserServiceInitialize(const void *params) { (void)params; return 0; }
int32_t sceUserServiceGetInitialUser(int32_t *user_id) {
    if (user_id) *user_id = 1001;
    return 0;
}
int32_t sceUserServiceGetLoginUserIdList(DkbPs5UserIdList *list) {
    if (!list) return -1;
    list->user_id[0] = 1001;
    list->user_id[1] = -1;
    list->user_id[2] = -1;
    list->user_id[3] = -1;
    return 0;
}
int32_t scePadInit(void) { return 0; }
int32_t scePadOpen(int32_t user_id, int32_t type, int32_t index, const void *param) {
    (void)type; (void)index; (void)param;
    return (user_id == 1001) ? 7 : -1;
}
int32_t scePadGetHandle(int32_t user_id, int32_t type, int32_t index) {
    (void)user_id; (void)type; (void)index;
    return -1;
}
int32_t scePadClose(int32_t handle) { (void)handle; return 0; }
int32_t scePadReadState(int32_t handle, void *data) {
    (void)handle;
    DkbPs5PadData *d = (DkbPs5PadData *)data;
    memset(d, 0, sizeof(*d));
    d->lx = 128u; d->ly = 128u; d->rx = 128u; d->ry = 128u;
    d->connected = 1;
    return 0;
}
int32_t scePadSetVibration(int32_t handle, const void *param) {
    (void)handle;
    const DkbPs5PadVibration *v = (const DkbPs5PadVibration *)param;
    g_vib_calls++;
    g_last_vib = *v;
    return 0;
}
int32_t scePadSetVibrationMode(int32_t handle, int32_t mode) {
    (void)handle; (void)mode;
    return 0;
}
int32_t scePadSetMotionSensorState(int32_t handle, bool enable) {
    (void)handle; (void)enable;
    return 0;
}

int main(void) {
    if (!dkb_pad_init()) return 1;

    /* Start timed rumble for 25 ms */
    if (!dkb_pad_set_rumble_timed(0, 0xCCu, 0x44u, 25u)) return 2;
    if (g_vib_calls != 1 || g_last_vib.large_motor != 0xCCu || g_last_vib.small_motor != 0x44u) {
        fprintf(stderr, "initial rumble mismatch: calls=%d (%#x,%#x)\n",
                g_vib_calls, g_last_vib.large_motor, g_last_vib.small_motor);
        return 3;
    }

    /* Immediate poll must NOT clear vibration early */
    (void)dkb_pad_poll();
    if (g_last_vib.large_motor != 0xCCu || g_last_vib.small_motor != 0x44u) {
        fprintf(stderr, "rumble cleared prematurely\n");
        return 4;
    }

    /* Sleep 40 ms (> 25 ms deadline) and poll -> must auto-clear to {0, 0} */
    struct timespec req = { 0, 40000000L };
    nanosleep(&req, NULL);
    (void)dkb_pad_poll();
    if (g_vib_calls != 2 || g_last_vib.large_motor != 0u || g_last_vib.small_motor != 0u) {
        fprintf(stderr, "rumble did not expire: calls=%d (%#x,%#x)\n",
                g_vib_calls, g_last_vib.large_motor, g_last_vib.small_motor);
        return 5;
    }

    /* Subsequent poll must NOT spam redundant zero-vibration calls */
    (void)dkb_pad_poll();
    if (g_vib_calls != 2) {
        fprintf(stderr, "redundant vibration clear calls: %d\n", g_vib_calls);
        return 6;
    }

    dkb_pad_shutdown();
    printf("PASS rumble_timed_expiry calls=%d\n", g_vib_calls);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_pad_rumble"
    compile_res = subprocess.run(
        [
            host_cc,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fshort-wchar",
            f"-I{PS5_DIR}",
            str(harness_c),
            "-pthread",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_res.returncode == 0, (
        f"Host DualSense rumble test compile failed:\n{compile_res.stdout}\n{compile_res.stderr}"
    )

    run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run_res.returncode == 0, (
        f"Host DualSense rumble test failed (rc={run_res.returncode}):\n"
        f"stdout:\n{run_res.stdout}\nstderr:\n{run_res.stderr}"
    )
    assert "PASS rumble_timed_expiry calls=3" in run_res.stdout


def test_build_dkb_ps5_wires_ffmpeg_archives_for_vulkan() -> None:
    text = BUILD_DKB_SCRIPT.read_text(encoding="utf-8")
    for lib in ("libavcodec.a", "libdav1d.a", "libavutil.a"):
        assert lib in text, f"scripts/build_dkb_ps5.py missing {lib} for Vulkan link"
