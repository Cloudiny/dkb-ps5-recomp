/*
 * dkb-ps5-recomp — RADV NAVI21 default configuration guards for PS5.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_RADV_FIXES_H
#define DKB_RADV_FIXES_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DKB_RADV_ASYNC_PREEMPT 0
#define DKB_RADV_GPL 0
/* 1-worker async graphics pipeline compilation (capped in vk_pipeline.c staging) so
 * pipeline-keys.bin + boot prebuild run without exhausting PS5's 720 MiB FMEM (Issue #20). */
#define DKB_RADV_PIPE_SYNC 0
#define DKB_RADV_FEEDBACK_MODE "restart"
#define DKB_RADV_REPLAY_THREADS 0
#define DKB_RADV_ASTC_BC 1
#define DKB_RADV_ASTC_BC1 1
#define DKB_RADV_VK_SUBGROUP_PIN 1
#define DKB_RADV_MEMORY_MODE "import"
#define DKB_RADV_MUTEX_SPIN 0
#define DKB_RADV_WAVE_SIZE 32u
#define DKB_RADV_CACHE_DIR "/data/dkb-ps5/mesa-cache"

/* Upstream v0.6.0 FSR 3.1 safe defaults (verified against runtime/cfg.c). */
#define DKB_RADV_FSR3_OBJMV 2
#define DKB_RADV_FSR3_REACTIVE_MASK "on"
#define DKB_RADV_FSR3_SHARPNESS 0
#define DKB_RADV_FSR3_SHADING_CHANGE 100
#define DKB_RADV_LOD_BIAS "amd"

typedef struct DkbRadvConfig {
    int async_preempt;
    int gpl;
    int pipe_sync;
    const char *feedback_mode;
    int replay_threads;
    int astc_bc;
    int astc_bc1;
    int vk_subgroup_pin;
    const char *memory_mode;
    int mutex_spin;
    uint32_t wave_size;
    const char *cache_dir;
    int objmv;
    const char *reactive_mask;
    int fsr3_sharpness;
    int fsr3_shading_change;
    const char *lod_bias;
} DkbRadvConfig;

static inline DkbRadvConfig dkb_radv_default_config(void) {
    DkbRadvConfig cfg = {
        .async_preempt = DKB_RADV_ASYNC_PREEMPT,
        .gpl = DKB_RADV_GPL,
        .pipe_sync = DKB_RADV_PIPE_SYNC,
        .feedback_mode = DKB_RADV_FEEDBACK_MODE,
        .replay_threads = DKB_RADV_REPLAY_THREADS,
        .astc_bc = DKB_RADV_ASTC_BC,
        .astc_bc1 = DKB_RADV_ASTC_BC1,
        .vk_subgroup_pin = DKB_RADV_VK_SUBGROUP_PIN,
        .memory_mode = DKB_RADV_MEMORY_MODE,
        .mutex_spin = DKB_RADV_MUTEX_SPIN,
        .wave_size = DKB_RADV_WAVE_SIZE,
        .cache_dir = DKB_RADV_CACHE_DIR,
        .objmv = DKB_RADV_FSR3_OBJMV,
        .reactive_mask = DKB_RADV_FSR3_REACTIVE_MASK,
        .fsr3_sharpness = DKB_RADV_FSR3_SHARPNESS,
        .fsr3_shading_change = DKB_RADV_FSR3_SHADING_CHANGE,
        .lod_bias = DKB_RADV_LOD_BIAS,
    };
    return cfg;
}

#ifdef __cplusplus
}
#endif

#endif /* DKB_RADV_FIXES_H */
