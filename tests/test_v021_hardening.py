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


def test_ftp_always_upload_names_and_atomic_part_upload_and_failure_cleanup(tmp_path: Path) -> None:
    import ftplib
    import sys

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    if str(PROJECT_ROOT / "tests") not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT / "tests"))

    from builder import ftp_deploy
    from test_builder_and_phase3 import _FakePhase3FTP

    for name in ("eboot.bin", "pic0.dds", "pic1.dds", "icon0.png", "shader-cache.pack"):
        assert name in ftp_deploy.ALWAYS_UPLOAD_NAMES
        remote = (
            f"/data/dkb-ps5/shader-cache/{name}"
            if name == "shader-cache.pack"
            else f"/data/homebrew/PPSA99200/{name}"
        )
        assert ftp_deploy.should_skip_by_size(remote, 128 * 1024, 128 * 1024) is False

    # Atomic .part upload in deploy_ffpkg and deploy_full_title (romfs.bin + shader-cache.pack)
    ffpkg_file = tmp_path / "PPSA99200.ffpkg"
    ffpkg_file.write_bytes(b"FFPKG_ATOMIC_V021" * 5000)

    fake = _FakePhase3FTP(tolerate_226_delete=True)
    res_ffpkg = ftp_deploy.deploy_ffpkg(
        host="10.0.0.10",
        ffpkg_path=ffpkg_file,
        storage_root="/mnt/ext1",
        ftp_factory=lambda: fake,
    )
    assert res_ffpkg.uploaded == ["/mnt/ext1/homebrew/PPSA99200.ffpkg"]
    assert fake.files["/mnt/ext1/homebrew/PPSA99200.ffpkg"] == ffpkg_file.read_bytes()
    assert not any(p.endswith(".part") for p in fake.files)
    assert any(
        cmd[0] == "rename"
        and cmd[1].startswith("/mnt/ext1/homebrew/PPSA99200.ffpkg.")
        and cmd[1].endswith(".part")
        and cmd[2] == "/mnt/ext1/homebrew/PPSA99200.ffpkg"
        for cmd in fake.commands
    )

    # Failure during staged upload (SIZE mismatch and rename failure) preserves target and cleans .part
    class _FailingStagedFTP(_FakePhase3FTP):
        def __init__(self, mode: str) -> None:
            super().__init__(tolerate_226_delete=True)
            self.mode = mode

        def storbinary(self, cmd: str, fp, blocksize: int = 8192) -> str:
            if self.mode == "size_mismatch" and cmd.endswith(".part"):
                remote_path = cmd[5:]
                self.files[remote_path] = fp.read(4)  # truncated on server
                self.commands.append(("storbinary", cmd, blocksize))
                return "226 Transfer complete"
            return super().storbinary(cmd, fp, blocksize=blocksize)

        def rename(self, fromname: str, toname: str) -> str:
            if self.mode == "rename_error":
                self.commands.append(("rename", fromname, toname))
                raise ftplib.error_perm("550 Rename denied")
            return super().rename(fromname, toname)

    for mode in ("size_mismatch", "rename_error"):
        err_ftp = _FailingStagedFTP(mode)
        err_ftp.files["/data/homebrew/PPSA99200.ffpkg"] = b"OLD_WORKING_FFPKG"
        with pytest.raises((OSError, ftplib.error_perm)):
            ftp_deploy.deploy_ffpkg(
                host="10.0.0.10",
                ffpkg_path=ffpkg_file,
                storage_root="/data",
                ftp_factory=lambda f=err_ftp: f,
            )
        assert err_ftp.files["/data/homebrew/PPSA99200.ffpkg"] == b"OLD_WORKING_FFPKG"
        assert not any(p.endswith(".part") for p in err_ftp.files)
        assert any(cmd[0] == "delete" and str(cmd[1]).endswith(".part") for cmd in err_ftp.commands)

    # deploy_full_title uses staged .part upload for shader-cache.pack & romfs.bin and refreshes equal-size covers/eboot
    title_dir = tmp_path / "out" / "PPSA99200-vulkan"
    (title_dir / "sce_module").mkdir(parents=True)
    (title_dir / "sce_sys").mkdir(parents=True)
    (title_dir / "game" / "exefs").mkdir(parents=True)
    (title_dir / "game" / "romfs").mkdir(parents=True)
    (title_dir / "eboot.bin").write_bytes(b"EBOOT_NEW" * 10000)
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"LIBC_KEEP" * 10000)
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId":"PPSA99200"}', encoding="utf-8")
    (title_dir / "sce_sys" / "icon0.png").write_bytes(b"ICON_NEW_" * 10000)
    (title_dir / "sce_sys" / "pic0.dds").write_bytes(b"PIC0_NEW_" * 10000)
    (title_dir / "sce_sys" / "pic1.dds").write_bytes(b"PIC1_NEW_" * 10000)
    (title_dir / "game" / "exefs" / "main").write_bytes(b"MAIN" * 100)
    (title_dir / "game" / "romfs" / "romfs.bin").write_bytes(b"ROMFS_NEW" * 10000)
    shader_dir = tmp_path / "shader-cache"
    shader_dir.mkdir()
    (shader_dir / "shader-cache.pack").write_bytes(b"PACK_NEW_" * 10000)

    inc_ftp = _FakePhase3FTP(tolerate_226_delete=True)
    inc_ftp.files.update(
        {
            "/data/homebrew/PPSA99200/eboot.bin": b"EBOOT_OLD" * 10000,
            "/data/homebrew/PPSA99200/sce_module/libc.prx": b"LIBC_KEEP" * 10000,
            "/data/homebrew/PPSA99200/sce_sys/icon0.png": b"ICON_OLD_" * 10000,
            "/data/homebrew/PPSA99200/sce_sys/pic0.dds": b"PIC0_OLD_" * 10000,
            "/data/homebrew/PPSA99200/sce_sys/pic1.dds": b"PIC1_OLD_" * 10000,
            "/data/dkb-ps5/shader-cache/shader-cache.pack": b"PACK_OLD_" * 10000,
            "/data/dkb-ps5/game/romfs/romfs.bin": b"ROMFS_OLD" * 9000,
        }
    )
    res_full = ftp_deploy.deploy_full_title(
        host="10.0.0.10",
        title_dir=title_dir,
        shader_cache_dir=shader_dir,
        include_prompts=False,
        ftp_factory=lambda: inc_ftp,
    )
    for refreshed in (
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/homebrew/PPSA99200/sce_sys/icon0.png",
        "/data/homebrew/PPSA99200/sce_sys/pic0.dds",
        "/data/homebrew/PPSA99200/sce_sys/pic1.dds",
        "/data/dkb-ps5/shader-cache/shader-cache.pack",
        "/data/dkb-ps5/game/romfs/romfs.bin",
    ):
        assert refreshed in res_full.uploaded
    assert "/data/homebrew/PPSA99200/sce_module/libc.prx" in res_full.skipped
    assert inc_ftp.files["/data/homebrew/PPSA99200/sce_sys/pic0.dds"] == b"PIC0_NEW_" * 10000
    assert inc_ftp.files["/data/dkb-ps5/shader-cache/shader-cache.pack"] == b"PACK_NEW_" * 10000
    assert inc_ftp.files["/data/dkb-ps5/game/romfs/romfs.bin"] == b"ROMFS_NEW" * 10000
    assert not any(p.endswith(".part") for p in inc_ftp.files)
    rename_targets = {cmd[2] for cmd in inc_ftp.commands if cmd[0] == "rename"}
    assert "/data/dkb-ps5/shader-cache/shader-cache.pack" in rename_targets
    assert "/data/dkb-ps5/game/romfs/romfs.bin" in rename_targets


def test_ffpkg_isolated_tempdir_and_symlink_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import sys

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from builder import ffpkg

    title_dir = tmp_path / "out" / "PPSA99200-vulkan"
    (title_dir / "sce_module").mkdir(parents=True)
    (title_dir / "sce_sys").mkdir(parents=True)
    (title_dir / "eboot.bin").write_bytes(b"EBOOT")
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"LIBC")
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId":"PPSA99200"}', encoding="utf-8")

    game_dir = tmp_path / "game"
    (game_dir / "exefs").mkdir(parents=True)
    (game_dir / "romfs").mkdir(parents=True)
    real_main = tmp_path / "real_main_target"
    real_main.write_bytes(b"RESOLVED_MAIN_BYTES")
    try:
        (game_dir / "exefs" / "main").symlink_to(real_main)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")
    for name in ("sdk", "rtld", "main.npdm"):
        (game_dir / "exefs" / name).write_bytes(b"OK")
    (game_dir / "romfs" / "romfs.bin").write_bytes(b"ROMFS")

    out_ffpkg = tmp_path / "out" / "PPSA99200.ffpkg"
    # Pre-existing fixed-name folder must remain untouched because TemporaryDirectory uses a unique prefix
    legacy_fixed = out_ffpkg.parent / f".{out_ffpkg.stem}_ffpkg_stage"
    legacy_fixed.mkdir(parents=True)
    (legacy_fixed / "marker.txt").write_text("keep", encoding="utf-8")

    fake_dll = tmp_path / "UFS2Tool.dll"
    fake_dll.write_bytes(b"MZ")
    seen_stage_dirs: list[Path] = []
    staged_main_info: dict[str, object] = {}

    def _fake_run(cmd: list[str], **kwargs):
        if "newfs" in cmd:
            stage_dir = Path(cmd[cmd.index("-D") + 1])
            seen_stage_dirs.append(stage_dir)
            staged_main = stage_dir / "game" / "exefs" / "main"
            staged_main_info["is_symlink"] = staged_main.is_symlink()
            staged_main_info["bytes"] = staged_main.read_bytes()
            Path(cmd[-1]).write_bytes(b"UFS2_IMG")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "fsck_ufs" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="** clean is clean\n", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(ffpkg.shutil, "which", lambda name: "/usr/bin/dotnet" if name == "dotnet" else None)
    monkeypatch.setattr(ffpkg.subprocess, "run", _fake_run)

    res = ffpkg.build_ffpkg(title_dir, game_dir=game_dir, out_ffpkg=out_ffpkg, ufs2tool_dll=fake_dll)
    assert res == out_ffpkg
    assert len(seen_stage_dirs) == 1
    stage_dir = seen_stage_dirs[0]
    assert stage_dir != legacy_fixed
    assert stage_dir.name.startswith(f".{out_ffpkg.stem}_ffpkg_stage_")
    assert not stage_dir.exists()
    assert (legacy_fixed / "marker.txt").read_text(encoding="utf-8") == "keep"
    assert staged_main_info["is_symlink"] is False
    assert staged_main_info["bytes"] == b"RESOLVED_MAIN_BYTES"

    # Broken symlink must be rejected cleanly
    broken = tmp_path / "broken_link"
    broken.symlink_to(tmp_path / "does_not_exist")
    with pytest.raises(FileNotFoundError):
        ffpkg._link_or_copy(broken, tmp_path / "dst")


def test_game_source_extract_stamp_empty_exefs_and_external_symlink_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import zipfile

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from builder import game_source

    src = tmp_path / "src_dump"
    (src / "exefs").mkdir(parents=True)
    (src / "romfs").mkdir(parents=True)
    for name in game_source.EXEFS_REQUIRED:
        (src / "exefs" / name).write_bytes(b"BIN_" + name.encode("ascii"))
    (src / "romfs" / "data.bin").write_bytes(b"ROMFS_PAYLOAD")

    zip_path = tmp_path / "dkb.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for p in src.rglob("*"):
            if p.is_file():
                zf.write(p, arcname=str(Path("DKB") / p.relative_to(src)))

    work = tmp_path / "work"
    resolved = game_source.resolve_game_source(zip_path, work_dir=work)
    stamp_path = work / "extracted-dkb" / ".extract_stamp.json"
    assert stamp_path.is_file()
    stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    assert stamp["dump"] == "DKB"
    assert stamp["inventory"]["DKB/romfs/data.bin"] == len(b"ROMFS_PAYLOAD")

    # Intact cache reuses without re-extracting
    with monkeypatch.context() as mp:
        mp.setattr(
            game_source,
            "_safe_extract_zip",
            lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("unexpected re-extract")),
        )
        assert game_source.resolve_game_source(zip_path, work_dir=work) == resolved

    # Tampered cached file invalidates stamp and triggers repair
    (resolved / "romfs" / "data.bin").write_bytes(b"BAD")
    repaired = game_source.resolve_game_source(zip_path, work_dir=work)
    assert (repaired / "romfs" / "data.bin").read_bytes() == b"ROMFS_PAYLOAD"

    # Empty exefs/main rejected in locate_extracted_dump and resolve_game_source
    empty_dump = tmp_path / "empty_main_dump"
    (empty_dump / "exefs").mkdir(parents=True)
    (empty_dump / "romfs").mkdir(parents=True)
    for name in game_source.EXEFS_REQUIRED:
        (empty_dump / "exefs" / name).write_bytes(b"" if name == "main" else b"NONEMPTY")
    assert game_source.locate_extracted_dump(empty_dump) is None
    with pytest.raises(ValueError, match="No valid exefs"):
        game_source.resolve_game_source(empty_dump, work_dir=work)

    # External symlink in extracted dump is rejected
    outside = tmp_path / "outside_secret"
    outside.write_bytes(b"SECRET")
    tar_path = tmp_path / "symlink_test.tar"
    tar_path.write_bytes(b"PLACEHOLDER")

    def _fake_extract_with_external_symlink(_archive: Path, dest: Path) -> None:
        (dest / "exefs").mkdir(parents=True, exist_ok=True)
        for name in game_source.EXEFS_REQUIRED:
            if name == "main":
                (dest / "exefs" / name).symlink_to(outside)
            else:
                (dest / "exefs" / name).write_bytes(b"OK")

    try:
        (tmp_path / "probe_symlink").symlink_to(outside)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    with monkeypatch.context() as mp:
        mp.setattr(game_source, "_safe_extract_tar", _fake_extract_with_external_symlink)
        with pytest.raises(ValueError, match="outside"):
            game_source.resolve_game_source(tar_path, work_dir=work)
    assert not (work / "extracted-symlink_test" / ".extract_stamp.json").exists()


def test_prepare_ps5_shaders_validate_spirv_and_atomic_pack_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import struct
    import sys

    scripts_dir = PROJECT_ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import prepare_ps5_shaders as pps

    header = struct.pack("<5I", 0x07230203, 0x00010000, 0, 4, 0)
    op_entry = struct.pack("<4I", (4 << 16) | 15, 0, 1, 0x006E696D)
    op_func = struct.pack("<5I", (5 << 16) | 54, 2, 1, 0, 3)
    op_func_end = struct.pack("<I", (1 << 16) | 56)

    valid_spv = header + op_entry + op_func + op_func_end
    pps.validate_spirv_module(valid_spv)

    # Bad magic
    bad_magic = struct.pack("<5I", 0xDEADBEEF, 0x00010000, 0, 4, 0) + op_entry + op_func + op_func_end
    with pytest.raises(ValueError, match="magic"):
        pps.validate_spirv_module(bad_magic)

    # Truncated instruction / misaligned
    with pytest.raises(ValueError):
        pps.validate_spirv_module(valid_spv[:-4])
    with pytest.raises(ValueError):
        pps.validate_spirv_module(valid_spv[:-1])
    with pytest.raises(ValueError):
        pps.validate_spirv_module(header + struct.pack("<I", 0))

    # Unclosed OpFunction
    unclosed = header + op_entry + op_func
    with pytest.raises(ValueError, match="unclosed OpFunction"):
        pps.validate_spirv_module(unclosed)

    # Missing OpEntryPoint
    no_entry = header + op_func + op_func_end
    with pytest.raises(ValueError, match="OpEntryPoint"):
        pps.validate_spirv_module(no_entry)

    # Atomic publish + rejection of corrupt .spv without overwriting existing shader-cache.pack
    cache_dir = tmp_path / "cache"
    target_dir = tmp_path / "target"
    cache_dir.mkdir()
    target_dir.mkdir()
    existing_pack = target_dir / "shader-cache.pack"
    existing_pack.write_bytes(b"KNOWN_GOOD_PACK")

    key_hex = "a" * 64
    (cache_dir / f"{key_hex}.spv").write_bytes(unclosed)
    (cache_dir / f"{key_hex}.res.json").write_bytes(b'{"stage":"vs"}')

    caps = pps.load_ps5_caps(pps.DEFAULT_CAPS_PATH)
    with pytest.raises(ValueError, match="unclosed OpFunction"):
        pps.pack_ps5_shader_cache(
            cache_dir,
            out_dir=target_dir,
            caps=caps,
            base_xlate_id="b" * 64,
        )
    assert existing_pack.read_bytes() == b"KNOWN_GOOD_PACK"
    assert not list(target_dir.glob("*.tmp"))

    # Replace with valid SPIR-V -> validates and atomically replaces shader-cache.pack
    (cache_dir / f"{key_hex}.spv").write_bytes(valid_spv)
    manifest = pps.pack_ps5_shader_cache(
        cache_dir,
        out_dir=target_dir,
        caps=caps,
        base_xlate_id="b" * 64,
    )
    assert existing_pack.read_bytes()[:8] == b"TKSPACK1"
    assert manifest["packed_count"] >= 1
    assert not list(target_dir.glob("*.tmp"))


def test_gui_close_event_guard_offscreen() -> None:
    import os
    import sys

    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtGui import QCloseEvent

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from builder import gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)
    assert win._task_result_pending is False

    # 1. While _task_result_pending is True, closeEvent must be ignored
    win._set_busy(True, label="Building...")
    assert win._task_result_pending is True
    ev_pending = QCloseEvent()
    win.closeEvent(ev_pending)
    assert not ev_pending.isAccepted()
    assert win.close() is False

    # 2. While a QThread worker reports isRunning() == True, closeEvent must be ignored
    win._set_busy(False)
    assert win._task_result_pending is False

    class _FakeRunningWorker:
        def isRunning(self) -> bool:
            return True

    win._worker = _FakeRunningWorker()  # type: ignore[assignment]
    ev_running = QCloseEvent()
    win.closeEvent(ev_running)
    assert not ev_running.isAccepted()
    assert win.close() is False

    # 3. When idle (no pending result and worker not running), closeEvent is accepted
    class _FakeIdleWorker:
        def isRunning(self) -> bool:
            return False

    win._worker = _FakeIdleWorker()  # type: ignore[assignment]
    ev_idle = QCloseEvent()
    win.closeEvent(ev_idle)
    assert ev_idle.isAccepted()
    assert win.close() is True
    app.processEvents()
