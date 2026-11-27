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

#define DKB_RADV_GPL 0
#define DKB_RADV_FEEDBACK_MODE "restart"
#define DKB_RADV_REPLAY_THREADS 0
#define DKB_RADV_ASTC_BC 1
#define DKB_RADV_ASTC_BC1 1
#define DKB_RADV_VK_SUBGROUP_PIN 1
#define DKB_RADV_WAVE_SIZE 32u
#define DKB_RADV_CACHE_DIR "/data/dkb-ps5/mesa-cache"

typedef struct DkbRadvConfig {
    int gpl;
    const char *feedback_mode;
    int replay_threads;
    int astc_bc;
    int astc_bc1;
    int vk_subgroup_pin;
    uint32_t wave_size;
    const char *cache_dir;
} DkbRadvConfig;

static inline DkbRadvConfig dkb_radv_default_config(void) {
    DkbRadvConfig cfg = {
        .gpl = DKB_RADV_GPL,
        .feedback_mode = DKB_RADV_FEEDBACK_MODE,
        .replay_threads = DKB_RADV_REPLAY_THREADS,
        .astc_bc = DKB_RADV_ASTC_BC,
        .astc_bc1 = DKB_RADV_ASTC_BC1,
        .vk_subgroup_pin = DKB_RADV_VK_SUBGROUP_PIN,
        .wave_size = DKB_RADV_WAVE_SIZE,
        .cache_dir = DKB_RADV_CACHE_DIR,
    };
    return cfg;
}

#ifdef __cplusplus
}
#endif

#endif /* DKB_RADV_FIXES_H */
