# dkb-ps5-recomp — v0.2.1 PS5 audio & DualSense hardening tests.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
CLANG = SDK_DIR / "tools" / "bin" / "clang"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME_DIR = (
    _VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")
) / "runtime"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"


def _host_cc() -> str:
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if cc is None:
        pytest.skip("No host C compiler available")
    return cc


def test_audio_error_pacing_and_pthread_create_cleanup_on_host(tmp_path: Path) -> None:
    cc = _host_cc()
    harness = tmp_path / "test_audio_hardening.c"
    harness.write_text(
        r"""
#define _POSIX_C_SOURCE 200809L
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int g_fail_pthread_create = 0;
static int test_pthread_create(
    pthread_t *thread,
    const pthread_attr_t *attr,
    void *(*start_routine)(void *),
    void *arg
) {
    if (g_fail_pthread_create) {
        return 11; /* EAGAIN */
    }
    return pthread_create(thread, attr, start_routine, arg);
}
#define pthread_create test_pthread_create

#include "dkb_audio_ps5.c"
#undef pthread_create

static int32_t g_open_handle = 42;
static int g_close_calls = 0;
static int32_t g_last_closed_handle = -1;
static _Atomic int g_output_rc = 0;
static _Atomic int g_output_calls = 0;
static _Atomic int g_usleep_5333_calls = 0;
static int g_log_calls = 0;

int32_t sceAudioOutInit(void) { return 0; }
int32_t sceAudioOutOpen(
    int32_t user_id,
    int32_t type,
    int32_t index,
    uint32_t len,
    uint32_t freq,
    uint32_t param
) {
    (void)user_id; (void)type; (void)index; (void)len; (void)freq; (void)param;
    return g_open_handle;
}
int32_t sceAudioOutOutput(int32_t handle, const void *ptr) {
    (void)handle; (void)ptr;
    atomic_fetch_add(&g_output_calls, 1);
    return atomic_load(&g_output_rc);
}
int32_t sceAudioOutClose(int32_t handle) {
    g_close_calls++;
    g_last_closed_handle = handle;
    return 0;
}
int32_t sceKernelUsleep(uint32_t microseconds) {
    if (microseconds == 5333u) {
        atomic_fetch_add(&g_usleep_5333_calls, 1);
    }
    struct timespec req = { 0, 100000L }; /* 0.1 ms on host so tests run fast */
    nanosleep(&req, NULL);
    return 0;
}
void rt_log(const char *fmt, ...) {
    (void)fmt;
    g_log_calls++;
}

static void spin_sleep_ms(long ms) {
    struct timespec req = { 0, ms * 1000000L };
    nanosleep(&req, NULL);
}

int main(void) {
    /* 1. pthread_create failure must close sce_handle and return NULL so retry can reopen. */
    g_fail_pthread_create = 1;
    g_open_handle = 42;
    g_close_calls = 0;
    g_last_closed_handle = -1;
    DkbAudioOutStream *failed = dkb_audio_open(2, 48000, NULL, NULL, NULL);
    if (failed != NULL) {
        fprintf(stderr, "expected NULL when pthread_create fails\n");
        return 1;
    }
    if (g_close_calls != 1 || g_last_closed_handle != 42) {
        fprintf(stderr, "expected sceAudioOutClose(42), got calls=%d handle=%d\n",
                g_close_calls, g_last_closed_handle);
        return 2;
    }

    /* 2. Retry open after pthread_create recovers must succeed and pace errors via sceKernelUsleep(5333u). */
    g_fail_pthread_create = 0;
    g_open_handle = 43;
    atomic_store(&g_output_rc, -1);
    atomic_store(&g_output_calls, 0);
    atomic_store(&g_usleep_5333_calls, 0);

    DkbAudioOutStream *s = dkb_audio_open(2, 48000, NULL, NULL, NULL);
    if (s == NULL) {
        fprintf(stderr, "expected retry dkb_audio_open to succeed\n");
        return 3;
    }
    dkb_audio_set_running(s, 1);
    for (int i = 0; i < 200 && atomic_load(&g_usleep_5333_calls) < 3; ++i) {
        spin_sleep_ms(1);
    }
    const int err_sleeps = atomic_load(&g_usleep_5333_calls);
    if (err_sleeps < 3) {
        fprintf(stderr, "expected sceKernelUsleep(5333u) on sceAudioOutOutput < 0, got %d\n", err_sleeps);
        dkb_audio_close(s);
        return 4;
    }

    /* 3. Once sceAudioOutOutput succeeds (>= 0), 5333 us error sleep must NOT be invoked. */
    atomic_store(&g_output_rc, 0);
    const int base_outputs = atomic_load(&g_output_calls);
    const int base_sleeps = atomic_load(&g_usleep_5333_calls);
    for (int i = 0; i < 200 && atomic_load(&g_output_calls) < base_outputs + 5; ++i) {
        spin_sleep_ms(1);
    }
    const int post_sleeps = atomic_load(&g_usleep_5333_calls);
    if (atomic_load(&g_output_calls) < base_outputs + 5) {
        fprintf(stderr, "audio drain thread stopped outputting after recovery\n");
        dkb_audio_close(s);
        return 5;
    }
    if (post_sleeps > base_sleeps + 1) {
        fprintf(stderr, "unexpected 5333 us sleeps after recovery: before=%d after=%d\n",
                base_sleeps, post_sleeps);
        dkb_audio_close(s);
        return 6;
    }

    dkb_audio_close(s);
    if (g_close_calls != 2 || g_last_closed_handle != 43) {
        fprintf(stderr, "expected close(43) on dkb_audio_close, got calls=%d handle=%d\n",
                g_close_calls, g_last_closed_handle);
        return 7;
    }
    printf("PASS audio_hardening err_sleeps=%d\n", err_sleeps);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_audio_hardening"
    comp = subprocess.run(
        [
            cc,
            "-std=gnu11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fshort-wchar",
            f"-I{PS5_DIR}",
            str(harness),
            "-pthread",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert comp.returncode == 0, f"Compile failed:\n{comp.stdout}\n{comp.stderr}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"Run failed (rc={run.returncode}):\n{run.stdout}\n{run.stderr}"
    assert "PASS audio_hardening" in run.stdout


def test_dualsense_connected_count_reset_and_motion_retry_on_host(tmp_path: Path) -> None:
    cc = _host_cc()
    harness = tmp_path / "test_motion_hardening.c"
    harness.write_text(
        r"""
#define _POSIX_C_SOURCE 200809L
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static uint64_t g_now_ns = 1000000000ULL;
static int test_clock_gettime(clockid_t id, struct timespec *ts) {
    (void)id;
    ts->tv_sec = (time_t)(g_now_ns / 1000000000ULL);
    ts->tv_nsec = (long)(g_now_ns % 1000000000ULL);
    return 0;
}
#define clock_gettime test_clock_gettime
#include "dkb_input_ps5.c"
#undef clock_gettime

_Static_assert(offsetof(DkbPs5PadData, connected_count) == 0x68, "connected_count offset 0x68");

static int32_t g_active_user = 1001;
static int g_pad_connected = 1;
static uint8_t g_pad_conn_count = 1u;
static int g_read_rc = 0;
static int g_motion_calls = 0;
static int g_motion_rc = -1;
static float g_gyro_x = 1.25f;

int32_t sceUserServiceInitialize(const void *params) { (void)params; return 0; }
int32_t sceUserServiceGetInitialUser(int32_t *user_id) {
    if (user_id) *user_id = g_active_user;
    return 0;
}
int32_t sceUserServiceGetLoginUserIdList(DkbPs5UserIdList *list) {
    list->user_id[0] = g_active_user;
    list->user_id[1] = -1;
    list->user_id[2] = -1;
    list->user_id[3] = -1;
    return 0;
}
int32_t scePadInit(void) { return 0; }
int32_t scePadOpen(int32_t user_id, int32_t type, int32_t index, const void *param) {
    (void)type; (void)index; (void)param;
    return (user_id >= 0) ? 7 : -1;
}
int32_t scePadGetHandle(int32_t user_id, int32_t type, int32_t index) {
    (void)user_id; (void)type; (void)index;
    return -1;
}
int32_t scePadClose(int32_t handle) { (void)handle; return 0; }
int32_t scePadSetVibration(int32_t handle, const void *param) { (void)handle; (void)param; return 0; }
int32_t scePadSetVibrationMode(int32_t handle, int32_t mode) { (void)handle; (void)mode; return 0; }
int32_t scePadSetMotionSensorState(int32_t handle, bool enable) {
    (void)handle;
    if (enable) {
        g_motion_calls++;
    }
    return g_motion_rc;
}
int32_t scePadReadState(int32_t handle, void *data) {
    (void)handle;
    if (g_read_rc != 0) {
        return g_read_rc;
    }
    DkbPs5PadData *d = (DkbPs5PadData *)data;
    memset(d, 0, sizeof(*d));
    d->lx = 128u; d->ly = 128u; d->rx = 128u; d->ry = 128u;
    d->connected = g_pad_connected;
    d->connected_count = g_pad_conn_count;
    if (g_pad_connected) {
        d->angular_velocity.x = g_gyro_x;
        d->acceleration.y = -1.0f;
    }
    return 0;
}

static void advance_ms(uint64_t ms) {
    g_now_ns += ms * 1000000ULL;
}

int main(void) {
    float vec[3] = {0.0f, 0.0f, 0.0f};

    /* 1. Initial scePadSetMotionSensorState fails at open -> motion_enabled == 0. */
    g_motion_rc = -1;
    if (!dkb_pad_init()) return 1;
    if (g_motion_calls != 1) {
        fprintf(stderr, "expected 1 motion call at init, got %d\n", g_motion_calls);
        return 2;
    }
    if (dkb_pad_get_sensor(0, 1, vec) != 0) {
        fprintf(stderr, "expected get_sensor to return 0 before motion enabled\n");
        return 3;
    }

    /* 2. Before 500 ms elapses, poll must NOT retry motion activation. */
    advance_ms(499u);
    (void)dkb_pad_poll();
    if (g_motion_calls != 1) {
        fprintf(stderr, "motion retried before 500 ms: calls=%d\n", g_motion_calls);
        return 4;
    }

    /* 3. At +500 ms while disconnected, poll must NOT retry motion activation. */
    advance_ms(1u);
    g_pad_connected = 0;
    (void)dkb_pad_poll();
    if (g_motion_calls != 1) {
        fprintf(stderr, "motion retried while disconnected: calls=%d\n", g_motion_calls);
        return 5;
    }

    /* 4. Reconnect at +501 ms triggers immediate retry (which still fails). */
    advance_ms(1u);
    g_pad_connected = 1;
    (void)dkb_pad_poll();
    if (g_motion_calls != 2) {
        fprintf(stderr, "expected motion retry on reconnect, got calls=%d\n", g_motion_calls);
        return 6;
    }

    /* 5. Rate-limited for another 500 ms, then succeeds at +500 ms. */
    advance_ms(499u);
    (void)dkb_pad_poll();
    if (g_motion_calls != 2) {
        fprintf(stderr, "second retry fired early: calls=%d\n", g_motion_calls);
        return 7;
    }
    advance_ms(1u);
    g_motion_rc = 0;
    (void)dkb_pad_poll();
    if (g_motion_calls != 3) {
        fprintf(stderr, "expected retry at 500 ms boundary, got calls=%d\n", g_motion_calls);
        return 8;
    }
    if (dkb_pad_get_sensor(0, 1, vec) != 1 || vec[0] != 1.25f) {
        fprintf(stderr, "expected active gyro after enable, got rc/x=%f\n", vec[0]);
        return 9;
    }

    /* 6. Once enabled, further polls do not re-call scePadSetMotionSensorState. */
    advance_ms(1000u);
    (void)dkb_pad_poll();
    if (g_motion_calls != 3) {
        fprintf(stderr, "unexpected motion call after already enabled: %d\n", g_motion_calls);
        return 10;
    }

    /* 7. Controller replacement (connected_count changes while connected) resets motion & re-arms. */
    g_pad_conn_count = 2u;
    g_motion_rc = -1;
    advance_ms(10u);
    (void)dkb_pad_poll();
    if (g_motion_calls != 4) {
        fprintf(stderr, "expected motion re-arm on connected_count change, got calls=%d\n", g_motion_calls);
        return 11;
    }
    if (dkb_pad_get_sensor(0, 1, vec) != 0 || vec[0] != 0.0f) {
        fprintf(stderr, "expected gyro reset to 0 on replacement\n");
        return 12;
    }

    /* 8. After 500 ms on replacement controller, retry succeeds and motion resumes. */
    advance_ms(500u);
    g_motion_rc = 0;
    g_gyro_x = -2.5f;
    (void)dkb_pad_poll();
    if (g_motion_calls != 5 || dkb_pad_get_sensor(0, 1, vec) != 1 || vec[0] != -2.5f) {
        fprintf(stderr, "expected replacement gyro recovery, calls=%d vec0=%f\n", g_motion_calls, vec[0]);
        return 13;
    }

    /* 9. Disconnect resets motion state and re-arms immediate activation on reconnect. */
    g_pad_connected = 0;
    advance_ms(10u);
    (void)dkb_pad_poll();
    if (dkb_pad_get_sensor(0, 1, vec) != 0 || vec[0] != 0.0f) {
        fprintf(stderr, "expected gyro cleared on disconnect\n");
        return 14;
    }
    g_pad_connected = 1;
    g_gyro_x = 0.75f;
    advance_ms(10u);
    (void)dkb_pad_poll();
    if (g_motion_calls != 6 || dkb_pad_get_sensor(0, 1, vec) != 1 || vec[0] != 0.75f) {
        fprintf(stderr, "expected immediate re-enable on reconnect, calls=%d vec0=%f\n",
                g_motion_calls, vec[0]);
        return 15;
    }

    dkb_pad_shutdown();
    printf("PASS motion_hardening calls=%d\n", g_motion_calls);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_motion_hardening"
    comp = subprocess.run(
        [
            cc,
            "-std=gnu11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fshort-wchar",
            f"-I{PS5_DIR}",
            str(harness),
            "-pthread",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert comp.returncode == 0, f"Compile failed:\n{comp.stdout}\n{comp.stderr}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"Run failed (rc={run.returncode}):\n{run.stdout}\n{run.stderr}"
    assert "PASS motion_hardening" in run.stdout


def test_dualsense_rumble_error_propagation_and_stop_retry_on_host(tmp_path: Path) -> None:
    cc = _host_cc()
    harness = tmp_path / "test_rumble_hardening.c"
    harness.write_text(
        r"""
#define _POSIX_C_SOURCE 200809L
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static uint64_t g_now_ns = 5000000000ULL;
static int test_clock_gettime(clockid_t id, struct timespec *ts) {
    (void)id;
    ts->tv_sec = (time_t)(g_now_ns / 1000000000ULL);
    ts->tv_nsec = (long)(g_now_ns % 1000000000ULL);
    return 0;
}
#define clock_gettime test_clock_gettime
#include "dkb_input_ps5.c"
#undef clock_gettime

static int g_vib_rc = 0;
static int g_vib_calls = 0;
static DkbPs5PadVibration g_last_vib = { 0u, 0u };
static int g_log_count = 0;

int32_t sceUserServiceInitialize(const void *params) { (void)params; return 0; }
int32_t sceUserServiceGetInitialUser(int32_t *user_id) {
    if (user_id) *user_id = 1001;
    return 0;
}
int32_t sceUserServiceGetLoginUserIdList(DkbPs5UserIdList *list) {
    list->user_id[0] = 1001;
    list->user_id[1] = -1;
    list->user_id[2] = -1;
    list->user_id[3] = -1;
    return 0;
}
int32_t scePadInit(void) { return 0; }
int32_t scePadOpen(int32_t user_id, int32_t type, int32_t index, const void *param) {
    (void)type; (void)index; (void)param;
    return (user_id == 1001) ? 7 : -1;
}
int32_t scePadGetHandle(int32_t user_id, int32_t type, int32_t index) {
    (void)user_id; (void)type; (void)index;
    return -1;
}
int32_t scePadClose(int32_t handle) { (void)handle; return 0; }
int32_t scePadSetVibrationMode(int32_t handle, int32_t mode) { (void)handle; (void)mode; return 0; }
int32_t scePadSetMotionSensorState(int32_t handle, bool enable) { (void)handle; (void)enable; return 0; }
int32_t scePadReadState(int32_t handle, void *data) {
    (void)handle;
    DkbPs5PadData *d = (DkbPs5PadData *)data;
    memset(d, 0, sizeof(*d));
    d->lx = 128u; d->ly = 128u; d->rx = 128u; d->ry = 128u;
    d->connected = 1;
    d->connected_count = 1u;
    return 0;
}
int32_t scePadSetVibration(int32_t handle, const void *param) {
    (void)handle;
    g_vib_calls++;
    g_last_vib = *(const DkbPs5PadVibration *)param;
    return g_vib_rc;
}
void rt_log(const char *fmt, ...) {
    (void)fmt;
    g_log_count++;
}

static void advance_ms(uint64_t ms) {
    g_now_ns += ms * 1000000ULL;
}

int main(void) {
    if (!dkb_pad_init()) return 1;

    /* 1. Start rumble successfully. */
    g_vib_rc = 0;
    if (dkb_pad_set_rumble_timed(0, 0xAAu, 0x55u, 500u) != 1) return 2;

    /* 2. Failed non-zero rumble propagates error (returns 0) and logs. */
    const int logs_before = g_log_count;
    g_vib_rc = -1;
    if (dkb_pad_set_rumble_timed(0, 0x20u, 0x10u, 50u) != 0) {
        fprintf(stderr, "expected failed rumble to return 0\n");
        return 3;
    }
    if (g_log_count <= logs_before) {
        fprintf(stderr, "expected scePadSetVibration failure to log\n");
        return 4;
    }

    /* 3. Failed stop (zero) command returns 0 and schedules 100 ms stop retries. */
    if (dkb_pad_set_rumble_timed(0, 0u, 0u, 0u) != 0) {
        fprintf(stderr, "expected failed stop to return 0\n");
        return 5;
    }
    const int calls_after_failed_stop = g_vib_calls;

    advance_ms(99u);
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_after_failed_stop) {
        fprintf(stderr, "stop retried before 100 ms: calls=%d\n", g_vib_calls);
        return 6;
    }

    advance_ms(1u);
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_after_failed_stop + 1 ||
        g_last_vib.large_motor != 0u || g_last_vib.small_motor != 0u) {
        fprintf(stderr, "expected zero stop retry at 100 ms\n");
        return 7;
    }

    advance_ms(99u);
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_after_failed_stop + 1) {
        fprintf(stderr, "second stop retry fired early\n");
        return 8;
    }

    /* 4. Once stop retry succeeds, no further zero retries are issued. */
    advance_ms(1u);
    g_vib_rc = 0;
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_after_failed_stop + 2) {
        fprintf(stderr, "expected second stop retry at +100 ms\n");
        return 9;
    }
    advance_ms(200u);
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_after_failed_stop + 2) {
        fprintf(stderr, "unexpected stop retry after stop succeeded\n");
        return 10;
    }

    /* 5. Timed expiry failure also arms pending_rumble_stop and recovers on retry. */
    if (dkb_pad_set_rumble_timed(0, 0x77u, 0x33u, 50u) != 1) return 11;
    advance_ms(50u);
    g_vib_rc = -1;
    (void)dkb_pad_poll();
    const int calls_on_expire_fail = g_vib_calls;
    advance_ms(100u);
    g_vib_rc = 0;
    (void)dkb_pad_poll();
    if (g_vib_calls != calls_on_expire_fail + 1 ||
        g_last_vib.large_motor != 0u || g_last_vib.small_motor != 0u) {
        fprintf(stderr, "expected timed-expiry stop retry recovery\n");
        return 12;
    }

    dkb_pad_shutdown();
    printf("PASS rumble_hardening calls=%d\n", g_vib_calls);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_rumble_hardening"
    comp = subprocess.run(
        [
            cc,
            "-std=gnu11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fshort-wchar",
            f"-I{PS5_DIR}",
            str(harness),
            "-pthread",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert comp.returncode == 0, f"Compile failed:\n{comp.stdout}\n{comp.stderr}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"Run failed (rc={run.returncode}):\n{run.stdout}\n{run.stderr}"
    assert "PASS rumble_hardening" in run.stdout


def test_v021_hardening_symbols_and_ps5_cross_compile(tmp_path: Path) -> None:
    audio_text = (PS5_DIR / "dkb_audio_ps5.c").read_text(encoding="utf-8")
    assert "sceAudioOutOutput(s->sce_handle, s->grain_s16) < 0" in audio_text
    assert "sceKernelUsleep(5333u)" in audio_text
    assert "sceAudioOutClose(s->sce_handle)" in audio_text

    input_text = (PS5_DIR / "dkb_input_ps5.c").read_text(encoding="utf-8")
    assert "_Static_assert(offsetof(DkbPs5PadData, connected_count) == 0x68" in input_text
    assert "last_connected_count" in input_text
    assert "pending_rumble_stop" in input_text

    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"
    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    target_flags = [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]

    extra_inc: list[str] = [f"-I{PS5_DIR}", f"-I{PS5_INCLUDE_DIR}"]
    if UPSTREAM_RUNTIME_DIR.is_dir():
        extra_inc.extend([f"-I{UPSTREAM_RUNTIME_DIR}", f"-I{UPSTREAM_RUNTIME_DIR / 'platform'}"])
    if STAGED_HEADERS_DIR.is_dir():
        extra_inc.extend(["-isystem", str(STAGED_HEADERS_DIR)])

    for name in ("dkb_audio_ps5.c", "dkb_input_ps5.c"):
        src = PS5_DIR / name
        obj = tmp_path / f"{src.stem}.o"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DDKB_PS5=1",
            "-DDKB_PS5_VULKAN=1",
            *extra_inc,
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"PS5 clang failed for {name} (rc={res.returncode}):\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0
