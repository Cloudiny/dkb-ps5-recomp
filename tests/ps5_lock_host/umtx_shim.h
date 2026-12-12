/*
 * Host Linux futex shim for testing ps5/dkb_lock_ps5.h without the PS5 SDK.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#pragma once

#include <linux/futex.h>
#include <sched.h>
#include <stdint.h>
#include <sys/syscall.h>
#include <unistd.h>

#define DKB_LK_WAIT(addr, val) \
    ((void)syscall(SYS_futex, (void *)(uintptr_t)(addr), FUTEX_WAIT_PRIVATE, (uint32_t)(val), NULL, NULL, 0))
#define DKB_LK_WAKE(addr, count) \
    ((void)syscall(SYS_futex, (void *)(uintptr_t)(addr), FUTEX_WAKE_PRIVATE, (int)(count), NULL, NULL, 0))

#if defined(__x86_64__) || defined(__i386__)
#define DKB_LK_PAUSE() __builtin_ia32_pause()
#else
#define DKB_LK_PAUSE() sched_yield()
#endif
