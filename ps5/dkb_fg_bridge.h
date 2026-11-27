/*
 * dkb-ps5-recomp — Frame Generation (FSR 3.1 HUDLess / Neural FG) & FSR4-Lite bridge + watchdog.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_FG_BRIDGE_H
#define DKB_FG_BRIDGE_H

#include <stddef.h>
#include <stdint.h>

#ifndef DKB_PS5_ENABLE_NEURAL_FG
#define DKB_PS5_ENABLE_NEURAL_FG 0
#endif

#ifndef DKB_PS5_ENABLE_FSR4_LITE
#define DKB_PS5_ENABLE_FSR4_LITE 0
#endif

#define DKB_WATCHDOG_POLL_MS 2000u
#define DKB_WATCHDOG_STALL_MS 8000u

#ifdef __cplusplus
extern "C" {
#endif

enum DkbPs5FgMode {
    DKB_PS5_FG_OFF = 0,
    DKB_PS5_FG_FSR3_HUDLESS = 1,
    DKB_PS5_FG_NEURAL_2X = 2,
    DKB_PS5_FG_NEURAL_3X = 3,
};

enum DkbPs5UpscalerMode {
    DKB_PS5_UPSCALE_FSR3 = 0,
    DKB_PS5_UPSCALE_FSR4_LITE = 1,
};

typedef struct DkbPs5FgCaps {
    int compute_shader_derivatives;
    int neural_fg_compiled;
    int fsr4_lite_compiled;
    int fsr3_hudless_ready;
    enum DkbPs5FgMode default_fg_mode;
    enum DkbPs5UpscalerMode default_upscaler;
} DkbPs5FgCaps;

typedef struct DkbWatchdogState {
    uint64_t last_frame;
    uint64_t last_change_ms;
    int initialized;
    int stalled_reported;
} DkbWatchdogState;

int dkb_fg_bridge_caps(DkbPs5FgCaps *out, int compute_shader_derivatives);
enum DkbPs5FgMode dkb_fg_bridge_select_mode(
    enum DkbPs5FgMode requested,
    const DkbPs5FgCaps *caps
);
enum DkbPs5UpscalerMode dkb_fg_bridge_select_upscaler(
    enum DkbPs5UpscalerMode requested,
    const DkbPs5FgCaps *caps
);

const char *dkb_fg_bridge_mode_name(enum DkbPs5FgMode mode);
const char *dkb_fg_bridge_upscaler_name(enum DkbPs5UpscalerMode mode);

void dkb_fg_bridge_set_active_mode(enum DkbPs5FgMode mode);
enum DkbPs5FgMode dkb_fg_bridge_get_active_mode(void);
void dkb_fg_bridge_set_active_upscaler(enum DkbPs5UpscalerMode mode);
enum DkbPs5UpscalerMode dkb_fg_bridge_get_active_upscaler(void);

void dkb_fg_bridge_note_frame(uint64_t frame_count);
uint64_t dkb_fg_bridge_current_frame(void);

int dkb_fg_bridge_neural_dispatch(
    uint64_t frame_index,
    enum DkbPs5FgMode mode,
    const void *motion_vecs,
    const void *depth_buf,
    const void *color_in,
    void *color_out
);
int dkb_fg_bridge_fsr4_lite_dispatch(
    uint64_t frame_index,
    const void *color_in,
    const void *depth_buf,
    const void *motion_vecs,
    void *color_out
);

void dkb_watchdog_init(DkbWatchdogState *state);
int dkb_watchdog_step(DkbWatchdogState *state, uint64_t frame_count, uint64_t now_ms);

#if !defined(DKB_PS5_HOST_TEST)
int dkb_watchdog_start(void);
void dkb_watchdog_stop(void);
#endif

#ifdef __cplusplus
}
#endif

#endif /* DKB_FG_BRIDGE_H */
