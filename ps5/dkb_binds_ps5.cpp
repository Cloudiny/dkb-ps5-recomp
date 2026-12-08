/* dkb-ps5-recomp — DualSense-only shortcuts and button remapping for PlayStation 5.
 * Replaces upstream ui/binds_page.cpp on PS5 so only native DualSense controller
 * combinations and button bindings appear in the Controls tab.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <stdio.h>
#include <string.h>

#include "imgui.h"
#include "ui/binds_page.h"
#include "ui/option_rows.h"

extern "C" {
#include "cfg.h"
#include "input.h"
#include "input_map.h"
#include "platform/platform.h"
#include "ui_text.h"
void rt_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
extern const int rt_game_version;
}

static_assert(UI_BIND_RSTICK_DOWN - UI_BIND_A == ACTION_COUNT - 1, "UI_BIND_* follow the actions");
static_assert(UI_BIND_DESC_MINUS - UI_BIND_DESC_A == B_MINUS, "UI_BIND_DESC_* follow the actions");
static_assert(UI_DKB_BIND_DOWN - UI_DKB_BIND_A == B_DOWN, "UI_DKB_BIND_* follow the actions");
static_assert(UI_PAD_TOUCHPAD - UI_PAD_SOUTH == PAD_TOUCHPAD - PAD_SOUTH && PAD_TOUCHPAD == PAD_COUNT - 1,
              "UI_PAD_* follow the pad ids");

enum { CAPTURE_SECONDS = 5 };
static const uint64_t kDoneNs = 350000000ull;

static const int kButtons[] = {
    B_A, B_B, B_X, B_Y,
    B_L, B_R, B_ZL, B_ZR,
    B_STICK_L, B_STICK_R,
    B_PLUS, B_MINUS,
    B_UP, B_DOWN, B_LEFT, B_RIGHT
};

static struct {
    int action = -1;
    bool reset = false;
    uint64_t start = 0;
    uint64_t done = 0;
} g_cap;

static char g_note[160];
static int g_note_action = -1;
static uint64_t g_note_until = 0;
static bool g_reset_asked = false;

static const char *action_label(int a) {
    return menu_text((UiTextId)(UI_BIND_A + a));
}

static UiTextId action_desc(int a) {
    if (!rt_game_version) {
        if (a <= B_DOWN) return (UiTextId)(UI_DKB_BIND_A + a);
        return a <= B_SL_DOWN ? UI_DKB_BIND_MOVE : UI_DKB_BIND_CAMERA;
    }
    if (a <= B_MINUS) return (UiTextId)(UI_BIND_DESC_A + a);
    if (a <= B_DOWN) return UI_BIND_DESC_DPAD;
    return a <= B_SL_DOWN ? UI_BIND_DESC_MOVE : UI_BIND_DESC_CAMERA;
}

static const char *ps5_pad_label(int p) {
    if (p == PAD_NONE) return "";
    switch (p) {
    case PAD_SOUTH: return menu_text(UI_PAD_CROSS);
    case PAD_EAST: return menu_text(UI_PAD_CIRCLE);
    case PAD_WEST: return menu_text(UI_PAD_SQUARE);
    case PAD_NORTH: return menu_text(UI_PAD_TRIANGLE);
    case PAD_L: return menu_text(UI_PAD_L);
    case PAD_R: return menu_text(UI_PAD_R);
    case PAD_ZL: return menu_text(UI_PAD_ZL);
    case PAD_ZR: return menu_text(UI_PAD_ZR);
    case PAD_LSTICK: return menu_text(UI_PAD_LSTICK);
    case PAD_RSTICK: return menu_text(UI_PAD_RSTICK);
    case PAD_START: return menu_text(UI_PAD_START);
    case PAD_BACK: return menu_text(UI_PAD_BACK);
    case PAD_TOUCHPAD: return menu_text(UI_PAD_TOUCHPAD);
    default:
        return menu_text((UiTextId)(UI_PAD_SOUTH + (p - PAD_SOUTH)));
    }
}

static const char *ps5_shortcut_label(int button) {
    if (button == PAD_NONE) return "-";
    return ps5_pad_label(button);
}

static void ps5_shortcut_rows(const InputMap &m, int layout) {
    opt_group(UI_MENU_SHORTCUTS);
    opt_text(UI_MENU_SHORTCUT_READONLY);

    uint8_t plus[INPUT_PAD_BINDING_MAX], minus[INPUT_PAD_BINDING_MAX];
    int p = input_map_pads_of(&m, B_PLUS, layout, plus, INPUT_PAD_BINDING_MAX);
    int b = input_map_pads_of(&m, B_MINUS, layout, minus, INPUT_PAD_BINDING_MAX);
    const char *menu_combo[] = {
        ps5_shortcut_label(p ? plus[0] : PAD_START),
        ps5_shortcut_label(b ? minus[0] : PAD_BACK),
    };
    opt_shortcut_row("##shortcut_settings_combo", UI_MENU_SHORTCUT_SETTINGS,
                     UI_MENU_SHORTCUT_SETTINGS_COMBO_DESC, "DualSense", menu_combo, 2);

    uint8_t left[INPUT_PAD_BINDING_MAX], right[INPUT_PAD_BINDING_MAX];
    int l = input_map_pads_of(&m, B_STICK_L, layout, left, INPUT_PAD_BINDING_MAX);
    int r = input_map_pads_of(&m, B_STICK_R, layout, right, INPUT_PAD_BINDING_MAX);
    const char *perf_combo[] = {
        ps5_shortcut_label(l ? left[0] : PAD_LSTICK),
        ps5_shortcut_label(r ? right[0] : PAD_RSTICK),
    };
    opt_shortcut_row("##shortcut_performance", UI_MENU_SHORTCUT_PERFORMANCE,
                     UI_MENU_SHORTCUT_PERFORMANCE_DESC, "DualSense", perf_combo, 2);
    ImGui::Dummy(ImVec2(0, 6));
}

static int shown_layout(void) {
    int l = input_pad_layout();
    return l >= 0 ? l : input_pad_layout_pick(cfg_value("DKB_PAD_LAYOUT"), 0);
}

static void write_lines(const InputMap *m) {
    for (int a = 0; a < ACTION_COUNT; a++) {
        char var[40], line[256];
        snprintf(var, sizeof var, "DKB_BIND_%s", input_action_name(a));
        input_map_line(m, a, line, sizeof line);
        const char *now = cfg_get(var);
        if (!strcmp(line, now ? now : "")) continue;
        if (line[0]) {
            cfg_set(var, line);
        } else {
            const char *k = var;
            cfg_reset(&k, 1);
        }
        rt_log("menu: bind_%s = %s", input_action_name(a), line[0] ? line : "(default)");
    }
    opt_save_soon();
}

static void set_note(int action, UiTextId fmt, const char *a, const char *b) {
    snprintf(g_note, sizeof g_note, menu_text(fmt), a, b);
    g_note_action = action;
    g_note_until = plat_now_ns() + 5000000000ull;
}

static void change_pad(int action, int id) {
    InputMap m;
    input_map_snapshot(&m, 0);
    int other = input_map_set_pad(&m, action, shown_layout(), id);
    if (other >= 0) set_note(action, UI_BINDS_SWAPPED, action_label(action), action_label(other));
    write_lines(&m);
}

static void reset_binds(void) {
    char names[ACTION_COUNT][32];
    const char *keys[ACTION_COUNT];
    for (int a = 0; a < ACTION_COUNT; a++) {
        snprintf(names[a], sizeof names[a], "BIND_%s", input_action_name(a));
        keys[a] = names[a];
    }
    int n = cfg_reset(keys, ACTION_COUNT);
    opt_save_soon();
    g_note_action = -1;
    rt_log("menu: reset %d DualSense bindings", n);
}

static void row_action(int a, const InputMap &m, int layout) {
    const char *cells[3] = {};
    uint8_t pads[INPUT_PAD_BINDING_MAX];
    if (input_map_pads_of(&m, a, layout, pads, INPUT_PAD_BINDING_MAX) > 0) {
        cells[2] = ps5_pad_label(pads[0]);
    }
    char key[32];
    snprintf(key, sizeof key, "BIND_%s", input_action_name(a));
    const char *note = (g_note_action == a && plat_now_ns() < g_note_until) ? g_note : nullptr;
    const bool enabled[3] = {false, false, a < B_SL_LEFT};
    int r = opt_bind_row(key, action_label(a), action_desc(a), cells, enabled, true, note);
    if (g_cap.action >= 0 || r < 0) return;
    if (r == 2) {
        g_cap.action = a;
        g_cap.reset = true;
        g_cap.start = plat_now_ns();
        g_cap.done = 0;
    } else if (r >= 10) {
        change_pad(a, PAD_NONE);
    }
}

static void capture_window(void) {
    if (g_cap.action < 0) return;
    if (!ImGui::IsPopupOpen("##bind_capture")) ImGui::OpenPopup("##bind_capture");
    uint64_t now = plat_now_ns();
    if (!g_cap.done) {
        int id = 0;
        int got = input_capture(g_cap.reset, &id);
        g_cap.reset = false;
        if (got == INPUT_CAPTURE_PAD) {
            change_pad(g_cap.action, id);
            g_cap.done = now;
        } else if (got == INPUT_CAPTURE_CANCEL) {
            g_cap.done = now;
        }
        if (now - g_cap.start > CAPTURE_SECONDS * 1000000000ull) g_cap.done = now;
    }
    ImGui::SetNextWindowPos(ImGui::GetMainViewport()->GetCenter(), ImGuiCond_Always, ImVec2(0.5f, 0.5f));
    if (ImGui::BeginPopupModal("##bind_capture", nullptr,
                               ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_AlwaysAutoResize)) {
        char t[256];
        snprintf(t, sizeof t, menu_text(UI_BINDS_PRESS_PAD), action_label(g_cap.action));
        ImGui::TextUnformatted(t);
        int left = CAPTURE_SECONDS - (int)((now - g_cap.start) / 1000000000ull);
        snprintf(t, sizeof t, menu_text(UI_BINDS_CANCEL_HINT), left < 1 ? 1 : left);
        ImGui::TextDisabled("%s", t);
        if (g_cap.done && now - g_cap.done > kDoneNs) {
            ImGui::CloseCurrentPopup();
            char id[48];
            snprintf(id, sizeof id, "BIND_%s#2", input_action_name(g_cap.action));
            opt_focus_key(id);
            g_cap.action = -1;
        }
        ImGui::EndPopup();
    }
}

bool binds_modal(void) {
    return g_cap.action >= 0;
}

void binds_rows(float scale, bool controller) {
    (void)controller;
    InputMap m;
    input_map_snapshot(&m, 0);
    int layout = shown_layout();
    ps5_shortcut_rows(m, layout);
    opt_group(UI_BINDS_GROUP_BUTTONS);
    opt_text(UI_BINDS_HELP_PAD);
    for (int a : kButtons) row_action(a, m, layout);
    ImGui::Dummy(ImVec2(0, 6 * scale));
    g_reset_asked = opt_button("##binds_reset", UI_BINDS_RESET, UI_BINDS_RESET_DESC);
}

void binds_after_page(void) {
    if (g_reset_asked && g_cap.action < 0) reset_binds();
    g_reset_asked = false;
    capture_window();
}
