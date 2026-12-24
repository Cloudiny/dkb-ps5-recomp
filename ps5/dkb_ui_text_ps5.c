/* dkb-ps5-recomp — PlayStation 5 100% English menu & FPS HUD text catalog.
 * Replaces upstream menu_text() so every label and description in option_rows.cpp,
 * dkb_binds_ps5.cpp, and dkb_menu_ps5.cpp is 100% English and PlayStation 5 native
 * while keeping upstream SWKBD texts untouched.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <stddef.h>

#include "ui_text.h"

static const char *const kPs5TextEn[UI_TEXT_COUNT] = {
    [UI_MENU_TITLE] = "dkb-ps5-recomp",
    [UI_MENU_TAB_DISPLAY] = "Display",
    [UI_MENU_TAB_GRAPHICS] = "Graphics",
    [UI_MENU_TAB_CONTROLS] = "Controls",
    [UI_MENU_TAB_GAME] = "Game",
    [UI_MENU_CONTINUE] = "Resume",
    [UI_MENU_QUIT] = "Quit Game",
    [UI_MENU_ON] = "On",
    [UI_MENU_OFF] = "Off",
    [UI_MENU_AUTO] = "Auto",
    [UI_MENU_IS_DEFAULT] = "Default",
    [UI_MENU_AFTER_RESTART] = "Takes effect after restarting the game.",
    [UI_MENU_SET_BY_ENV] = "Locked by system configuration.",
    [UI_MENU_SAVE_FAILED] = "Could not save dkb.ini to PS5 storage",
    [UI_MENU_VERSION] = "PS5 %s  \xC2\xB7  Game %s",

    [UI_MENU_RESOLUTION_GROUP] = "Output Resolution",
    [UI_MENU_FRAME_RATE_GROUP] = "Frame Rate & Performance",
    [UI_MENU_DISPLAY_OUTPUT] = "Performance Monitor (FPS HUD)",
    [UI_MENU_RENDER_OPTIONS] = "Upscaling & Image Quality",

    [UI_MENU_OUTPUT_RES] = "Output Resolution",
    [UI_MENU_OUTPUT_RES_DESC] =
        "Sets both the PS5 display resolution and the game render target.\n\n"
        "1920x1080 (Full HD): extra GPU headroom toward 60 FPS.\n"
        "2560x1440 (QHD Locked 60): locked 60 FPS with AMD FSR 3.1.\n"
        "3840x2160 (4K FSR 3.1 Default): 1440p internal upscaled to 4K via AMD FSR 3.1.",
    [UI_MENU_WIDE_RES] = "Output Resolution",
    [UI_MENU_WIDE_RES_DESC] =
        "Sets both the PS5 display resolution and the game render target.\n\n"
        "1920x1080 (Full HD): extra GPU headroom toward 60 FPS.\n"
        "2560x1440 (QHD Locked 60): locked 60 FPS with AMD FSR 3.1.\n"
        "3840x2160 (4K FSR 3.1 Default): 1440p internal upscaled to 4K via AMD FSR 3.1.",

    [UI_MENU_FPS_LIMIT] = "FPS Limit",
    [UI_MENU_DKB_FPS_LIMIT_DESC] =
        "Caps the target frame rate on PlayStation 5.\n\n"
        "60 FPS is recommended for standard TVs; 30 FPS gives steady pacing if preferred.",
    [UI_MENU_FPS_30] = "30 FPS",
    [UI_MENU_FPS_60] = "60 FPS",
    [UI_MENU_FPS_120] = "120 FPS",
    [UI_MENU_FPS_DISPLAY] = "TV Refresh Rate",
    [UI_MENU_FPS_DISPLAY_HZ] = "TV (%.0f Hz)",
    [UI_MENU_FPS_NEEDS_REALTIME] = "Requires Realtime Pacing.",
    [UI_MENU_DKB_REALTIME] = "Realtime Pacing",
    [UI_MENU_DKB_REALTIME_DESC] =
        "Keeps game speed locked to real time regardless of frame rate.\n\n"
        "Keep On for smooth 60/120 FPS gameplay.",

    [UI_MENU_FRAME_GEN] = "Frame Generation",
    [UI_MENU_FRAME_GEN_DESC] =
        "Generates intermediate frames with AMD FSR 3.1 interpolation over PS5 FIFO.\n\n"
        "On 60 Hz TVs caps real FPS to 30 for smooth 60 FPS output.\n"
        "On 120 Hz TVs interpolates up to 60 -> 120 FPS (switch FPS Limit + restart).",
    [UI_MENU_FRAME_GEN_2X] = "2x (AMD FSR 3.1)",
    [UI_MENU_FRAME_GEN_VSYNC] = "60 Hz active: 30 real -> 60 FPS (use 120 Hz + restart for 90-120 FPS)",

    [UI_MENU_REPLAY_THREADS] = "RADV Replay Threads",
    [UI_MENU_REPLAY_THREADS_DESC] =
        "Worker threads recording large Vulkan render passes on PS5 RADV (requires restart).\n\n"
        "4 (Recommended): fits one 4-core Zen 2 CCX for best L3 locality.\n"
        "Off (0): single-threaded replay fallback.",

    [UI_MENU_SMAA] = "Anti-Aliasing",
    [UI_MENU_SMAA_DESC] =
        "Smooths jagged edges in the 3D scene and HUD.\n\n"
        "FXAA (Fastest): recommended 1-pass compute AA on PS5.\n"
        "Low / Medium / High: multi-pass SMAA (heavier on GPU).",
    [UI_MENU_SMAA_FXAA] = "FXAA (Fastest)",
    [UI_MENU_SMAA_LOW] = "SMAA Low",
    [UI_MENU_SMAA_MEDIUM] = "SMAA Medium",
    [UI_MENU_SMAA_HIGH] = "SMAA High",

    [UI_MENU_DRAW_DISTANCE] = "Decoration Draw Distance",
    [UI_MENU_DRAW_DISTANCE_DESC] =
        "Controls how far grass, foliage, flowers, and small rocks are drawn (requires restart).\n\n"
        "75% (Recommended): smooth open-world balance (~20% fewer draw calls).\n"
        "50%: maximum FPS (~45% fewer decoration draws in heavy open areas).\n"
        "100%: original Switch 2 distance.",

    [UI_MENU_PERF_OVERLAY] = "Overlay Mode",
    [UI_MENU_PERF_OVERLAY_DESC] =
        "Displays live FPS and frame-time telemetry at the selected HUD Position (default Top Center).\n\n"
        "Press L3 + R3 on DualSense to cycle Off, FPS Badge, Compact, and Full Telemetry during gameplay.",
    [UI_MENU_PERF_OFF] = "Off",
    [UI_MENU_PERF_FPS] = "FPS Badge (Default)",
    [UI_MENU_PERF_COUNTER] = "Compact",
    [UI_MENU_PERF_FULL] = "Full Telemetry",
    [UI_PERF_LINE_FPS] = "%.0f FPS",
    [UI_PERF_FPS_LABEL] = "FPS",

    [UI_MENU_SCENE_RES] = "Internal Resolution",
    [UI_MENU_SCENE_RES_DESC] =
        "Auto follows the upscaler's optimal internal resolution.\n"
        "Full renders the 3D scene at the full output resolution (heavier on GPU).",
    [UI_MENU_SCENE_RES_AUTO] = "Auto",
    [UI_MENU_SCENE_RES_FULL] = "Full",
    [UI_MENU_UPSCALER] = "Upscaler",
    [UI_MENU_UPSCALER_DESC] =
        "AMD FSR 3.1 provides crisp temporal upscaling on PS5 RDNA 2.\n"
        "FSR (Game Default) uses the title's original built-in scaler.",
    [UI_MENU_UPSCALER_GAME] = "FSR",
    [UI_MENU_UPSCALER_FSR3] = "FSR 3.1",
    [UI_MENU_DLSS_MODE] = "FSR 3.1 Quality",
    [UI_MENU_DLSS_MODE_DESC] =
        "Controls the internal 3D rendering scale before AMD FSR 3.1 upscaling.\n\n"
        "Quality (67%) is recommended for 1440p on PS5; Balanced or Performance boosts FPS.",
    [UI_MENU_DLSS_MODE_DLAA] = "Native (100%)",
    [UI_MENU_DLSS_MODE_QUALITY] = "Quality",
    [UI_MENU_DLSS_MODE_BALANCED] = "Balanced",
    [UI_MENU_DLSS_MODE_PERFORMANCE] = "Performance",
    [UI_MENU_DLSS_MODE_ULTRA_PERF] = "Ultra Performance",
    [UI_MENU_LOD_BIAS] = "Mip LOD Bias",
    [UI_MENU_LOD_BIAS_AMD] = "AMD FSR 3.1 Rule",
    [UI_MENU_LOD_BIAS_DESC] =
        "Adjusts texture mipmap detail when AMD FSR 3.1 renders the 3D scene below output resolution.\n\n"
        "Off: keeps the game's original texture detail.\n"
        "Auto: sharpens mip selection to match the upscaled output.\n"
        "AMD FSR 3.1 Rule: one step sharper per AMD FSR guidelines (recommended on PS5).",
    [UI_MENU_FOV] = "FOV",
    [UI_MENU_FOV_DESC] = "Adjusts the camera field of view percentage live (100% = original).",

    [UI_MENU_PAD_LAYOUT] = "DualSense Button Layout",
    [UI_MENU_PAD_LAYOUT_DESC] =
        "PlayStation (Western): Cross confirms, Circle cancels.\n"
        "Nintendo: Circle confirms, Cross cancels.",
    [UI_MENU_PAD_LAYOUT_AUTO] = "Auto (PlayStation)",
    [UI_MENU_PAD_LAYOUT_NINTENDO] = "Nintendo (East confirm)",
    [UI_MENU_PAD_LAYOUT_XBOX] = "PlayStation (Cross confirm)",
    [UI_MENU_PAD_LAYOUT_XBOX_PROMPTS] = "PlayStation + PS Icons",
    [UI_MENU_PAD_LAYOUT_IN_USE] = "active: %s",
    [UI_MENU_PAD_LAYOUT_PROMPTS_MISSING] = "PS prompt pack not installed",
    [UI_MENU_PAD_LAYOUT_PROMPTS_RESTART] = "Icons update after restart",
    [UI_MENU_COOP] = "Co-op (Player 2 DualSense)",
    [UI_MENU_COOP_DESC] =
        "On: allows a second connected DualSense controller to play as Player 2 (Pauline).\n\n"
        "Off: single-player only.",
    [UI_MENU_MOTION] = "DualSense Motion / Gyro",
    [UI_MENU_MOTION_DESC] = "Enables DualSense gyroscope aiming and motion controls.",
    [UI_MENU_GYRO_CALIBRATION] = "Gyro Bias Calibration",
    [UI_MENU_GYRO_CALIBRATION_DESC] =
        "Subtracts the DualSense gyroscope's resting drift measured with Calibrate Gyro below.",
    [UI_MENU_GYRO_CALIBRATE] = "Calibrate Gyro",
    [UI_MENU_GYRO_CALIBRATE_DESC] =
        "Measures DualSense gyroscope resting drift. Set the controller on a flat surface for two seconds.",
    [UI_MENU_GYRO_CALIBRATE_WAIT] = "Calibrating...",
    [UI_MENU_GYRO_CALIBRATED] = "%s calibrated",
    [UI_MENU_GYRO_CALIBRATE_FAILED] = "Calibration failed",
    [UI_MENU_GYRO_CALIBRATE_MOVED] = "Controller moved: hold still and try again",
    [UI_MENU_GYRO_AUTO_BIAS] = "Gyro Drift Learning",
    [UI_MENU_GYRO_AUTO_BIAS_DESC] =
        "Learns residual gyro drift whenever the DualSense rests still on a surface (experimental).",
    [UI_MENU_RUMBLE_STRENGTH] = "Vibration Strength",
    [UI_MENU_RUMBLE_STRENGTH_DESC] = "Adjusts DualSense rumble intensity (0% disables vibration).",
    [UI_MENU_RUMBLE_CURVE] = "Vibration Curve",
    [UI_MENU_RUMBLE_CURVE_DESC] = "Shapes how soft vs strong rumble effects scale.",
    [UI_MENU_RUMBLE_TRIGGERS] = "Trigger Feedback",
    [UI_MENU_RUMBLE_TRIGGERS_DESC] = "Routes trigger vibration pulses to DualSense haptics.",
    [UI_MENU_STICK_DEADZONE] = "Stick Deadzone",
    [UI_MENU_STICK_DEADZONE_DESC] = "Ignores small DualSense analog stick drift near center.",
    [UI_MENU_PAD_SHORTCUTS] = "DualSense Shortcuts",
    [UI_MENU_PAD_SHORTCUTS_DESC] =
        "On: Options + Create opens this menu, and L3 + R3 cycles the FPS overlay.\n\n"
        "Off: all DualSense combinations go directly to the game.",
    [UI_MENU_SHORTCUTS] = "DualSense Shortcuts",
    [UI_MENU_SHORTCUT_READONLY] = "Built-in PlayStation 5 controller combinations:",
    [UI_MENU_SHORTCUT_SETTINGS] = "Open / Close PS5 Menu",
    [UI_MENU_SHORTCUT_SETTINGS_COMBO_DESC] = "Press Options + Create together at any time to open or close this menu.",
    [UI_MENU_SHORTCUT_PERFORMANCE] = "Cycle FPS HUD",
    [UI_MENU_SHORTCUT_PERFORMANCE_DESC] = "Press L3 + R3 together to cycle Off, FPS Badge, Compact, and Full Telemetry.",
    [UI_BINDS_GROUP_BUTTONS] = "DualSense Button Mapping",
    [UI_BINDS_HELP_PAD] = "Select an action and press Cross to rebind it to any DualSense button. Press Square to clear.",
    [UI_BINDS_PRESS_PAD] = "Press a DualSense button for %s",
    [UI_BINDS_CANCEL_HINT] = "Wait %d s to cancel",
    [UI_BINDS_SWAPPED] = "%s swapped with %s",
    [UI_BINDS_RESET] = "Reset DualSense Bindings",
    [UI_BINDS_RESET_DESC] = "Restores all DualSense buttons to their default mapping.",

    [UI_MENU_GAME_LANG] = "Game Language",
    [UI_MENU_GAME_LANG_DESC] = "Chooses the in-game text and voice language.",
    [UI_MENU_GAME_LANG_AUTO] = "Auto (PS5 System)",
    [UI_MENU_OPERATION_MODE] = "Console Mode",
    [UI_MENU_OPERATION_MODE_DESC] =
        "Docked (TV) runs the game with full console rendering settings.\n"
        "Handheld lowers internal detail for extra performance.",
    [UI_MENU_MODE_DOCKED] = "Docked (TV)",
    [UI_MENU_MODE_HANDHELD] = "Handheld (Performance)",
    [UI_MENU_RESET] = "Reset to PS5 Recommended Defaults",
    [UI_MENU_RESET_DESC] =
        "Resets display, graphics, and control settings to the recommended PlayStation 5 defaults "
        "(3840x2160 4K FSR 3.1, FPS Badge at Top Center, 60 FPS, and safe RADV settings).",
    [UI_MENU_RESET_CONFIRM] = "Reset all settings to the recommended PlayStation 5 defaults?",
    [UI_MENU_RESET_YES] = "Reset Defaults",
    [UI_MENU_RESET_NO] = "Cancel",

    [UI_PAD_CROSS] = "Cross",
    [UI_PAD_CIRCLE] = "Circle",
    [UI_PAD_SQUARE] = "Square",
    [UI_PAD_TRIANGLE] = "Triangle",
    [UI_PAD_L] = "L1",
    [UI_PAD_R] = "R1",
    [UI_PAD_ZL] = "L2",
    [UI_PAD_ZR] = "R2",
    [UI_PAD_LSTICK] = "L3",
    [UI_PAD_RSTICK] = "R3",
    [UI_PAD_START] = "Options",
    [UI_PAD_BACK] = "Create",
    [UI_PAD_TOUCHPAD] = "Touchpad",

    [UI_MENU_OV_FPS] = "%.0f FPS",
    [UI_MENU_OV_FRAME_MS] = "%.1f ms",
    [UI_MENU_OV_MAX_MS] = "max %.1f ms",
    [UI_MENU_OV_NONE] = "-",
    [UI_MENU_OV_REPLAY] = "GPU Replay",
    [UI_MENU_OV_GPU_TIME] = "GPU Time",
    [UI_MENU_OV_PIPE_WAIT] = "Pipeline Wait",
    [UI_MENU_OV_SHADER_WAIT] = "Shader Wait",
    [UI_MENU_OV_TEX_UPLOADS] = "Texture Uploads",
    [UI_MENU_OV_WINDOW] = "Output",
    [UI_MENU_OV_OUTPUT] = "Game Output",
    [UI_MENU_OV_SCENE] = "Scene 3D",
    [UI_MENU_OV_SCALING] = "Scaling",
    [UI_MENU_OV_LIMIT] = "FPS Limit",
    [UI_MENU_OV_PRESENT] = "Frame Sync",
    [UI_MENU_OV_GAME_TIMING] = "Game Timing",
    [UI_MENU_OV_NO_UPSCALER] = "Native",
    [UI_MENU_OV_SCALE_NONE] = "1:1",
};

enum {
    PS5_UI_OBJMV = UI_TEXT_COUNT,
    PS5_UI_OBJMV_DESC,
    PS5_UI_REACTIVE_MASK,
    PS5_UI_REACTIVE_MASK_DESC,
    PS5_UI_FSR3_SHARPNESS,
    PS5_UI_FSR3_SHARPNESS_DESC,
    PS5_UI_REPLAY_SAFE_DEFAULT,
    PS5_UI_REPLAY_3_REC,
    PS5_UI_ZSTD_NATIVE,
    PS5_UI_ZSTD_NATIVE_DESC,
    PS5_UI_HUD_POS,
    PS5_UI_HUD_POS_DESC,
    PS5_UI_HUD_POS_TOP_CENTER,
    PS5_UI_HUD_POS_TOP_LEFT,
    PS5_UI_HUD_POS_TOP_RIGHT,
    PS5_UI_HUD_POS_BOTTOM_LEFT,
    PS5_UI_HUD_POS_BOTTOM_RIGHT,
    PS5_UI_FG_OFF_NOTE,
    PS5_UI_FG_LIMIT_WARN,
    PS5_UI_TEXT_END,
    PS5_UI_EXTRA_COUNT = PS5_UI_TEXT_END - UI_TEXT_COUNT,
};

static const char *const kPs5ExtraEn[PS5_UI_EXTRA_COUNT] = {
    [PS5_UI_OBJMV - UI_TEXT_COUNT] = "Object Motion Vectors",
    [PS5_UI_OBJMV_DESC - UI_TEXT_COUNT] =
        "Exports per-object motion vectors for rigid meshes, terrain, and characters to AMD FSR 3.1.\n\n"
        "On (recommended): eliminates ghosting on moving objects and characters.\n"
        "Off: camera-only motion vectors.",
    [PS5_UI_REACTIVE_MASK - UI_TEXT_COUNT] = "FSR 3.1 Reactive Mask",
    [PS5_UI_REACTIVE_MASK_DESC - UI_TEXT_COUNT] =
        "Generates a per-frame reactive mask before AMD FSR 3.1 upscaling to prevent smearing on faces, effects, and fast motion.\n\n"
        "On is recommended on PS5.",
    [PS5_UI_FSR3_SHARPNESS - UI_TEXT_COUNT] = "FSR 3.1 Sharpness",
    [PS5_UI_FSR3_SHARPNESS_DESC - UI_TEXT_COUNT] =
        "Applies AMD FidelityFX RCAS sharpening inside the FSR 3.1 pass before HUD composition (0% = off).\n\n"
        "Sharpens only the 3D scene.",
    [PS5_UI_REPLAY_SAFE_DEFAULT - UI_TEXT_COUNT] = "Off (0)",
    [PS5_UI_REPLAY_3_REC - UI_TEXT_COUNT] = "3 (Recommended)",
    [PS5_UI_ZSTD_NATIVE - UI_TEXT_COUNT] = "Native Zstd Streaming",
    [PS5_UI_ZSTD_NATIVE_DESC - UI_TEXT_COUNT] =
        "Uses PS5 native x86_64 libzstd instead of lifted guest zstd for RomFS .zs asset decompression (requires restart).\n\n"
        "On (Recommended): faster streaming with lower Zen 2 CPU overhead.",
    [PS5_UI_HUD_POS - UI_TEXT_COUNT] = "HUD Position",
    [PS5_UI_HUD_POS_DESC - UI_TEXT_COUNT] =
        "Anchors the FPS HUD overlay on screen (persisted to PS5 storage).\n\n"
        "Top Center (Default), Top Left, Top Right, Bottom Left, or Bottom Right.",
    [PS5_UI_HUD_POS_TOP_CENTER - UI_TEXT_COUNT] = "Top Center (Default)",
    [PS5_UI_HUD_POS_TOP_LEFT - UI_TEXT_COUNT] = "Top Left",
    [PS5_UI_HUD_POS_TOP_RIGHT - UI_TEXT_COUNT] = "Top Right",
    [PS5_UI_HUD_POS_BOTTOM_LEFT - UI_TEXT_COUNT] = "Bottom Left",
    [PS5_UI_HUD_POS_BOTTOM_RIGHT - UI_TEXT_COUNT] = "Bottom Right",
    [PS5_UI_FG_OFF_NOTE - UI_TEXT_COUNT] =
        "Supported (native FPS), but keeping 2x (AMD FSR 3.1) On is recommended for the smoothest 60 FPS experience.",
    [PS5_UI_FG_LIMIT_WARN - UI_TEXT_COUNT] =
        "At 60 Hz, 2x Frame Gen needs FPS Limit = 30 (30 -> 60 FPS). Higher caps skip interpolation and lower real FPS.",
};

int dkb_ps5_menu_lang_is_es(void) {
    return 0;
}

const char *dkb_ps5_menu_text(UiTextId id) {
    unsigned idx = (unsigned)id;
    if (idx >= UI_TEXT_COUNT) {
        unsigned e = idx - UI_TEXT_COUNT;
        if (e >= PS5_UI_EXTRA_COUNT) return "";
        return (kPs5ExtraEn[e] && kPs5ExtraEn[e][0]) ? kPs5ExtraEn[e] : "";
    }
    if (kPs5TextEn[id] && kPs5TextEn[id][0]) return kPs5TextEn[id];
    return ui_text_in("en", id);
}
