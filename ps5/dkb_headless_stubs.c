/*
 * dkb-ps5-recomp — Phase 1 PS5 headless stubs for Phase 2/3 external subsystems.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Weak definitions for window/UI/Vulkan/SDL3/VPX/probe symbols referenced by the
 * core dkb-pc-recomp runtime in headless (gfx_null) mode. Phase 2 and Phase 3
 * translation units override these cleanly with strong definitions.
 */
#include <setjmp.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <SDL3/SDL.h>
#include <vpx/vp8dx.h>
#include <vpx/vpx_decoder.h>

#include "dkb_plat_ps5.h"
#include "gfx.h"
#include "host.h"
#include "input.h"
#include "input_wsys.h"
#include "platform/platform.h"
#include "swkbd.h"
#include "ui/menu.h"
#if defined(DKB_PS5_VULKAN)
#include "vk_dlssg.h"
#endif

#define WEAK __attribute__((weak))

/* ---- FreeBSD / PS5 libc setjmp shim (hostfn.c calls _longjmp on POSIX) ---- */
WEAK void _longjmp(jmp_buf env, int val) {
    longjmp(env, val);
}

/* ---- Weak fallback for v0.6.0 mod code-patch table (overridden by generated modules.c) ---- */
WEAK const RtModPatch rt_mod_patches[] = {
    {0, 0, 0, 0},
};
WEAK const int rt_mod_patch_count = 0;

#if !defined(DKB_PS5_VULKAN)
/* ---- Null graphics backend fallback for Vulkan references in main.c / sysinfo.c ---- */
WEAK const GfxBackend gfx_vulkan_backend = {0};

WEAK int vk_backend_selftest(void) {
    return 0;
}

WEAK int vk_driver_env_apply(void) {
    return 0;
}
#endif

/* ---- Standalone probe entry points skipped in libdkbrt_*_ps5.a ---- */
WEAK int probe_cfg(void) { return 0; }
WEAK int probe_gfx_abi(void) { return 0; }
WEAK int probe_vkdevice(void) { return 0; }
WEAK int probe_nvn(void) { return 0; }
WEAK int probe_nvn_tex(void) { return 0; }
WEAK int probe_window(void) { return 0; }
WEAK int probe_shader(void) { return 0; }
WEAK int probe_geometry_shader(void) { return 0; }
WEAK int probe_vkgeometry(void) { return 0; }
WEAK int probe_vkgeometry_passthrough(void) { return 0; }
WEAK int probe_vkgeometry_ordering(void) { return 0; }
WEAK int probe_vkmem(void) { return 0; }
WEAK int probe_vkexec(void) { return 0; }
WEAK int probe_astc(void) { return 0; }
WEAK int probe_vkcopy_astc(void) { return 0; }
WEAK int probe_vkpool(void) { return 0; }
WEAK int probe_vkreset(void) { return 0; }
WEAK int probe_vkclear(void) { return 0; }
WEAK int probe_movie(void) { return 0; }
WEAK int probe_splash(void) { return 0; }
WEAK int probe_aoc(void) { return 0; }
WEAK int probe_kernel(void) { return 0; }
WEAK int probe_services(void) { return 0; }

#if !defined(DKB_PS5_VULKAN)
/* ---- Window / display / vsync / menu seams (provided by gfx_window.c + dkb_display_ps5.c + ui/menu.cpp in Vulkan mode) ---- */
WEAK void gfx_exit_release(void) {}
WEAK void gfx_window_start(void) {}
WEAK void gfx_window_resize(int client_w, int client_h) { (void)client_w; (void)client_h; }
WEAK int gfx_window_exiting(void) { return 0; }
WEAK int gfx_window_closing(void) { return 0; }
WEAK int gfx_window_dirty(void) { return 0; }
WEAK int gfx_window_take_dirty(void) { return 0; }
WEAK void gfx_vsync_bind(uint64_t system_event) { (void)system_event; }
WEAK uint64_t gfx_vsync_ticks(void) { return 0; }
WEAK uint64_t gfx_vsync_time_ns(uint64_t tick) { (void)tick; return 0; }
WEAK double gfx_window_refresh_hz(void) { return 60.0; }
WEAK double gfx_vsync_hz(void) { return 60.0; }
WEAK int gfx_window_hdr10(void) { return 0; }
WEAK int gfx_window_focused(void) { return 1; }
WEAK unsigned gfx_window_focus_messages(void) { return 0; }
WEAK void gfx_window_apply_settings(void) {}
WEAK void gfx_window_toggle_fullscreen(void) {}
WEAK void gfx_window_request_close(void) {}
WEAK int gfx_cfg_window_mode(void) { return 2; }
WEAK int gfx_cfg_fullscreen(void) { return 1; }
WEAK int gfx_window_monitor_size(int *w, int *h) {
    if (w) *w = 1920;
    if (h) *h = 1080;
    return 1;
}
WEAK unsigned gfx_window_dpi(void) { return 96; }
WEAK const char *gfx_window_present_mode(void) { return "fifo"; }
WEAK void gfx_exit_log(void) {}

WEAK int menu_is_open(void) { return 0; }
WEAK void menu_toggle(void) {}
WEAK void menu_perf_cycle(void) {}
#endif

/* ---- Switch 2 BLE transport (switch2.h) ---- */
WEAK void switch2_start(void) {}

#if !defined(DKB_PS5_VULKAN)
/* ---- Window keyboard / mouse (input_wsys.h) — overridden by dkb_sdl_shim.c in Vulkan mode ---- */
WEAK int ikb_foreground(void) { return 1; }
WEAK int ikb_down(int key) { (void)key; return 0; }
WEAK int ikb_escape(void) { return 0; }
WEAK int ikb_captured(void) { return 0; }
WEAK void ikb_mouse_take(int32_t *dx, int32_t *dy) {
    if (dx) *dx = 0;
    if (dy) *dy = 0;
}
WEAK void ikb_cursor_update(void) {}
WEAK void ikb_menu_closed(void) {}
WEAK uint32_t input_key_char(int key) { (void)key; return 0; }
WEAK int input_flight_key(void) { return 0; }

/* ---- Software keyboard front-end (swkbd.h) — overridden by dkb_sdl_shim.c in Vulkan mode ---- */
WEAK int text_entry_run(const SwkbdRequest *req, uint16_t *out, size_t cap, size_t *n) {
    (void)req;
    if (out && cap > 0) out[0] = 0;
    if (n) *n = 0;
    return 0;
}

/* ---- SDL3 Phase 1 headless stubs ---- */
WEAK bool SDLCALL SDL_Init(Uint32 flags) { (void)flags; return true; }
WEAK bool SDLCALL SDL_InitSubSystem(Uint32 flags) { (void)flags; return true; }
WEAK void SDLCALL SDL_QuitSubSystem(Uint32 flags) { (void)flags; }
WEAK Uint32 SDLCALL SDL_WasInit(Uint32 flags) { (void)flags; return 0; }
WEAK const char * SDLCALL SDL_GetError(void) { return "PS5 Phase 1 headless SDL3 stub"; }
WEAK void SDLCALL SDL_free(void *mem) { free(mem); }
WEAK bool SDLCALL SDL_SetHint(const char *name, const char *value) { (void)name; (void)value; return true; }
WEAK bool SDLCALL SDL_SetHintWithPriority(const char *name, const char *value, SDL_HintPriority priority) {
    (void)name; (void)value; (void)priority;
    return true;
}
WEAK const char * SDLCALL SDL_GetHint(const char *name) { (void)name; return NULL; }
WEAK bool SDLCALL SDL_GetHintBoolean(const char *name, bool default_value) { (void)name; return default_value; }
WEAK bool SDLCALL SDL_GetBooleanProperty(SDL_PropertiesID props, const char *name, bool default_value) {
    (void)props; (void)name;
    return default_value;
}
WEAK Uint64 SDLCALL SDL_GetTicksNS(void) { return plat_now_ns(); }
WEAK Uint32 SDLCALL SDL_rand_bits(void) { return 0; }
WEAK void SDLCALL SDL_GUIDToString(SDL_GUID guid, char *pszGUID, int cbGUID) {
    (void)guid;
    if (pszGUID && cbGUID > 0) pszGUID[0] = '\0';
}
WEAK void SDLCALL SDL_GetJoystickGUIDInfo(SDL_GUID guid, Uint16 *vendor, Uint16 *product, Uint16 *version, Uint16 *crc16) {
    (void)guid;
    if (vendor) *vendor = 0;
    if (product) *product = 0;
    if (version) *version = 0;
    if (crc16) *crc16 = 0;
}

/* SDL3 audio */
WEAK SDL_AudioDeviceID * SDLCALL SDL_GetAudioPlaybackDevices(int *count) {
    if (count) *count = 0;
    return NULL;
}
WEAK const char * SDLCALL SDL_GetAudioDeviceName(SDL_AudioDeviceID devid) {
    (void)devid;
    return "PS5 Null Audio";
}
WEAK bool SDLCALL SDL_GetAudioDeviceFormat(SDL_AudioDeviceID devid, SDL_AudioSpec *spec, int *sample_frames) {
    (void)devid;
    if (spec) {
        spec->format = SDL_AUDIO_F32;
        spec->channels = 2;
        spec->freq = 48000;
    }
    if (sample_frames) *sample_frames = 512;
    return true;
}
WEAK SDL_AudioStream * SDLCALL SDL_OpenAudioDeviceStream(
    SDL_AudioDeviceID devid,
    const SDL_AudioSpec *spec,
    SDL_AudioStreamCallback callback,
    void *userdata
) {
    (void)devid; (void)spec; (void)callback; (void)userdata;
    return NULL;
}
WEAK SDL_AudioDeviceID SDLCALL SDL_GetAudioStreamDevice(SDL_AudioStream *stream) { (void)stream; return 0; }
WEAK bool SDLCALL SDL_PutAudioStreamData(SDL_AudioStream *stream, const void *buf, int len) {
    (void)stream; (void)buf; (void)len;
    return true;
}
WEAK bool SDLCALL SDL_ClearAudioStream(SDL_AudioStream *stream) { (void)stream; return true; }
WEAK bool SDLCALL SDL_ResumeAudioStreamDevice(SDL_AudioStream *stream) { (void)stream; return true; }
WEAK bool SDLCALL SDL_PauseAudioStreamDevice(SDL_AudioStream *stream) { (void)stream; return true; }
WEAK void SDLCALL SDL_DestroyAudioStream(SDL_AudioStream *stream) { (void)stream; }

/* SDL3 gamepad / joystick */
WEAK void SDLCALL SDL_UpdateGamepads(void) {}
WEAK SDL_JoystickID * SDLCALL SDL_GetGamepads(int *count) {
    if (count) *count = 0;
    return NULL;
}
WEAK SDL_Gamepad * SDLCALL SDL_OpenGamepad(SDL_JoystickID instance_id) { (void)instance_id; return NULL; }
WEAK void SDLCALL SDL_CloseGamepad(SDL_Gamepad *gamepad) { (void)gamepad; }
WEAK bool SDLCALL SDL_GamepadConnected(SDL_Gamepad *gamepad) { (void)gamepad; return false; }
WEAK SDL_JoystickID SDLCALL SDL_GetGamepadID(SDL_Gamepad *gamepad) { (void)gamepad; return 0; }
WEAK const char * SDLCALL SDL_GetGamepadName(SDL_Gamepad *gamepad) { (void)gamepad; return NULL; }
WEAK const char * SDLCALL SDL_GetGamepadNameForID(SDL_JoystickID instance_id) { (void)instance_id; return NULL; }
WEAK const char * SDLCALL SDL_GetGamepadPath(SDL_Gamepad *gamepad) { (void)gamepad; return NULL; }
WEAK SDL_GamepadType SDLCALL SDL_GetGamepadType(SDL_Gamepad *gamepad) {
    (void)gamepad;
    return SDL_GAMEPAD_TYPE_UNKNOWN;
}
WEAK SDL_GamepadType SDLCALL SDL_GetGamepadTypeForID(SDL_JoystickID instance_id) {
    (void)instance_id;
    return SDL_GAMEPAD_TYPE_UNKNOWN;
}
WEAK Uint16 SDLCALL SDL_GetGamepadVendor(SDL_Gamepad *gamepad) { (void)gamepad; return 0; }
WEAK Uint16 SDLCALL SDL_GetGamepadProduct(SDL_Gamepad *gamepad) { (void)gamepad; return 0; }
WEAK const char * SDLCALL SDL_GetGamepadSerial(SDL_Gamepad *gamepad) { (void)gamepad; return NULL; }
WEAK SDL_GUID SDLCALL SDL_GetGamepadGUIDForID(SDL_JoystickID instance_id) {
    (void)instance_id;
    SDL_GUID g;
    memset(&g, 0, sizeof(g));
    return g;
}
WEAK SDL_PropertiesID SDLCALL SDL_GetGamepadProperties(SDL_Gamepad *gamepad) { (void)gamepad; return 0; }
WEAK SDL_Joystick * SDLCALL SDL_GetGamepadJoystick(SDL_Gamepad *gamepad) { (void)gamepad; return NULL; }
WEAK bool SDLCALL SDL_GetGamepadButton(SDL_Gamepad *gamepad, SDL_GamepadButton button) {
    (void)gamepad; (void)button;
    return false;
}
WEAK Sint16 SDLCALL SDL_GetGamepadAxis(SDL_Gamepad *gamepad, SDL_GamepadAxis axis) {
    (void)gamepad; (void)axis;
    return 0;
}
WEAK SDL_GamepadButtonLabel SDLCALL SDL_GetGamepadButtonLabel(SDL_Gamepad *gamepad, SDL_GamepadButton button) {
    (void)gamepad; (void)button;
    return SDL_GAMEPAD_BUTTON_LABEL_UNKNOWN;
}
WEAK bool SDLCALL SDL_GamepadHasSensor(SDL_Gamepad *gamepad, SDL_SensorType type) {
    (void)gamepad; (void)type;
    return false;
}
WEAK bool SDLCALL SDL_SetGamepadSensorEnabled(SDL_Gamepad *gamepad, SDL_SensorType type, bool enabled) {
    (void)gamepad; (void)type; (void)enabled;
    return false;
}
WEAK float SDLCALL SDL_GetGamepadSensorDataRate(SDL_Gamepad *gamepad, SDL_SensorType type) {
    (void)gamepad; (void)type;
    return 0.0f;
}
WEAK bool SDLCALL SDL_GetGamepadSensorData(SDL_Gamepad *gamepad, SDL_SensorType type, float *data, int num_values) {
    (void)gamepad; (void)type;
    if (data && num_values > 0) memset(data, 0, (size_t)num_values * sizeof(float));
    return false;
}
WEAK bool SDLCALL SDL_RumbleGamepad(
    SDL_Gamepad *gamepad,
    Uint16 low_frequency_rumble,
    Uint16 high_frequency_rumble,
    Uint32 duration_ms
) {
    (void)gamepad; (void)low_frequency_rumble; (void)high_frequency_rumble; (void)duration_ms;
    return false;
}
WEAK bool SDLCALL SDL_RumbleGamepadTriggers(
    SDL_Gamepad *gamepad,
    Uint16 left_rumble,
    Uint16 right_rumble,
    Uint32 duration_ms
) {
    (void)gamepad; (void)left_rumble; (void)right_rumble; (void)duration_ms;
    return false;
}
WEAK bool SDLCALL SDL_SendGamepadEffect(SDL_Gamepad *gamepad, const void *data, int size) {
    (void)gamepad; (void)data; (void)size;
    return false;
}

WEAK SDL_JoystickID SDLCALL SDL_AttachVirtualJoystick(const SDL_VirtualJoystickDesc *desc) { (void)desc; return 0; }
WEAK bool SDLCALL SDL_DetachVirtualJoystick(SDL_JoystickID instance_id) { (void)instance_id; return false; }
WEAK bool SDLCALL SDL_IsJoystickVirtual(SDL_JoystickID instance_id) { (void)instance_id; return false; }
WEAK SDL_Joystick * SDLCALL SDL_OpenJoystick(SDL_JoystickID instance_id) { (void)instance_id; return NULL; }
WEAK void SDLCALL SDL_CloseJoystick(SDL_Joystick *joystick) { (void)joystick; }
WEAK bool SDLCALL SDL_SetJoystickVirtualAxis(SDL_Joystick *joystick, int axis, Sint16 value) {
    (void)joystick; (void)axis; (void)value;
    return false;
}
WEAK bool SDLCALL SDL_SetJoystickVirtualButton(SDL_Joystick *joystick, int button, bool down) {
    (void)joystick; (void)button; (void)down;
    return false;
}
WEAK bool SDLCALL SDL_SendJoystickVirtualSensorData(
    SDL_Joystick *joystick,
    SDL_SensorType type,
    Uint64 sensor_timestamp,
    const float *data,
    int num_values
) {
    (void)joystick; (void)type; (void)sensor_timestamp; (void)data; (void)num_values;
    return false;
}
WEAK const char * SDLCALL SDL_GetJoystickPath(SDL_Joystick *joystick) { (void)joystick; return NULL; }
WEAK SDL_PropertiesID SDLCALL SDL_GetJoystickProperties(SDL_Joystick *joystick) { (void)joystick; return 0; }
WEAK bool SDLCALL SDL_RumbleJoystick(
    SDL_Joystick *joystick,
    Uint16 low_frequency_rumble,
    Uint16 high_frequency_rumble,
    Uint32 duration_ms
) {
    (void)joystick; (void)low_frequency_rumble; (void)high_frequency_rumble; (void)duration_ms;
    return false;
}
WEAK bool SDLCALL SDL_RumbleJoystickTriggers(
    SDL_Joystick *joystick,
    Uint16 left_rumble,
    Uint16 right_rumble,
    Uint32 duration_ms
) {
    (void)joystick; (void)left_rumble; (void)right_rumble; (void)duration_ms;
    return false;
}
WEAK bool SDLCALL SDL_SendJoystickEffect(SDL_Joystick *joystick, const void *data, int size) {
    (void)joystick; (void)data; (void)size;
    return false;
}

/* SDL3 events, version, clipboard */
WEAK void SDLCALL SDL_SetEventEnabled(Uint32 type, bool enabled) { (void)type; (void)enabled; }
WEAK Uint32 SDLCALL SDL_RegisterEvents(int numevents) { (void)numevents; return 0; }
WEAK bool SDLCALL SDL_PushEvent(SDL_Event *event) { (void)event; return false; }
WEAK bool SDLCALL SDL_WaitEventTimeout(SDL_Event *event, Sint32 timeoutMS) {
    (void)event; (void)timeoutMS;
    return false;
}
WEAK void SDLCALL SDL_PumpEvents(void) {}
WEAK int SDLCALL SDL_GetVersion(void) { return SDL_VERSION; }
WEAK bool SDLCALL SDL_SetClipboardText(const char *text) { (void)text; return false; }
WEAK char * SDLCALL SDL_GetClipboardText(void) { return NULL; }
WEAK bool SDLCALL SDL_HasClipboardText(void) { return false; }

/* ---- libvpx Phase 1 headless stubs ---- */
WEAK vpx_codec_iface_t *vpx_codec_vp9_dx(void) { return NULL; }
WEAK vpx_codec_err_t vpx_codec_dec_init(
    vpx_codec_ctx_t *ctx,
    vpx_codec_iface_t *iface,
    const vpx_codec_dec_cfg_t *cfg,
    long flags
) {
    (void)iface; (void)cfg; (void)flags;
    if (ctx) memset(ctx, 0, sizeof(*ctx));
    return VPX_CODEC_UNSUP_FEATURE;
}
WEAK vpx_codec_err_t vpx_codec_control(vpx_codec_ctx_t *ctx, int ctrl_id, ...) {
    (void)ctx; (void)ctrl_id;
    return VPX_CODEC_UNSUP_FEATURE;
}
WEAK vpx_codec_err_t vpx_codec_decode(
    vpx_codec_ctx_t *ctx,
    const uint8_t *data,
    unsigned int data_sz,
    void *user_priv,
    long deadline
) {
    (void)ctx; (void)data; (void)data_sz; (void)user_priv; (void)deadline;
    return VPX_CODEC_UNSUP_FEATURE;
}
WEAK vpx_image_t *vpx_codec_get_frame(vpx_codec_ctx_t *ctx, vpx_codec_iter_t *iter) {
    (void)ctx; (void)iter;
    return NULL;
}
WEAK vpx_codec_err_t vpx_codec_destroy(vpx_codec_ctx_t *ctx) {
    (void)ctx;
    return VPX_CODEC_OK;
}
WEAK const char *vpx_codec_error_detail(const vpx_codec_ctx_t *ctx) {
    (void)ctx;
    return "VP9 stubbed in PS5 Phase 1 headless runtime";
}
WEAK const char *vpx_codec_err_to_string(vpx_codec_err_t err) {
    (void)err;
    return "VPX_CODEC_UNSUP_FEATURE";
}
WEAK const char *vpx_codec_version_str(void) {
    return "ps5-headless-stub";
}
#else /* defined(DKB_PS5_VULKAN) */
/* ---- NVIDIA DLSS Frame Generation (vk_dlssg.cpp is Windows/D3D12-only; excluded on PS5) ---- */
WEAK void vk_dlssg_device_exts(const VkExtensionProperties *ext, uint32_t n_have, const char **names, uint32_t *n,
                               uint32_t cap) {
    (void)ext; (void)n_have; (void)names; (void)n; (void)cap;
}
WEAK void vk_dlssg_device(VkPhysicalDevice phys, VkDevice device, uint32_t family, const uint8_t luid[8], int luid_valid,
                          int interop) {
    (void)phys; (void)device; (void)family; (void)luid; (void)luid_valid; (void)interop;
}
WEAK int vk_dlssg_wanted(void) { return 0; }
WEAK int vk_dlssg_record(VkCommandBuffer cb, const VkDlssgSet *set) {
    (void)cb; (void)set;
    return 0;
}
WEAK VkResult vk_dlssg_submit(VkQueue queue, const VkSubmitInfo2 *si, VkFence fence, int *made) {
    if (made) *made = 0;
    return vkQueueSubmit2(queue, 1, si, fence);
}
WEAK void vk_dlssg_release(void) {}

/* ---- Intel XeSS (vk_xess.c is Windows/DLL-only; excluded on PS5) ---- */
WEAK int vk_xess_wanted(void) { return 0; }
WEAK void vk_xess_tick(void) {}
WEAK int vk_xess_record(VkCommandBuffer cb, uint64_t fence, const void *in, const void *out) {
    (void)cb; (void)fence; (void)in; (void)out;
    return 0;
}
WEAK void vk_xess_release(void) {}

/* ---- AMD FSR 4 ML Frame Gen (vk_fsr4fi.c requires RDNA 4 FP8 cooperative matrix; excluded on PS5) ---- */
WEAK int vk_fsr4fi_wants_cooperative_matrix(void) { return 0; }
WEAK int vk_fsr4fi_wanted(void) { return 0; }
WEAK int vk_fsr4fi_generate(VkCommandBuffer cb, const void *in, VkFormat picture_format,
                            VkImage color_image, VkImageView color_view, int *parts) {
    (void)cb; (void)in; (void)picture_format; (void)color_image; (void)color_view;
    if (parts) *parts = 0;
    return 0;
}
WEAK int vk_fsr4fi_parts_left(void) { return 0; }
WEAK void vk_fsr4fi_restart(void) {}
WEAK void vk_fsr4fi_part(VkCommandBuffer cb, int part) {
    (void)cb; (void)part;
}
WEAK void vk_fsr4fi_release(void) {}
#endif /* !defined(DKB_PS5_VULKAN) */
