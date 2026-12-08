/* dkb-ps5-recomp — PlayStation 5 native Spanish & English menu text catalog.
 * Replaces upstream menu_text() so every label and description in option_rows.cpp,
 * dkb_binds_ps5.cpp, and dkb_menu_ps5.cpp is PlayStation 5 native while keeping
 * upstream SWKBD texts untouched.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <stdatomic.h>
#include <stddef.h>
#include <string.h>

#include "cfg.h"
#include "platform/platform.h"
#include "ui_text.h"

static const char *const kPs5TextEn[UI_TEXT_COUNT] = {
    [UI_MENU_TITLE] = "Donkey Kong Bananza · PS5",
    [UI_MENU_TAB_DISPLAY] = "Display",
    [UI_MENU_TAB_GRAPHICS] = "Graphics",
    [UI_MENU_TAB_GAME] = "Game",
    [UI_MENU_TAB_SOUND] = "Sound",
    [UI_MENU_TAB_CONTROLS] = "Controls",
    [UI_MENU_TAB_AMIIBO] = "Amiibo",
    [UI_MENU_CONTINUE] = "Resume",
    [UI_MENU_QUIT] = "Quit Game",
    [UI_MENU_ON] = "On",
    [UI_MENU_OFF] = "Off",
    [UI_MENU_AUTO] = "Auto",
    [UI_MENU_IS_DEFAULT] = "default",
    [UI_MENU_AFTER_RESTART] = "Takes effect after restarting the game.",
    [UI_MENU_SET_BY_ENV] = "Locked by system configuration.",
    [UI_MENU_SAVE_FAILED] = "Could not save dkb.ini to PS5 storage",
    [UI_MENU_VERSION] = "PS5 %s · Game %s",

    [UI_MENU_RESOLUTION_GROUP] = "Video & Output",
    [UI_MENU_FRAME_RATE_GROUP] = "Performance & Frame Rate",
    [UI_MENU_DISPLAY_OUTPUT] = "Performance Telemetry",
    [UI_MENU_RENDER_OPTIONS] = "Upscaling & Image Quality",
    [UI_MENU_COLOR] = "Color Calibration",
    [UI_MENU_HDR_GROUP] = "HDR Output",

    [UI_MENU_OUTPUT_RES] = "Output resolution",
    [UI_MENU_OUTPUT_RES_DESC] =
        "Sets both the PS5 display resolution and the game render target.\n\n"
        "2560 x 1440 gives sharper visuals with AMD FSR 3.1.\n"
        "1920 x 1080 improves frame rate headroom toward 60 FPS.",
    [UI_MENU_WIDE_RES] = "Output resolution",
    [UI_MENU_WIDE_RES_DESC] =
        "Sets both the PS5 display resolution and the game render target.\n\n"
        "2560 x 1440 gives sharper visuals with AMD FSR 3.1.\n"
        "1920 x 1080 improves frame rate headroom toward 60 FPS.",

    [UI_MENU_FPS_LIMIT] = "Frame rate limit",
    [UI_MENU_DKB_FPS_LIMIT_DESC] =
        "Caps the target frame rate on PlayStation 5.\n\n"
        "60 FPS is recommended for standard TVs; 30 FPS gives steady pacing if preferred.",
    [UI_MENU_FPS_30] = "30 FPS",
    [UI_MENU_FPS_60] = "60 FPS",
    [UI_MENU_FPS_120] = "120 FPS",
    [UI_MENU_FPS_DISPLAY] = "TV Refresh Rate",
    [UI_MENU_FPS_DISPLAY_HZ] = "TV (%.0f Hz)",
    [UI_MENU_FPS_NEEDS_REALTIME] = "Requires Real-time pacing.",
    [UI_MENU_DKB_REALTIME] = "Real-time pacing",
    [UI_MENU_DKB_REALTIME_DESC] =
        "Keeps game speed locked to real time regardless of frame rate.\n\n"
        "Keep On for smooth 60/120 FPS gameplay.",

    [UI_MENU_FRAME_GEN] = "Frame generation",
    [UI_MENU_FRAME_GEN_DESC] =
        "Generates intermediate frames with AMD FSR 3.1 interpolation over PS5 FIFO.\n\n"
        "On 60 Hz TVs caps real FPS to 30 for smooth 60 FPS output.\n"
        "On 120 Hz TVs interpolates up to 60 -> 120 FPS (switch FPS Limit + restart).",
    [UI_MENU_FRAME_GEN_2X] = "2x (AMD FSR 3.1)",
    [UI_MENU_FRAME_GEN_VSYNC] = "60 Hz active: 30 real -> 60 FPS (use 120 Hz + restart for 90-120 FPS)",

    [UI_MENU_PRESENT] = "Frame sync",
    [UI_MENU_PRESENT_DESC] =
        "VSync prevents tearing and keeps steady pacing.\n"
        "Mailbox lowers latency and is required for 2x Frame Generation.",
    [UI_MENU_PRESENT_VSYNC] = "VSync",
    [UI_MENU_PRESENT_MAILBOX] = "Mailbox (Low Latency)",
    [UI_MENU_PRESENT_IN_USE] = "active: %s",

    [UI_MENU_PERF_OVERLAY] = "Performance overlay",
    [UI_MENU_PERF_OVERLAY_DESC] =
        "Displays live FPS and frame-time telemetry in the top-right corner.\n\n"
        "Press L3 + R3 on DualSense to cycle modes during gameplay.",
    [UI_MENU_PERF_OFF] = "Off",
    [UI_MENU_PERF_FPS] = "FPS Badge",
    [UI_MENU_PERF_COUNTER] = "Minimal FPS Counter",
    [UI_MENU_PERF_FULL] = "Full Telemetry",
    [UI_PERF_LINE_FPS] = "%.0f FPS",
    [UI_PERF_FPS_LABEL] = "FPS",

    [UI_MENU_UPSCALER] = "Upscaler",
    [UI_MENU_UPSCALER_DESC] =
        "AMD FSR 3.1 provides crisp temporal upscaling on PS5 RDNA 2.\n"
        "Game Default uses the title's original built-in scaler.",
    [UI_MENU_UPSCALER_GAME] = "Game Default",
    [UI_MENU_UPSCALER_FSR3] = "AMD FSR 3.1",
    [UI_MENU_DLSS_MODE] = "FSR 3.1 quality",
    [UI_MENU_DLSS_MODE_DESC] =
        "Controls the internal 3D rendering scale before AMD FSR 3.1 upscaling.\n\n"
        "Quality (67%) is recommended for 1440p on PS5; Balanced or Performance boosts FPS.",
    [UI_MENU_DLSS_MODE_DLAA] = "Native (100%)",
    [UI_MENU_DLSS_MODE_QUALITY] = "Quality",
    [UI_MENU_DLSS_MODE_BALANCED] = "Balanced",
    [UI_MENU_DLSS_MODE_PERFORMANCE] = "Performance",
    [UI_MENU_DLSS_MODE_ULTRA_PERF] = "Ultra Performance",
    [UI_MENU_SCENE_RES] = "3D scene resolution",
    [UI_MENU_SCENE_RES_DESC] =
        "Auto follows the upscaler's optimal internal resolution.\n"
        "Full renders the 3D scene at the full output resolution (heavier on GPU).",
    [UI_MENU_SCENE_RES_AUTO] = "Auto",
    [UI_MENU_SCENE_RES_FULL] = "Full",
    [UI_MENU_SHARPNESS] = "Sharpness",
    [UI_MENU_SHARPNESS_DESC] = "Adjusts RCAS sharpening strength after upscaling.",
    [UI_MENU_SHARPNESS_NO_EFFECT] = "No sharpening at current scale",
    [UI_MENU_LOD_BIAS] = "Texture detail (Mip LOD bias)",
    [UI_MENU_LOD_BIAS_AMD] = "AMD FSR 3.1 rule",
    [UI_MENU_LOD_BIAS_DESC] =
        "Adjusts texture mipmap detail when AMD FSR 3.1 renders the 3D scene below output resolution.\n\n"
        "Off: keeps the game's original texture detail.\n"
        "Auto: sharpens mip selection to match the upscaled output.\n"
        "AMD FSR 3.1 rule: one step sharper per AMD FSR guidelines (recommended on PS5).",
    [UI_MENU_SMAA] = "Anti-aliasing (SMAA)",
    [UI_MENU_SMAA_DESC] = "Post-process edge smoothing.",
    [UI_MENU_SMAA_LOW] = "Low",
    [UI_MENU_SMAA_MEDIUM] = "Medium",
    [UI_MENU_SMAA_HIGH] = "High",
    [UI_MENU_FOV] = "Field of view (FOV)",
    [UI_MENU_FOV_DESC] = "Adjusts the camera field of view percentage (100% = original).",

    [UI_MENU_COLOR_PRESET] = "Color profile",
    [UI_MENU_COLOR_PRESET_DESC] = "Applies a quick color grading preset or Custom sliders.",
    [UI_MENU_COLOR_DEFAULT] = "Default",
    [UI_MENU_COLOR_VIVID] = "Vivid Jungle",
    [UI_MENU_COLOR_CLARITY] = "Clarity",
    [UI_MENU_COLOR_CUSTOM] = "Custom",
    [UI_MENU_COLOR_BRIGHTNESS] = "Brightness",
    [UI_MENU_COLOR_BRIGHTNESS_DESC] = "Adjusts overall picture brightness.",
    [UI_MENU_COLOR_CONTRAST] = "Contrast",
    [UI_MENU_COLOR_CONTRAST_DESC] = "Adjusts contrast between highlights and shadows.",
    [UI_MENU_COLOR_SATURATION] = "Saturation",
    [UI_MENU_COLOR_SATURATION_DESC] = "Adjusts color intensity.",
    [UI_MENU_COLOR_GAMMA] = "Gamma",
    [UI_MENU_COLOR_GAMMA_DESC] = "Fine-tunes midtone gamma curve.",

    [UI_MENU_HDR] = "HDR output",
    [UI_MENU_HDR_DESC] = "Enables HDR10 output on compatible TVs.",
    [UI_MENU_HDR_NATIVE] = "Native game HDR",
    [UI_MENU_HDR_NATIVE_DESC] = "Uses the game's own HDR pipeline directly.",
    [UI_MENU_HDR_PEAK] = "Peak brightness (nits)",
    [UI_MENU_HDR_PEAK_DESC] = "Maximum luminance of your TV in nits.",
    [UI_MENU_HDR_GAME] = "Game paper white (nits)",
    [UI_MENU_HDR_GAME_DESC] = "Reference brightness for 3D gameplay in HDR.",
    [UI_MENU_HDR_UI] = "UI brightness (nits)",
    [UI_MENU_HDR_UI_DESC] = "Reference brightness for HUD and menus in HDR.",

    [UI_MENU_VOLUME] = "Master volume",
    [UI_MENU_VOLUME_DESC] = "Adjusts overall game audio volume.",
    [UI_MENU_AUDIO_CHANNELS] = "Audio channels",
    [UI_MENU_AUDIO_CHANNELS_DESC] = "Selects Stereo or 5.1 Surround audio output.",
    [UI_MENU_CHANNELS_AUTO] = "Auto",
    [UI_MENU_CHANNELS_STEREO] = "Stereo",
    [UI_MENU_CHANNELS_51] = "5.1 Surround",

    [UI_MENU_PAD_LAYOUT] = "DualSense button layout",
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
    [UI_MENU_MOTION] = "DualSense motion / gyro",
    [UI_MENU_MOTION_DESC] = "Enables DualSense gyroscope aiming and motion controls.",
    [UI_MENU_RUMBLE_STRENGTH] = "Vibration strength",
    [UI_MENU_RUMBLE_STRENGTH_DESC] = "Adjusts DualSense rumble intensity (0% disables vibration).",
    [UI_MENU_RUMBLE_CURVE] = "Vibration curve",
    [UI_MENU_RUMBLE_CURVE_DESC] = "Shapes how soft vs strong rumble effects scale.",
    [UI_MENU_RUMBLE_TRIGGERS] = "Trigger feedback",
    [UI_MENU_RUMBLE_TRIGGERS_DESC] = "Routes trigger vibration pulses to DualSense haptics.",
    [UI_MENU_STICK_DEADZONE] = "Stick deadzone",
    [UI_MENU_STICK_DEADZONE_DESC] = "Ignores small DualSense analog stick drift near center.",
    [UI_MENU_PAD_SHORTCUTS] = "DualSense shortcuts",
    [UI_MENU_PAD_SHORTCUTS_DESC] =
        "On: Options + Create opens this menu, and L3 + R3 cycles the FPS overlay.\n\n"
        "Off: All DualSense combinations go directly to the game.",
    [UI_MENU_SHORTCUTS] = "DualSense Shortcuts",
    [UI_MENU_SHORTCUT_READONLY] = "Built-in PlayStation 5 controller combinations:",
    [UI_MENU_SHORTCUT_SETTINGS] = "Open / Close PS5 Menu",
    [UI_MENU_SHORTCUT_SETTINGS_COMBO_DESC] = "Press Options + Create together at any time to open or close this menu.",
    [UI_MENU_SHORTCUT_PERFORMANCE] = "Cycle FPS Overlay",
    [UI_MENU_SHORTCUT_PERFORMANCE_DESC] = "Press L3 + R3 together to cycle Off, FPS, Counter, and Full telemetry.",
    [UI_BINDS_GROUP_BUTTONS] = "DualSense Button Mapping",
    [UI_BINDS_HELP_PAD] = "Select an action and press Cross to rebind it to any DualSense button. Press Square to clear.",
    [UI_BINDS_PRESS_PAD] = "Press a DualSense button for %s",
    [UI_BINDS_CANCEL_HINT] = "Wait %d s to cancel",
    [UI_BINDS_SWAPPED] = "%s swapped with %s",
    [UI_BINDS_RESET] = "Reset DualSense bindings",
    [UI_BINDS_RESET_DESC] = "Restores all DualSense buttons to their default mapping.",

    [UI_MENU_GAME_LANG] = "Game language",
    [UI_MENU_GAME_LANG_DESC] = "Chooses the in-game text and voice language.",
    [UI_MENU_GAME_LANG_AUTO] = "Auto (PS5 System)",
    [UI_MENU_OPERATION_MODE] = "Console mode",
    [UI_MENU_OPERATION_MODE_DESC] =
        "Docked (TV) runs the game with full console rendering settings.\n"
        "Handheld lowers internal detail for extra performance.",
    [UI_MENU_MODE_DOCKED] = "Docked (TV)",
    [UI_MENU_MODE_HANDHELD] = "Handheld (Performance)",
    [UI_MENU_MENU_LANG] = "Menu language",
    [UI_MENU_MENU_LANG_DESC] = "Language used for this PlayStation 5 settings menu.",
    [UI_MENU_MENU_LANG_AUTO] = "Auto (PS5 System)",
    [UI_MENU_REPLAY_THREADS] = "RADV replay threads (experimental)",
    [UI_MENU_REPLAY_THREADS_DESC] =
        "Worker threads recording large Vulkan render passes on PS5 RADV.\n\n"
        "0 (Safe Default): single-worker replay, verified safe on PS5.\n"
        "2 / 4: experimental multi-threaded replay for heavy scenes (may affect stability).",
    [UI_MENU_AMIIBO_OPEN] = "Amiibo folder path",
    [UI_MENU_AMIIBO_OPEN_DESC] =
        "PS5 storage directory scanned for amiibo tag dumps (.bin or Flipper .nfc).\n\n"
        "Copy your dumps into this folder (or subfolders) via FTP; they appear automatically within seconds.",
    [UI_MENU_AMIIBO_EMPTY] =
        "No amiibo files found yet. Copy .bin or Flipper .nfc tag dumps into the dkb-ps5/amiibo/ folder on your PS5 storage, then wait a few seconds.",
    [UI_MENU_AMIIBO_FOLDER] = "Amiibo subfolder",
    [UI_MENU_AMIIBO_FOLDER_DESC] = "Selects which subfolder inside dkb-ps5/amiibo/ is listed below.",
    [UI_MENU_AMIIBO_TOP] = "Root folder",
    [UI_MENU_AMIIBO] = "Active amiibo tag",
    [UI_MENU_AMIIBO_DESC] =
        "Selects the virtual amiibo tag presented to the game's NFC reader.\n\n"
        "Pick a tag here, then trigger amiibo scanning in-game. None disables the virtual NFC reader.",
    [UI_MENU_AMIIBO_NONE] = "None",
    [UI_MENU_RESET] = "Restore recommended PS5 defaults",
    [UI_MENU_RESET_DESC] =
        "Resets display, graphics, sound, and control settings to the verified PlayStation 5 defaults "
        "(2560x1440, AMD FSR 3.1, 60 FPS, safe PS5 Vulkan pipeline settings).",
    [UI_MENU_RESET_CONFIRM] = "Restore all settings to the recommended PlayStation 5 defaults?",
    [UI_MENU_RESET_YES] = "Restore Defaults",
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
};

static const char *const kPs5TextEs[UI_TEXT_COUNT] = {
    [UI_MENU_TITLE] = "Donkey Kong Bananza · PS5",
    [UI_MENU_TAB_DISPLAY] = "Pantalla",
    [UI_MENU_TAB_GRAPHICS] = "Gráficos",
    [UI_MENU_TAB_GAME] = "Juego",
    [UI_MENU_TAB_SOUND] = "Sonido",
    [UI_MENU_TAB_CONTROLS] = "Controles",
    [UI_MENU_TAB_AMIIBO] = "Amiibo",
    [UI_MENU_CONTINUE] = "Continuar",
    [UI_MENU_QUIT] = "Salir del juego",
    [UI_MENU_ON] = "Activado",
    [UI_MENU_OFF] = "Desactivado",
    [UI_MENU_AUTO] = "Automático",
    [UI_MENU_IS_DEFAULT] = "predeterminado",
    [UI_MENU_AFTER_RESTART] = "Se aplica al reiniciar el juego.",
    [UI_MENU_SET_BY_ENV] = "Fijado por la configuración del sistema.",
    [UI_MENU_SAVE_FAILED] = "No se pudo guardar dkb.ini en el almacenamiento de PS5",
    [UI_MENU_VERSION] = "PS5 %s · Juego %s",

    [UI_MENU_RESOLUTION_GROUP] = "Video y Resolución",
    [UI_MENU_FRAME_RATE_GROUP] = "Rendimiento y Cuadros por Segundo",
    [UI_MENU_DISPLAY_OUTPUT] = "Monitor de Rendimiento",
    [UI_MENU_RENDER_OPTIONS] = "Escalado y Calidad de Imagen",
    [UI_MENU_COLOR] = "Calibración de Color",
    [UI_MENU_HDR_GROUP] = "Salida HDR",

    [UI_MENU_OUTPUT_RES] = "Resolución de salida",
    [UI_MENU_OUTPUT_RES_DESC] =
        "Ajusta la resolución de pantalla en PS5 y el renderizado del juego.\n\n"
        "2560 x 1440 ofrece mayor nitidez con AMD FSR 3.1.\n"
        "1920 x 1080 da mayor fluidez hacia 60 FPS.",
    [UI_MENU_WIDE_RES] = "Resolución de salida",
    [UI_MENU_WIDE_RES_DESC] =
        "Ajusta la resolución de pantalla en PS5 y el renderizado del juego.\n\n"
        "2560 x 1440 ofrece mayor nitidez con AMD FSR 3.1.\n"
        "1920 x 1080 da mayor fluidez hacia 60 FPS.",

    [UI_MENU_FPS_LIMIT] = "Límite de FPS",
    [UI_MENU_DKB_FPS_LIMIT_DESC] =
        "Limita la tasa de cuadros objetivo en PlayStation 5.\n\n"
        "60 FPS es recomendado para TVs estándar; 30 FPS ofrece ritmo más constante.",
    [UI_MENU_FPS_30] = "30 FPS",
    [UI_MENU_FPS_60] = "60 FPS",
    [UI_MENU_FPS_120] = "120 FPS",
    [UI_MENU_FPS_DISPLAY] = "Frecuencia del TV",
    [UI_MENU_FPS_DISPLAY_HZ] = "TV (%.0f Hz)",
    [UI_MENU_FPS_NEEDS_REALTIME] = "Requiere ritmo en tiempo real.",
    [UI_MENU_DKB_REALTIME] = "Ritmo en tiempo real",
    [UI_MENU_DKB_REALTIME_DESC] =
        "Mantiene la velocidad del juego sincronizada al tiempo real sin importar los FPS.\n\n"
        "Déjalo activado para jugar fluido a 60/120 FPS.",

    [UI_MENU_FRAME_GEN] = "Generación de cuadros",
    [UI_MENU_FRAME_GEN_DESC] =
        "Genera cuadros intermedios con AMD FSR 3.1 sobre FIFO de PS5.\n\n"
        "En TV de 60 Hz fija 30 FPS reales para mostrar 60 FPS fluidos.\n"
        "En TV de 120 Hz interpola hasta 60 -> 120 FPS (sube el límite y reinicia).",
    [UI_MENU_FRAME_GEN_2X] = "2x (AMD FSR 3.1)",
    [UI_MENU_FRAME_GEN_VSYNC] = "60 Hz activo: 30 reales -> 60 FPS (usa 120 Hz + reiniciar para 90-120 FPS)",

    [UI_MENU_PRESENT] = "Sincronización vertical",
    [UI_MENU_PRESENT_DESC] =
        "VSync evita cortes en la imagen y mantiene ritmo estable.\n"
        "Mailbox reduce latencia y es necesario para Generación de cuadros 2x.",
    [UI_MENU_PRESENT_VSYNC] = "VSync",
    [UI_MENU_PRESENT_MAILBOX] = "Mailbox (Baja latencia)",
    [UI_MENU_PRESENT_IN_USE] = "en uso: %s",

    [UI_MENU_PERF_OVERLAY] = "Monitor de rendimiento",
    [UI_MENU_PERF_OVERLAY_DESC] =
        "Muestra los FPS y tiempos de cuadro en la esquina superior derecha.\n\n"
        "Presiona L3 + R3 en el DualSense para cambiar de modo en partida.",
    [UI_MENU_PERF_OFF] = "Desactivado",
    [UI_MENU_PERF_FPS] = "Etiqueta FPS",
    [UI_MENU_PERF_COUNTER] = "Contador FPS minimalista",
    [UI_MENU_PERF_FULL] = "Telemetría completa",
    [UI_PERF_LINE_FPS] = "%.0f FPS",
    [UI_PERF_FPS_LABEL] = "FPS",

    [UI_MENU_UPSCALER] = "Escalador",
    [UI_MENU_UPSCALER_DESC] =
        "AMD FSR 3.1 ofrece escalado temporal nítido optimizado para la GPU RDNA 2 de PS5.\n"
        "Original del juego usa el escalado nativo del título.",
    [UI_MENU_UPSCALER_GAME] = "Original del juego",
    [UI_MENU_UPSCALER_FSR3] = "AMD FSR 3.1",
    [UI_MENU_DLSS_MODE] = "Calidad FSR 3.1",
    [UI_MENU_DLSS_MODE_DESC] =
        "Controla la resolución 3D interna antes del escalado AMD FSR 3.1.\n\n"
        "Calidad es recomendado a 1440p en PS5; Equilibrado o Rendimiento suben los FPS.",
    [UI_MENU_DLSS_MODE_DLAA] = "Nativo (100%)",
    [UI_MENU_DLSS_MODE_QUALITY] = "Calidad",
    [UI_MENU_DLSS_MODE_BALANCED] = "Equilibrado",
    [UI_MENU_DLSS_MODE_PERFORMANCE] = "Rendimiento",
    [UI_MENU_DLSS_MODE_ULTRA_PERF] = "Ultra Rendimiento",
    [UI_MENU_SCENE_RES] = "Resolución de escena 3D",
    [UI_MENU_SCENE_RES_DESC] =
        "Automático sigue la resolución interna óptima del escalador.\n"
        "Completa renderiza el 3D al 100% de la resolución de salida (más exigente).",
    [UI_MENU_SCENE_RES_AUTO] = "Automático",
    [UI_MENU_SCENE_RES_FULL] = "Completa",
    [UI_MENU_SHARPNESS] = "Nitidez",
    [UI_MENU_SHARPNESS_DESC] = "Ajusta la intensidad de nitidez RCAS tras el escalado.",
    [UI_MENU_SHARPNESS_NO_EFFECT] = "Sin efecto en la escala actual",
    [UI_MENU_LOD_BIAS] = "Detalle de texturas (Mip LOD bias)",
    [UI_MENU_LOD_BIAS_AMD] = "Regla AMD FSR 3.1",
    [UI_MENU_LOD_BIAS_DESC] =
        "Ajusta el nivel de detalle de texturas cuando AMD FSR 3.1 renderiza el 3D por debajo de la salida.\n\n"
        "Desactivado: mantiene el detalle original del juego.\n"
        "Automático: ajusta los mipmaps a la resolución escalada.\n"
        "Regla AMD FSR 3.1: un paso más nítido según la guía oficial de AMD (recomendado en PS5).",
    [UI_MENU_SMAA] = "Suavizado (SMAA)",
    [UI_MENU_SMAA_DESC] = "Suavizado de bordes en post-procesado.",
    [UI_MENU_SMAA_LOW] = "Bajo",
    [UI_MENU_SMAA_MEDIUM] = "Medio",
    [UI_MENU_SMAA_HIGH] = "Alto",
    [UI_MENU_FOV] = "Campo de visión (FOV)",
    [UI_MENU_FOV_DESC] = "Ajusta la apertura de la cámara en porcentaje (100% = original).",

    [UI_MENU_COLOR_PRESET] = "Perfil de color",
    [UI_MENU_COLOR_PRESET_DESC] = "Aplica un perfil rápido de color o ajusta los controles manualmente.",
    [UI_MENU_COLOR_DEFAULT] = "Predeterminado",
    [UI_MENU_COLOR_VIVID] = "Jungla Vívida",
    [UI_MENU_COLOR_CLARITY] = "Claridad",
    [UI_MENU_COLOR_CUSTOM] = "Personalizado",
    [UI_MENU_COLOR_BRIGHTNESS] = "Brillo",
    [UI_MENU_COLOR_BRIGHTNESS_DESC] = "Ajusta el brillo general de la imagen.",
    [UI_MENU_COLOR_CONTRAST] = "Contraste",
    [UI_MENU_COLOR_CONTRAST_DESC] = "Ajusta el contraste entre luces y sombras.",
    [UI_MENU_COLOR_SATURATION] = "Saturación",
    [UI_MENU_COLOR_SATURATION_DESC] = "Ajusta la intensidad de los colores.",
    [UI_MENU_COLOR_GAMMA] = "Gamma",
    [UI_MENU_COLOR_GAMMA_DESC] = "Ajuste fino de tonos medios.",

    [UI_MENU_HDR] = "Salida HDR",
    [UI_MENU_HDR_DESC] = "Activa salida HDR10 en televisores compatibles.",
    [UI_MENU_HDR_NATIVE] = "HDR nativo del juego",
    [UI_MENU_HDR_NATIVE_DESC] = "Usa directamente el pipeline HDR interno del juego.",
    [UI_MENU_HDR_PEAK] = "Brillo pico (nits)",
    [UI_MENU_HDR_PEAK_DESC] = "Luminancia máxima de tu televisor en nits.",
    [UI_MENU_HDR_GAME] = "Brillo del juego (nits)",
    [UI_MENU_HDR_GAME_DESC] = "Brillo de referencia del mundo 3D en HDR.",
    [UI_MENU_HDR_UI] = "Brillo de interfaz (nits)",
    [UI_MENU_HDR_UI_DESC] = "Brillo de referencia para textos y menús en HDR.",

    [UI_MENU_VOLUME] = "Volumen general",
    [UI_MENU_VOLUME_DESC] = "Ajusta el volumen general del audio del juego.",
    [UI_MENU_AUDIO_CHANNELS] = "Canales de audio",
    [UI_MENU_AUDIO_CHANNELS_DESC] = "Elige salida Estéreo o sonido envolvente 5.1.",
    [UI_MENU_CHANNELS_AUTO] = "Automático",
    [UI_MENU_CHANNELS_STEREO] = "Estéreo",
    [UI_MENU_CHANNELS_51] = "5.1 Envolvente",

    [UI_MENU_PAD_LAYOUT] = "Distribución DualSense",
    [UI_MENU_PAD_LAYOUT_DESC] =
        "PlayStation (Occidental): Cruz confirma, Círculo cancela.\n"
        "Nintendo: Círculo confirma, Cruz cancela.",
    [UI_MENU_PAD_LAYOUT_AUTO] = "Automático (PlayStation)",
    [UI_MENU_PAD_LAYOUT_NINTENDO] = "Nintendo (Círculo confirma)",
    [UI_MENU_PAD_LAYOUT_XBOX] = "PlayStation (Cruz confirma)",
    [UI_MENU_PAD_LAYOUT_XBOX_PROMPTS] = "PlayStation + Iconos PS",
    [UI_MENU_PAD_LAYOUT_IN_USE] = "en uso: %s",
    [UI_MENU_PAD_LAYOUT_PROMPTS_MISSING] = "Pack de iconos PS no instalado",
    [UI_MENU_PAD_LAYOUT_PROMPTS_RESTART] = "Los iconos cambian al reiniciar",
    [UI_MENU_MOTION] = "Giroscopio DualSense",
    [UI_MENU_MOTION_DESC] = "Activa el sensor de movimiento y apuntado por giroscopio del DualSense.",
    [UI_MENU_RUMBLE_STRENGTH] = "Intensidad de vibración",
    [UI_MENU_RUMBLE_STRENGTH_DESC] = "Ajusta la fuerza de vibración del DualSense (0% la desactiva).",
    [UI_MENU_RUMBLE_CURVE] = "Curva de vibración",
    [UI_MENU_RUMBLE_CURVE_DESC] = "Ajusta la respuesta entre vibraciones suaves y fuertes.",
    [UI_MENU_RUMBLE_TRIGGERS] = "Vibración en gatillos",
    [UI_MENU_RUMBLE_TRIGGERS_DESC] = "Envía los pulsos de gatillos a la háptica del DualSense.",
    [UI_MENU_STICK_DEADZONE] = "Zona muerta de sticks",
    [UI_MENU_STICK_DEADZONE_DESC] = "Ignora pequeños desplazamientos involuntarios en el centro de los sticks.",
    [UI_MENU_PAD_SHORTCUTS] = "Atajos del DualSense",
    [UI_MENU_PAD_SHORTCUTS_DESC] =
        "Activado: Options + Create abre este menú, y L3 + R3 cambia el contador de FPS.\n\n"
        "Desactivado: Todas las combinaciones pasan directo al juego.",
    [UI_MENU_SHORTCUTS] = "Atajos del DualSense",
    [UI_MENU_SHORTCUT_READONLY] = "Combinaciones rápidas en PlayStation 5:",
    [UI_MENU_SHORTCUT_SETTINGS] = "Abrir / Cerrar Menú PS5",
    [UI_MENU_SHORTCUT_SETTINGS_COMBO_DESC] = "Presiona Options + Create juntos en cualquier momento para abrir o cerrar este menú.",
    [UI_MENU_SHORTCUT_PERFORMANCE] = "Cambiar Monitor FPS",
    [UI_MENU_SHORTCUT_PERFORMANCE_DESC] = "Presiona L3 + R3 juntos para alternar entre Desactivado, FPS, Contador y Completo.",
    [UI_BINDS_GROUP_BUTTONS] = "Mapeo de Botones DualSense",
    [UI_BINDS_HELP_PAD] = "Selecciona una acción y presiona Cruz para reasignarla a cualquier botón del DualSense. Cuadrado borra.",
    [UI_BINDS_PRESS_PAD] = "Presiona un botón del DualSense para %s",
    [UI_BINDS_CANCEL_HINT] = "Espera %d s para cancelar",
    [UI_BINDS_SWAPPED] = "%s intercambiado con %s",
    [UI_BINDS_RESET] = "Restaurar botones DualSense",
    [UI_BINDS_RESET_DESC] = "Devuelve todos los botones del DualSense a su asignación predeterminada.",

    [UI_MENU_GAME_LANG] = "Idioma del juego",
    [UI_MENU_GAME_LANG_DESC] = "Elige el idioma de textos y voces dentro del juego.",
    [UI_MENU_GAME_LANG_AUTO] = "Automático (Sistema PS5)",
    [UI_MENU_OPERATION_MODE] = "Modo de consola",
    [UI_MENU_OPERATION_MODE_DESC] =
        "TV (Acoplado) usa la configuración completa de consola.\n"
        "Portátil reduce detalle interno para mayor rendimiento.",
    [UI_MENU_MODE_DOCKED] = "TV (Acoplado)",
    [UI_MENU_MODE_HANDHELD] = "Portátil (Rendimiento)",
    [UI_MENU_MENU_LANG] = "Idioma del menú",
    [UI_MENU_MENU_LANG_DESC] = "Idioma usado en este menú de ajustes de PlayStation 5.",
    [UI_MENU_MENU_LANG_AUTO] = "Automático (Sistema PS5)",
    [UI_MENU_REPLAY_THREADS] = "Hilos de grabación RADV (experimental)",
    [UI_MENU_REPLAY_THREADS_DESC] =
        "Hilos que graban pases de renderizado grandes en Vulkan RADV de PS5.\n\n"
        "0 (Predeterminado seguro): grabación en un hilo, verificada y estable en PS5.\n"
        "2 / 4: grabación multihilo experimental para escenas exigentes (puede afectar estabilidad).",
    [UI_MENU_AMIIBO_OPEN] = "Ruta de carpeta amiibo",
    [UI_MENU_AMIIBO_OPEN_DESC] =
        "Directorio de almacenamiento en PS5 donde se buscan volcados amiibo (.bin o Flipper .nfc).\n\n"
        "Copia tus archivos a esta carpeta (o subcarpetas) por FTP; aparecerán automáticamente en unos segundos.",
    [UI_MENU_AMIIBO_EMPTY] =
        "Aún no hay archivos amiibo. Copia tus volcados .bin o Flipper .nfc en la carpeta dkb-ps5/amiibo/ de tu PS5 y espera unos segundos.",
    [UI_MENU_AMIIBO_FOLDER] = "Subcarpeta de amiibo",
    [UI_MENU_AMIIBO_FOLDER_DESC] = "Elige qué subcarpeta dentro de dkb-ps5/amiibo/ se muestra abajo.",
    [UI_MENU_AMIIBO_TOP] = "Carpeta raíz",
    [UI_MENU_AMIIBO] = "Amiibo en el lector",
    [UI_MENU_AMIIBO_DESC] =
        "Selecciona el amiibo virtual que el juego leerá al pedir un escaneo NFC.\n\n"
        "Elige uno aquí y activa la lectura amiibo en el juego. Ninguno desactiva el lector virtual.",
    [UI_MENU_AMIIBO_NONE] = "Ninguno",
    [UI_MENU_RESET] = "Restaurar ajustes recomendados de PS5",
    [UI_MENU_RESET_DESC] =
        "Devuelve pantalla, gráficos, sonido y controles a los valores verificados para PlayStation 5 "
        "(2560x1440, AMD FSR 3.1, 60 FPS y ajustes seguros de Vulkan para PS5).",
    [UI_MENU_RESET_CONFIRM] = "¿Restaurar todos los ajustes a los valores recomendados de PlayStation 5?",
    [UI_MENU_RESET_YES] = "Restaurar",
    [UI_MENU_RESET_NO] = "Cancelar",

    /* Action names & DKB descriptions in Spanish */
    [UI_BIND_A] = "Botón A (Confirmar / Saltar)",
    [UI_BIND_B] = "Botón B (Cancelar / Golpe abajo)",
    [UI_BIND_X] = "Botón X (Golpe arriba)",
    [UI_BIND_Y] = "Botón Y (Golpe adelante)",
    [UI_BIND_LCLICK] = "Stick Izquierdo (L3)",
    [UI_BIND_RCLICK] = "Stick Derecho (R3)",
    [UI_BIND_L] = "L1 (Cámara / Acción)",
    [UI_BIND_R] = "R1 (Palmada sonar)",
    [UI_BIND_ZL] = "L2 (Rodar)",
    [UI_BIND_ZR] = "R2 (Arrancar / Lanzar)",
    [UI_BIND_PLUS] = "Options (+)",
    [UI_BIND_MINUS] = "Create (Mapa)",
    [UI_BIND_LEFT] = "Cruceta Izquierda",
    [UI_BIND_UP] = "Cruceta Arriba",
    [UI_BIND_RIGHT] = "Cruceta Derecha",
    [UI_BIND_DOWN] = "Cruceta Abajo",

    [UI_PAD_CROSS] = "Cruz",
    [UI_PAD_CIRCLE] = "Círculo",
    [UI_PAD_SQUARE] = "Cuadrado",
    [UI_PAD_TRIANGLE] = "Triángulo",
    [UI_PAD_L] = "L1",
    [UI_PAD_R] = "R1",
    [UI_PAD_ZL] = "L2",
    [UI_PAD_ZR] = "R2",
    [UI_PAD_LSTICK] = "L3",
    [UI_PAD_RSTICK] = "R3",
    [UI_PAD_START] = "Options",
    [UI_PAD_BACK] = "Create",
    [UI_PAD_TOUCHPAD] = "Panel táctil",

    /* Performance overlay in Spanish */
    [UI_MENU_OV_FPS] = "%.0f FPS",
    [UI_MENU_OV_FRAME_MS] = "%.1f ms",
    [UI_MENU_OV_MAX_MS] = "máx. %.1f ms",
    [UI_MENU_OV_NONE] = "-",
    [UI_MENU_OV_REPLAY] = "Preparación GPU",
    [UI_MENU_OV_GPU_TIME] = "Tiempo GPU",
    [UI_MENU_OV_PIPE_WAIT] = "Espera de pipelines",
    [UI_MENU_OV_SHADER_WAIT] = "Espera de shaders",
    [UI_MENU_OV_TEX_UPLOADS] = "Cargas de texturas",
    [UI_MENU_OV_WINDOW] = "Pantalla PS5",
    [UI_MENU_OV_OUTPUT] = "Salida del juego",
    [UI_MENU_OV_SCENE] = "Escena 3D",
    [UI_MENU_OV_SCALING] = "Escalado",
    [UI_MENU_OV_LIMIT] = "Límite FPS",
    [UI_MENU_OV_PRESENT] = "Sincronización",
    [UI_MENU_OV_GAME_TIMING] = "Ritmo del juego",
    [UI_MENU_OV_NO_UPSCALER] = "nativo",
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
    PS5_UI_TEXT_END,
    PS5_UI_EXTRA_COUNT = PS5_UI_TEXT_END - UI_TEXT_COUNT,
};

static const char *const kPs5ExtraEn[PS5_UI_EXTRA_COUNT] = {
    [PS5_UI_OBJMV - UI_TEXT_COUNT] = "Object motion vectors",
    [PS5_UI_OBJMV_DESC - UI_TEXT_COUNT] =
        "Exports per-object motion vectors for rigid meshes, terrain, and characters to AMD FSR 3.1.\n\n"
        "On (recommended): eliminates ghosting on moving objects and characters.\n"
        "Off: camera-only motion vectors.",
    [PS5_UI_REACTIVE_MASK - UI_TEXT_COUNT] = "FSR 3.1 reactive mask",
    [PS5_UI_REACTIVE_MASK_DESC - UI_TEXT_COUNT] =
        "Generates a per-frame reactive mask before AMD FSR 3.1 upscaling to prevent smearing on faces, effects, and fast motion.\n\n"
        "On is recommended on PS5.",
    [PS5_UI_FSR3_SHARPNESS - UI_TEXT_COUNT] = "FSR 3.1 sharpness (RCAS)",
    [PS5_UI_FSR3_SHARPNESS_DESC - UI_TEXT_COUNT] =
        "Applies AMD FidelityFX RCAS sharpening inside the FSR 3.1 pass before HUD composition (0% = off).\n\n"
        "Unlike Window Sharpness, this sharpens only the 3D scene.",
    [PS5_UI_REPLAY_SAFE_DEFAULT - UI_TEXT_COUNT] = "0 (Safe Default)",
};

static const char *const kPs5ExtraEs[PS5_UI_EXTRA_COUNT] = {
    [PS5_UI_OBJMV - UI_TEXT_COUNT] = "Vectores de movimiento de objetos",
    [PS5_UI_OBJMV_DESC - UI_TEXT_COUNT] =
        "Exporta vectores de movimiento por objeto para mallas, terreno y personajes hacia AMD FSR 3.1.\n\n"
        "Activado (recomendado): reduce estelas y ghosting en objetos y personajes en movimiento.\n"
        "Desactivado: solo vectores de cámara.",
    [PS5_UI_REACTIVE_MASK - UI_TEXT_COUNT] = "Máscara reactiva FSR 3.1",
    [PS5_UI_REACTIVE_MASK_DESC - UI_TEXT_COUNT] =
        "Genera una máscara reactiva por cuadro antes de AMD FSR 3.1 para evitar borrosidad en rostros, efectos y movimiento rápido.\n\n"
        "Se recomienda Activado en PS5.",
    [PS5_UI_FSR3_SHARPNESS - UI_TEXT_COUNT] = "Nitidez FSR 3.1 (RCAS)",
    [PS5_UI_FSR3_SHARPNESS_DESC - UI_TEXT_COUNT] =
        "Aplica nitidez AMD FidelityFX RCAS dentro del pase FSR 3.1 antes del HUD (0% = desactivado).\n\n"
        "A diferencia de la nitidez de salida, solo afecta a la escena 3D.",
    [PS5_UI_REPLAY_SAFE_DEFAULT - UI_TEXT_COUNT] = "0 (Predeterminado seguro)",
};

static int dkb_ps5_is_spanish_code(const char *s) {
    return s && (s[0] == 'e' || s[0] == 'E') && (s[1] == 's' || s[1] == 'S') &&
           (s[2] == '\0' || s[2] == '-' || s[2] == '_');
}

int dkb_ps5_menu_lang_is_es(void) {
    static _Atomic int cached_es = -1;
    static _Atomic unsigned seen_ver = ~0u;
    unsigned v = cfg_version();
    if (v != atomic_load_explicit(&seen_ver, memory_order_relaxed)) {
        const char *m = cfg_value("DKB_MENU_LANG");
        int is_es = 0;
        if (m && !strcmp(m, "es")) {
            is_es = 1;
        } else if (m && !strcmp(m, "en")) {
            is_es = 0;
        } else {
            const char *sys = plat_ui_language();
            const char *gl = cfg_value("DKB_LANG");
            if (dkb_ps5_is_spanish_code(sys) || dkb_ps5_is_spanish_code(gl)) {
                is_es = 1;
            }
        }
        atomic_store_explicit(&cached_es, is_es, memory_order_relaxed);
        atomic_store_explicit(&seen_ver, v, memory_order_relaxed);
    }
    return atomic_load_explicit(&cached_es, memory_order_relaxed) == 1;
}

const char *dkb_ps5_menu_text(UiTextId id) {
    unsigned idx = (unsigned)id;
    if (idx >= UI_TEXT_COUNT) {
        unsigned e = idx - UI_TEXT_COUNT;
        if (e >= PS5_UI_EXTRA_COUNT) return "";
        if (dkb_ps5_menu_lang_is_es() && kPs5ExtraEs[e] && kPs5ExtraEs[e][0]) {
            return kPs5ExtraEs[e];
        }
        return (kPs5ExtraEn[e] && kPs5ExtraEn[e][0]) ? kPs5ExtraEn[e] : "";
    }
    if (dkb_ps5_menu_lang_is_es()) {
        if (kPs5TextEs[id] && kPs5TextEs[id][0]) return kPs5TextEs[id];
    }
    if (kPs5TextEn[id] && kPs5TextEn[id][0]) return kPs5TextEn[id];
    return ui_text_in("en", id);
}
