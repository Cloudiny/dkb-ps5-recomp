/* dkb-ps5-recomp — Disable PC startup splash screen on PlayStation 5.
 * PS5 displays its own native launch splash (sce_sys/pic0.png) before eboot.bin
 * takes over the HDMI display; skipping vk_splash.c goes straight into the game
 * without PC keyboard tips or progress shaders.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <stdint.h>
#include <vulkan/vulkan.h>

#include "boot_progress.h"
#include "gfx.h"
#include "splash.h"

int vk_splash_up(void) {
    return 0;
}

void vk_splash(int when) {
    if (when == GFX_SPLASH_GUEST) {
        boot_progress_step(BOOT_STEP_GAME, 0);
    }
}

int vk_splash_hold(VkImage image, VkFormat fmt, int w, int h) {
    (void)image;
    (void)fmt;
    (void)w;
    (void)h;
    return 0;
}

int probe_splash(void) {
    return 0;
}

int splash_selftest(void) {
    return 0;
}
