/*
 * dkb-ps5-recomp — Frame Generation bridge (FSR 3.1 HUDLess default) and 2s/8s frame-hang watchdog.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_fg_bridge.h"

#if !defined(DKB_PS5_HOST_TEST)
#include "dkb_plat_ps5.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#endif

#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static _Atomic int g_fg_active_mode = (int)DKB_PS5_FG_FSR3_HUDLESS;
static _Atomic int g_fg_active_upscaler = (int)DKB_PS5_UPSCALE_FSR3;
static _Atomic uint64_t g_fg_frame_count = 0u;

#if !defined(DKB_PS5_HOST_TEST)
extern uint64_t dkb_ps5_ww_fault_count(void) __attribute__((weak));
extern void dkb_ps5_mem_fault_stats(uint64_t *faults, uint64_t *fault_us) __attribute__((weak));
#endif

int dkb_fg_bridge_caps(DkbPs5FgCaps *out, int compute_shader_derivatives) {
    if (out == NULL) {
        return 0;
    }
    memset(out, 0, sizeof(*out));
    out->compute_shader_derivatives = compute_shader_derivatives ? 1 : 0;
    out->neural_fg_compiled = (DKB_PS5_ENABLE_NEURAL_FG != 0) ? 1 : 0;
    out->fsr4_lite_compiled = (DKB_PS5_ENABLE_FSR4_LITE != 0) ? 1 : 0;
    out->fsr3_hudless_ready = 1;
    out->default_fg_mode = DKB_PS5_FG_FSR3_HUDLESS;
    out->default_upscaler = DKB_PS5_UPSCALE_FSR3;
    return 1;
}

enum DkbPs5FgMode dkb_fg_bridge_select_mode(
    enum DkbPs5FgMode requested,
    const DkbPs5FgCaps *caps
) {
    if (requested == DKB_PS5_FG_OFF) {
        return DKB_PS5_FG_OFF;
    }
    if (requested == DKB_PS5_FG_FSR3_HUDLESS) {
        return DKB_PS5_FG_FSR3_HUDLESS;
    }
    if (requested == DKB_PS5_FG_NEURAL_2X || requested == DKB_PS5_FG_NEURAL_3X) {
#if DKB_PS5_ENABLE_NEURAL_FG
        if (caps != NULL &&
            caps->neural_fg_compiled != 0 &&
            caps->compute_shader_derivatives != 0) {
            return requested;
        }
#else
        (void)caps;
#endif
        return DKB_PS5_FG_FSR3_HUDLESS;
    }
    return DKB_PS5_FG_FSR3_HUDLESS;
}

enum DkbPs5UpscalerMode dkb_fg_bridge_select_upscaler(
    enum DkbPs5UpscalerMode requested,
    const DkbPs5FgCaps *caps
) {
    if (requested == DKB_PS5_UPSCALE_FSR4_LITE) {
#if DKB_PS5_ENABLE_FSR4_LITE
        if (caps != NULL &&
            caps->fsr4_lite_compiled != 0 &&
            caps->compute_shader_derivatives != 0) {
            return DKB_PS5_UPSCALE_FSR4_LITE;
        }
#else
        (void)caps;
#endif
        return DKB_PS5_UPSCALE_FSR3;
    }
    return DKB_PS5_UPSCALE_FSR3;
}

const char *dkb_fg_bridge_mode_name(enum DkbPs5FgMode mode) {
    switch (mode) {
    case DKB_PS5_FG_OFF:
        return "off";
    case DKB_PS5_FG_FSR3_HUDLESS:
        return "fsr3_hudless";
    case DKB_PS5_FG_NEURAL_2X:
        return "neural_2x";
    case DKB_PS5_FG_NEURAL_3X:
        return "neural_3x";
    default:
        return "fsr3_hudless";
    }
}

const char *dkb_fg_bridge_upscaler_name(enum DkbPs5UpscalerMode mode) {
    switch (mode) {
    case DKB_PS5_UPSCALE_FSR4_LITE:
        return "fsr4_lite";
    case DKB_PS5_UPSCALE_FSR3:
    default:
        return "fsr3";
    }
}

void dkb_fg_bridge_set_active_mode(enum DkbPs5FgMode mode) {
    atomic_store_explicit(&g_fg_active_mode, (int)mode, memory_order_release);
}

enum DkbPs5FgMode dkb_fg_bridge_get_active_mode(void) {
    return (enum DkbPs5FgMode)atomic_load_explicit(&g_fg_active_mode, memory_order_acquire);
}

void dkb_fg_bridge_set_active_upscaler(enum DkbPs5UpscalerMode mode) {
    atomic_store_explicit(&g_fg_active_upscaler, (int)mode, memory_order_release);
}

enum DkbPs5UpscalerMode dkb_fg_bridge_get_active_upscaler(void) {
    return (enum DkbPs5UpscalerMode)atomic_load_explicit(
        &g_fg_active_upscaler,
        memory_order_acquire
    );
}

void dkb_fg_bridge_note_frame(uint64_t frame_count) {
    atomic_store_explicit(&g_fg_frame_count, frame_count, memory_order_relaxed);
}

uint64_t dkb_fg_bridge_current_frame(void) {
    return atomic_load_explicit(&g_fg_frame_count, memory_order_relaxed);
}

#if !defined(DKB_PS5_HOST_TEST)
extern int dkb_ps5_neural_fg_hook(
    uint64_t frame_index,
    int factor,
    const void *motion_vecs,
    const void *depth_buf,
    const void *color_in,
    void *color_out
) __attribute__((weak));

extern int dkb_ps5_fsr4_lite_hook(
    uint64_t frame_index,
    const void *color_in,
    const void *depth_buf,
    const void *motion_vecs,
    void *color_out
) __attribute__((weak));
#endif

int dkb_fg_bridge_neural_dispatch(
    uint64_t frame_index,
    enum DkbPs5FgMode mode,
    const void *motion_vecs,
    const void *depth_buf,
    const void *color_in,
    void *color_out
) {
#if DKB_PS5_ENABLE_NEURAL_FG && !defined(DKB_PS5_HOST_TEST)
    const int factor = (mode == DKB_PS5_FG_NEURAL_3X) ? 3 :
                       (mode == DKB_PS5_FG_NEURAL_2X) ? 2 : 0;
    if (factor > 0 && dkb_ps5_neural_fg_hook != NULL) {
        return dkb_ps5_neural_fg_hook(
            frame_index,
            factor,
            motion_vecs,
            depth_buf,
            color_in,
            color_out
        );
    }
#else
    (void)frame_index;
    (void)mode;
    (void)motion_vecs;
    (void)depth_buf;
    (void)color_in;
    (void)color_out;
#endif
    return 0;
}

int dkb_fg_bridge_fsr4_lite_dispatch(
    uint64_t frame_index,
    const void *color_in,
    const void *depth_buf,
    const void *motion_vecs,
    void *color_out
) {
#if DKB_PS5_ENABLE_FSR4_LITE && !defined(DKB_PS5_HOST_TEST)
    if (dkb_ps5_fsr4_lite_hook != NULL) {
        return dkb_ps5_fsr4_lite_hook(
            frame_index,
            color_in,
            depth_buf,
            motion_vecs,
            color_out
        );
    }
#else
    (void)frame_index;
    (void)color_in;
    (void)depth_buf;
    (void)motion_vecs;
    (void)color_out;
#endif
    return 0;
}

void dkb_watchdog_init(DkbWatchdogState *state) {
    if (state == NULL) {
        return;
    }
    state->last_frame = 0u;
    state->last_change_ms = 0u;
    state->initialized = 0;
    state->stalled_reported = 0;
}

int dkb_watchdog_step(DkbWatchdogState *state, uint64_t frame_count, uint64_t now_ms) {
    if (state == NULL) {
        return 0;
    }
    if (frame_count == 0u) {
        state->last_frame = 0u;
        state->last_change_ms = now_ms;
        state->stalled_reported = 0;
        return 0;
    }
    if (!state->initialized || frame_count != state->last_frame) {
        state->initialized = 1;
        state->last_frame = frame_count;
        state->last_change_ms = now_ms;
        state->stalled_reported = 0;
        return 0;
    }

    const uint64_t elapsed_ms =
        (now_ms >= state->last_change_ms) ? (now_ms - state->last_change_ms) : 0u;
    if (elapsed_ms >= DKB_WATCHDOG_STALL_MS && !state->stalled_reported) {
        state->stalled_reported = 1;
        return 1;
    }
    return 0;
}

#if !defined(DKB_PS5_HOST_TEST)

extern int32_t sceKernelUsleep(uint32_t microseconds);
extern const char *dkb_ps5_data_root(void) __attribute__((weak));
static const char *fg_bridge_data_root(void) {
    return dkb_ps5_data_root ? dkb_ps5_data_root() : DKB_PS5_DATA_ROOT;
}
extern int32_t sceKernelClockGettime(clockid_t clock_id, struct timespec *tp);
extern void rt_log(const char *fmt, ...) __attribute__((weak, format(printf, 1, 2)));
extern void vk_present_capture(int on) __attribute__((weak));
extern int vk_present_captured(const uint8_t **px, int *w, int *h, int *fmt) __attribute__((weak));
extern void rt_write_png(const char *path, const uint8_t *rgba, uint32_t w, uint32_t h) __attribute__((weak));

static void dkb_watchdog_capture_snap(void) {
    if (!vk_present_capture || !vk_present_captured || !rt_write_png) {
        dkb_ps5_klog("[dkb-ps5][snap] capture API unavailable\n");
        return;
    }
    vk_present_capture(1);
    const uint8_t *src = NULL;
    int w = 0, h = 0, fmt = 0;
    int got = 0;
    for (int tries = 0; tries < 25; ++tries) {
        (void)sceKernelUsleep(20000u);
        if (vk_present_captured(&src, &w, &h, &fmt) && src && w > 0 && h > 0) {
            got = 1;
            break;
        }
    }
    if (!got) {
        vk_present_capture(0);
        dkb_ps5_klog("[dkb-ps5][snap] timed out waiting for captured frame\n");
        return;
    }
    size_t n = (size_t)w * (size_t)h * 4u;
    uint8_t *rgba = (uint8_t *)malloc(n);
    if (rgba) {
        /* VK_FORMAT_B8G8R8A8_UNORM = 44, VK_FORMAT_B8G8R8A8_SRGB = 50 */
        int bgra = (fmt == 44 || fmt == 50);
        for (size_t i = 0; i < n; i += 4u) {
            rgba[i + 0u] = src[i + (bgra ? 2u : 0u)];
            rgba[i + 1u] = src[i + 1u];
            rgba[i + 2u] = src[i + (bgra ? 0u : 2u)];
            rgba[i + 3u] = 255u;
        }
        char snap_path[340];
        snprintf(snap_path, sizeof(snap_path), "%s/logs/snap.png", fg_bridge_data_root());
        rt_write_png(snap_path, rgba, (uint32_t)w, (uint32_t)h);
        free(rgba);
        char msg[400];
        (void)snprintf(msg, sizeof(msg), "[dkb-ps5][snap] saved %s (%dx%d fmt=%d)\n", snap_path, w, h, fmt);
        dkb_ps5_klog(msg);
    }
    vk_present_capture(0);
}

static pthread_mutex_t g_wd_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_t g_wd_thread;
static int g_wd_running = 0;
static _Atomic int g_wd_stop = 0;

static uint64_t dkb_watchdog_now_ms(void) {
    struct timespec ts;
    memset(&ts, 0, sizeof(ts));
    if (sceKernelClockGettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0u;
    }
    return (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000L);
}

static void dkb_watchdog_emit_telemetry(
    uint64_t frame_count,
    int stalled,
    uint64_t stall_ms
) {
    DkbPs5Arena arena;
    memset(&arena, 0, sizeof(arena));
    const int arena_ok = dkb_mem_query_arena(&arena);
    const unsigned long long dmem_free_mb =
        arena_ok ? (unsigned long long)(arena.dmem_free_bytes >> 20) : 0ULL;
    const unsigned long long fmem_free_mb =
        arena_ok ? (unsigned long long)(arena.fmem_free_bytes >> 20) : 0ULL;

    const char *fg_name = dkb_fg_bridge_mode_name(dkb_fg_bridge_get_active_mode());
    const char *up_name = dkb_fg_bridge_upscaler_name(dkb_fg_bridge_get_active_upscaler());

    unsigned long long ww_faults = 0ULL;
    uint64_t dc_faults = 0ULL;
    uint64_t dc_fault_us = 0ULL;
#if !defined(DKB_PS5_HOST_TEST)
    if (dkb_ps5_ww_fault_count != NULL) {
        ww_faults = (unsigned long long)dkb_ps5_ww_fault_count();
    }
    if (dkb_ps5_mem_fault_stats != NULL) {
        dkb_ps5_mem_fault_stats(&dc_faults, &dc_fault_us);
    }
#endif

    /* Write-watch disarm faults (ps5_write_watch=1) and demand-commit backing faults so far;
     * empty while none happened. A truncating snprintf clamps extra_off to the last byte so
     * later appends can never underflow the size arithmetic. */
    char extra_buf[96] = "";
    size_t extra_off = 0;
    if (ww_faults > 0ULL && extra_off < sizeof(extra_buf)) {
        int n = snprintf(extra_buf + extra_off, sizeof(extra_buf) - extra_off, " ww_faults=%llu", ww_faults);
        if (n > 0) {
            extra_off += (size_t)n;
            if (extra_off >= sizeof(extra_buf)) {
                extra_off = sizeof(extra_buf) - 1u;
            }
        }
    }
    if (dc_faults > 0ULL && extra_off < sizeof(extra_buf)) {
        int n = snprintf(
            extra_buf + extra_off,
            sizeof(extra_buf) - extra_off,
            " faults=%llu fault_us=%llu",
            (unsigned long long)dc_faults,
            (unsigned long long)dc_fault_us
        );
        if (n > 0) {
            extra_off += (size_t)n;
            if (extra_off >= sizeof(extra_buf)) {
                extra_off = sizeof(extra_buf) - 1u;
            }
        }
    }

    char line[360];
    if (stalled) {
        (void)snprintf(
            line,
            sizeof(line),
            "[dkb-ps5][watchdog] STALL >= %llums frame=%llu fg=%s upscaler=%s "
            "dmem_free=%lluMiB fmem_free=%lluMiB floor_ok=%d%s\n",
            (unsigned long long)stall_ms,
            (unsigned long long)frame_count,
            fg_name,
            up_name,
            dmem_free_mb,
            fmem_free_mb,
            arena.floor_ok,
            extra_buf
        );
        if (rt_log != NULL) {
            rt_log(
                "watchdog: STALL >= %llums frame=%llu fg=%s upscaler=%s dmem_free=%lluMiB fmem_free=%lluMiB%s",
                (unsigned long long)stall_ms,
                (unsigned long long)frame_count,
                fg_name,
                up_name,
                dmem_free_mb,
                fmem_free_mb,
                extra_buf
            );
        }
    } else {
        (void)snprintf(
            line,
            sizeof(line),
            "[dkb-ps5][watchdog] frame=%llu fg=%s upscaler=%s "
            "dmem_free=%lluMiB fmem_free=%lluMiB floor_ok=%d%s\n",
            (unsigned long long)frame_count,
            fg_name,
            up_name,
            dmem_free_mb,
            fmem_free_mb,
            arena.floor_ok,
            extra_buf
        );
    }
    /* dkb_ps5_klog writes to sceKernelDebugOutText and tees to DKB_PS5_LOG_PATH (/data/dkb-ps5/logs/dkb.log). */
    dkb_ps5_klog(line);
}

static void *dkb_watchdog_thread_main(void *arg) {
    (void)arg;
    DkbWatchdogState wd;
    dkb_watchdog_init(&wd);

    while (!atomic_load_explicit(&g_wd_stop, memory_order_acquire)) {
        /* Poll every DKB_WATCHDOG_POLL_MS (2000 ms) in 100 ms slices for fast shutdown & snapshots. */
        for (unsigned slice = 0u; slice < (DKB_WATCHDOG_POLL_MS / 100u); ++slice) {
            if (atomic_load_explicit(&g_wd_stop, memory_order_acquire)) {
                return NULL;
            }
            char flag_path[320];
            snprintf(flag_path, sizeof(flag_path), "%s/snap.flag", fg_bridge_data_root());
            if (access(flag_path, F_OK) == 0) {
                (void)unlink(flag_path);
                dkb_watchdog_capture_snap();
            }
            snprintf(flag_path, sizeof(flag_path), "%s/exit.flag", fg_bridge_data_root());
            if (access(flag_path, F_OK) == 0) {
                (void)unlink(flag_path);
                dkb_ps5_klog("[dkb-ps5][watchdog] exit.flag detected; exiting cleanly\n");
                _exit(0);
            }
            (void)sceKernelUsleep(100000u);
        }

        const uint64_t frame_count = dkb_fg_bridge_current_frame();
        const uint64_t now_ms = dkb_watchdog_now_ms();
        const int stalled = dkb_watchdog_step(&wd, frame_count, now_ms);
        const uint64_t stall_ms =
            (now_ms >= wd.last_change_ms) ? (now_ms - wd.last_change_ms) : 0u;
        dkb_watchdog_emit_telemetry(frame_count, stalled, stall_ms);
    }
    return NULL;
}

int dkb_watchdog_start(void) {
    pthread_mutex_lock(&g_wd_mu);
    if (g_wd_running) {
        pthread_mutex_unlock(&g_wd_mu);
        return 1;
    }
    atomic_store_explicit(&g_wd_stop, 0, memory_order_release);
    if (pthread_create(&g_wd_thread, NULL, dkb_watchdog_thread_main, NULL) != 0) {
        pthread_mutex_unlock(&g_wd_mu);
        return 0;
    }
    g_wd_running = 1;
    pthread_mutex_unlock(&g_wd_mu);
    return 1;
}

void dkb_watchdog_stop(void) {
    pthread_mutex_lock(&g_wd_mu);
    if (!g_wd_running) {
        pthread_mutex_unlock(&g_wd_mu);
        return;
    }
    atomic_store_explicit(&g_wd_stop, 1, memory_order_release);
    pthread_t th = g_wd_thread;
    g_wd_running = 0;
    pthread_mutex_unlock(&g_wd_mu);
    (void)pthread_join(th, NULL);
}

#endif /* !DKB_PS5_HOST_TEST */
