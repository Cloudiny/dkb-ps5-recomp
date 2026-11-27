/*
 * dkb-ps5-recomp — PS5 display & RADV configuration probe (Phase 0).
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"
#include "dkb_radv_fixes.h"

int dkb_display_probe_init(void) {
    const DkbRadvConfig cfg = dkb_radv_default_config();
    if (cfg.gpl != 0 || cfg.replay_threads != 0) {
        return 0;
    }
    if (cfg.astc_bc == 0 || cfg.astc_bc1 == 0 || cfg.vk_subgroup_pin == 0) {
        return 0;
    }
    if (cfg.wave_size != DKB_RADV_WAVE_SIZE || cfg.feedback_mode == NULL || cfg.cache_dir == NULL) {
        return 0;
    }
    return 1;
}
