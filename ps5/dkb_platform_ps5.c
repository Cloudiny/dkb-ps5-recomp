/*
 * dkb-ps5-recomp — Full PS5 implementation of runtime/platform/platform.h.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "platform/platform.h"
#include "dkb_plat_ps5.h"

#include <ps5platform/context.h>
#include <ps5platform/kernel.h>
#include <ps5platform/klog.h>
#include <ps5platform/libc.h>

#include <arpa/inet.h>
#include <cpuid.h>
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/in.h>
#include <pthread.h>
#include <pthread_np.h>
#include <sched.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/umtx.h>
#include <time.h>
#include <ucontext.h>
#include <unistd.h>

/* ---- PS5 libkernel / UserService / SystemService / RADV declarations ---- */
extern int32_t sceKernelUsleep(uint32_t microseconds);
extern int32_t sceKernelClockGettime(clockid_t clock_id, struct timespec *tp);
extern int32_t scePthreadGetprio(pthread_t thread, int *prio);
extern int32_t scePthreadSetprio(pthread_t thread, int prio);
extern int32_t sceSystemServiceHideSplashScreen(void);
extern int32_t sceSystemServiceLoadExec(const char *path, const char *const *argv);
extern int32_t sceSystemServiceParamGetInt(int32_t param_id, int32_t *value);
extern int32_t sceUserServiceInitialize(const void *params);
extern int32_t sceUserServiceGetInitialUser(int32_t *user_id);
extern int32_t sceUserServiceGetUserName(int32_t user_id, char *user_name, size_t size);
extern void *vk_icdGetInstanceProcAddr(void *instance, const char *name) __attribute__((weak));
extern const char *cfg_get(const char *name) __attribute__((weak));
extern void dkb_ps5_write_watch_configure(void) __attribute__((weak));

#define DKB_SCE_SYS_PARAM_ID_LANG 1
#define DKB_PLAT_TIME_MAX 32535215999LL

/* ---- Dynamic PS5 Storage Root (/data, /mnt/ext1 M.2, /mnt/ext0, /mnt/usb0) ---- */
static volatile int32_t g_data_root_state = 0;
static char g_data_root[256] = DKB_PS5_DATA_ROOT;

static int ps5_path_readable(const char *path) {
    struct stat st;
    return stat(path, &st) == 0;
}

static int ps5_dir_readable(const char *path) {
    struct stat st;
    return path && path[0] && stat(path, &st) == 0 && S_ISDIR(st.st_mode);
}

static int write_all_fd(int fd, const void *data, size_t n);

static int ps5_strieq(const char *a, const char *b) {
    if (!a || !b) {
        return 0;
    }
    while (*a && *b) {
        unsigned char ca = (unsigned char)*a++;
        unsigned char cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca + ('a' - 'A'));
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb + ('a' - 'A'));
        if (ca != cb) {
            return 0;
        }
    }
    return (*a == '\0' && *b == '\0') ? 1 : 0;
}

/* Read an INI key from <ini_path> before cfg_init() runs (for early prompt-overlay selection). */
static int ps5_read_ini_key(const char *ini_path, const char *key, char *out, size_t cap) {
    if (!ini_path || !key || !out || cap == 0) {
        return 0;
    }
    out[0] = '\0';
    FILE *fp = fopen(ini_path, "rb");
    if (!fp) {
        return 0;
    }
    char line[512];
    int found = 0;
    while (fgets(line, sizeof(line), fp)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') {
            ++p;
        }
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '#' || *p == ';' || *p == '[') {
            continue;
        }
        char *eq = strchr(p, '=');
        if (!eq) {
            continue;
        }
        char *kend = eq;
        while (kend > p && (kend[-1] == ' ' || kend[-1] == '\t')) {
            --kend;
        }
        *kend = '\0';
        if (!ps5_strieq(p, key)) {
            continue;
        }
        char *v = eq + 1;
        while (*v == ' ' || *v == '\t') {
            ++v;
        }
        size_t vlen = strlen(v);
        while (vlen > 0 && (v[vlen - 1] == '\n' || v[vlen - 1] == '\r' ||
                            v[vlen - 1] == ' ' || v[vlen - 1] == '\t')) {
            v[--vlen] = '\0';
        }
        if (vlen >= 2 && v[0] == '"' && v[vlen - 1] == '"') {
            v[vlen - 1] = '\0';
            ++v;
            vlen -= 2;
        }
        if (vlen > 0 && vlen < cap) {
            memcpy(out, v, vlen + 1u);
            found = 1;
        }
    }
    fclose(fp);
    return found;
}

/* PS5 libc.prx flushes stderr synchronously on every fprintf()/fwrite(), causing 700-1800 ms
 * VFS stalls during runtime/RADV log bursts. Silence stdout/stderr to /dev/null by default
 * unless <data_root>/verbose.flag exists or DKB_PS5_VERBOSE=1 is set, while keeping
 * dkb_ps5_klog() and <data_root>/logs/dkb.log + dkb_ps5.log working via raw write(). */
static volatile int32_t g_stdio_state = 0;

static void ps5_configure_stdio_once(const char *root) {
    if (__builtin_expect(__atomic_load_n(&g_stdio_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return;
    }
    int32_t exp = 0;
    if (!__atomic_compare_exchange_n(&g_stdio_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        while (__atomic_load_n(&g_stdio_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
        return;
    }
    const char *vb = getenv("DKB_PS5_VERBOSE");
    int verbose = (vb && atoi(vb) != 0);
    if (!verbose && root && *root) {
        char flag_path[320];
        snprintf(flag_path, sizeof(flag_path), "%s/verbose.flag", root);
        verbose = ps5_path_readable(flag_path);
    }
    if (verbose) {
        (void)ps5_klog_capture_stderr("[dkb-ps5] ");
    } else {
        (void)freopen("/dev/null", "w", stdout);
        (void)freopen("/dev/null", "w", stderr);
    }
    __atomic_store_n(&g_stdio_state, 2, __ATOMIC_RELEASE);
}

/* Seed or migrate writable <data_root>/dkb.ini once from /app0/dkb.ini.
 * Versioned via ps5_cfg_ver so upgrades from older releases (< 2) replace stale configs
 * (backing up the previous file to dkb.ini.bak) without ever overwriting user changes on
 * subsequent boots once ps5_cfg_ver >= DKB_PS5_CFG_VER_CURRENT. */
#define DKB_PS5_CFG_VER_CURRENT 2

static void ps5_seed_ini_from_app0(const char *root) {
    if (!root || !*root) {
        return;
    }
    char dst_ini[320];
    snprintf(dst_ini, sizeof(dst_ini), "%s/dkb.ini", root);
    int existed = ps5_path_readable(dst_ini);
    int old_ver = 0;
    if (existed) {
        char ver_buf[32] = {0};
        if (ps5_read_ini_key(dst_ini, "ps5_cfg_ver", ver_buf, sizeof(ver_buf))) {
            old_ver = atoi(ver_buf);
        }
        if (old_ver >= DKB_PS5_CFG_VER_CURRENT) {
            return;
        }
    }
    const char *src_ini = "/app0/dkb.ini";
    int sfd = open(src_ini, O_RDONLY | O_CLOEXEC);
    if (sfd < 0) {
        return;
    }
    struct stat st;
    if (fstat(sfd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > (1LL << 20)) {
        close(sfd);
        return;
    }
    char tmp_ini[360];
    snprintf(tmp_ini, sizeof(tmp_ini), "%s/dkb.ini.seed.tmp", root);
    int dfd = open(tmp_ini, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    if (dfd < 0) {
        close(sfd);
        return;
    }
    char buf[4096];
    int ok = 1;
    for (;;) {
        ssize_t r = read(sfd, buf, sizeof(buf));
        if (r < 0) {
            if (errno == EINTR) {
                continue;
            }
            ok = 0;
            break;
        }
        if (r == 0) {
            break;
        }
        if (!write_all_fd(dfd, buf, (size_t)r)) {
            ok = 0;
            break;
        }
    }
    if (close(dfd) != 0) {
        ok = 0;
    }
    close(sfd);
    if (ok) {
        if (existed) {
            char bak_ini[360];
            snprintf(bak_ini, sizeof(bak_ini), "%s/dkb.ini.bak", root);
            (void)rename(dst_ini, bak_ini);
        }
        if (rename(tmp_ini, dst_ini) == 0) {
            char msg[448];
            if (existed) {
                snprintf(msg, sizeof(msg),
                         "[dkb-ps5] migrated stale %s (ps5_cfg_ver %d -> %d; backup at %s/dkb.ini.bak)\n",
                         dst_ini, old_ver, DKB_PS5_CFG_VER_CURRENT, root);
            } else {
                snprintf(msg, sizeof(msg), "[dkb-ps5] seeded %s from %s\n", dst_ini, src_ini);
            }
            dkb_ps5_klog(msg);
            return;
        }
    }
    (void)unlink(tmp_ini);
}

const char *dkb_ps5_data_root(void) {
    if (__builtin_expect(__atomic_load_n(&g_data_root_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return g_data_root;
    }
    int32_t exp = 0;
    if (!__atomic_compare_exchange_n(&g_data_root_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        while (__atomic_load_n(&g_data_root_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
        return g_data_root;
    }

    int resolved = 0;
    /* 1. Explicit storage marker written beside eboot.bin by PS5DkbBuilder FTP deployer. */
    FILE *f = fopen("/app0/dkb_data_root.txt", "r");
    if (f) {
        char buf[256];
        if (fgets(buf, sizeof(buf), f)) {
            size_t len = strlen(buf);
            while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r' ||
                               buf[len - 1] == ' ' || buf[len - 1] == '/')) {
                buf[--len] = '\0';
            }
            if (len > 1 && buf[0] == '/') {
                snprintf(g_data_root, sizeof(g_data_root), "%s", buf);
                resolved = 1;
            }
        }
        fclose(f);
    }

    /* 2. Explicit environment override. */
    if (!resolved) {
        const char *env = getenv("DKB_PS5_DATA_ROOT");
        if (env && env[0] == '/') {
            size_t len = strlen(env);
            while (len > 1 && env[len - 1] == '/') {
                --len;
            }
            if (len < sizeof(g_data_root)) {
                memcpy(g_data_root, env, len);
                g_data_root[len] = '\0';
                resolved = 1;
            }
        }
    }

    /* 3. Auto-probe M.2 (/mnt/ext1), extended/USB (/mnt/ext0, /mnt/usb0), then internal (/data). */
    if (!resolved) {
        static const char *const kCandidates[] = {
            "/mnt/ext1/dkb-ps5",
            "/mnt/ext0/dkb-ps5",
            "/mnt/usb0/dkb-ps5",
            "/data/dkb-ps5",
        };
        for (size_t i = 0; i < sizeof(kCandidates) / sizeof(kCandidates[0]); ++i) {
            char probe[320];
            snprintf(probe, sizeof(probe), "%s/dkb.ini", kCandidates[i]);
            if (ps5_path_readable(probe)) {
                snprintf(g_data_root, sizeof(g_data_root), "%s", kCandidates[i]);
                resolved = 1;
                break;
            }
            snprintf(probe, sizeof(probe), "%s/romfs-index.bin", kCandidates[i]);
            if (ps5_path_readable(probe)) {
                snprintf(g_data_root, sizeof(g_data_root), "%s", kCandidates[i]);
                resolved = 1;
                break;
            }
            snprintf(probe, sizeof(probe), "%s/game/exefs/main.npdm", kCandidates[i]);
            if (ps5_path_readable(probe)) {
                snprintf(g_data_root, sizeof(g_data_root), "%s", kCandidates[i]);
                resolved = 1;
                break;
            }
        }
    }

    if (!resolved) {
        snprintf(g_data_root, sizeof(g_data_root), "%s", DKB_PS5_DATA_ROOT);
    }
    __atomic_store_n(&g_data_root_state, 2, __ATOMIC_RELEASE);
    return g_data_root;
}

/* ---- Logging (klog + <data_root>/logs/dkb_ps5.log tee) ---- */
static pthread_mutex_t g_log_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_log_fd = -1;

static void ps5_open_log_file_once(void) {
    pthread_mutex_lock(&g_log_mu);
    if (g_log_fd < 0) {
        const char *root = dkb_ps5_data_root();
        char logs_dir[320];
        char klog_path[340];
        snprintf(logs_dir, sizeof(logs_dir), "%s/logs", root);
        snprintf(klog_path, sizeof(klog_path), "%s/dkb_ps5.log", logs_dir);
        (void)mkdir(root, 0777);
        (void)mkdir(logs_dir, 0777);
        g_log_fd = open(klog_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0666);
    }
    pthread_mutex_unlock(&g_log_mu);
}

void dkb_ps5_klog(const char *msg) {
    if (!msg || !*msg) {
        return;
    }
    (void)sceKernelDebugOutText(0, msg);
    ps5_open_log_file_once();
    pthread_mutex_lock(&g_log_mu);
    if (g_log_fd >= 0) {
        size_t len = strlen(msg);
        ssize_t w = write(g_log_fd, msg, len);
        (void)w;
    }
    pthread_mutex_unlock(&g_log_mu);
}

void dkb_ps5_klog_signal_safe(const char *msg) {
    if (!msg || !*msg) {
        return;
    }
    (void)sceKernelDebugOutText(0, msg);
    int fd = __atomic_load_n(&g_log_fd, __ATOMIC_RELAXED);
    if (fd >= 0) {
        size_t len = 0;
        while (msg[len] != '\0') {
            ++len;
        }
        ssize_t w = write(fd, msg, len);
        (void)w;
    }
}

/* ---- TSC clock scaling & CPU topology ---- */
static PlatScale g_tsc_scale = {1, 0};
static uint64_t g_tsc_hz = 1000000000ULL;
static volatile int32_t g_tsc_state = 0;

static void ps5_init_tsc_once(void) {
    if (__builtin_expect(__atomic_load_n(&g_tsc_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return;
    }
    int32_t exp = 0;
    if (__atomic_compare_exchange_n(&g_tsc_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        uint64_t hz = sceKernelGetTscFrequency();
        if (hz == 0) {
            hz = 1000000000ULL;
        }
        g_tsc_hz = hz;
        g_tsc_scale = plat_scale(1000000000ULL, hz);
        __atomic_store_n(&g_tsc_state, 2, __ATOMIC_RELEASE);
    } else {
        while (__atomic_load_n(&g_tsc_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
    }
}

typedef struct DkbPhysCore {
    int l3;
    unsigned core;
    uint64_t smt_mask;
} DkbPhysCore;

static DkbPhysCore g_phys_cores[64];
static int g_phys_core_count = 0;
static uint64_t g_cpu_all = 0;
static uint64_t g_cpu_first = 0;
static uint32_t g_cpu_usable = 0;
static uint64_t g_ccx_replay_mask = 0;
static uint64_t g_ccx_bg_mask = 0;
static int g_ccx_replay_l3 = -1;
static int g_ccx_bg_l3 = -1;
static int g_ccx_replay_cores = 0;
static int g_ccx_bg_cores = 0;
static volatile int g_ccx_pin_enabled = 1;
static volatile int g_lock_wake_one = 1;
static volatile int g_lock_cfg_frozen = 0;
static int g_base_prio = 700;
static volatile int32_t g_topo_state = 0;

int dkb_ps5_ccx_pin_enabled(void) {
    return __atomic_load_n(&g_ccx_pin_enabled, __ATOMIC_ACQUIRE);
}

static int ps5_parse_bool_flag(const char *v, int default_val) {
    if (!v || !*v) {
        return default_val;
    }
    if (strcmp(v, "1") == 0 || ps5_strieq(v, "true") ||
        ps5_strieq(v, "yes") || ps5_strieq(v, "on")) {
        return 1;
    }
    if (strcmp(v, "0") == 0 || ps5_strieq(v, "false") ||
        ps5_strieq(v, "no") || ps5_strieq(v, "off")) {
        return 0;
    }
    return default_val;
}

static void ps5_configure_lock_and_ccx_once(const char *root) {
    if (__atomic_exchange_n(&g_lock_cfg_frozen, 1, __ATOMIC_ACQ_REL) != 0) {
        return;
    }
    char ini_path[320];
    ini_path[0] = '\0';
    if (root && *root) {
        snprintf(ini_path, sizeof(ini_path), "%s/dkb.ini", root);
    }

    char val[64];
    const char *lv = getenv("DKB_PS5_LOCK_WAKE_ONE");
    if ((!lv || !*lv) && ini_path[0] && ps5_read_ini_key(ini_path, "ps5_lock_wake_one", val, sizeof(val))) {
        lv = val;
    }
    int wake_one = ps5_parse_bool_flag(lv, 1);
    __atomic_store_n(&g_lock_wake_one, wake_one, __ATOMIC_RELEASE);

    char cval[64];
    const char *cv = getenv("DKB_PS5_CCX_PIN");
    if ((!cv || !*cv) && ini_path[0] && ps5_read_ini_key(ini_path, "ps5_ccx_pin", cval, sizeof(cval))) {
        cv = cval;
    }
    int ccx_pin = ps5_parse_bool_flag(cv, 1);
    __atomic_store_n(&g_ccx_pin_enabled, ccx_pin, __ATOMIC_RELEASE);

    char msg[128];
    snprintf(msg, sizeof(msg), "[dkb-ps5] lock wake_one=%d ccx_pin=%d\n", wake_one, ccx_pin);
    dkb_ps5_klog(msg);
}

/* Kept for ABI symmetry; g_lock_wake_one is intentionally frozen before the first thread starts
 * so wake_one can never flip mid-flight and strand _umtx_op sleepers. */
void dkb_ps5_lock_configure(void) {
    ps5_configure_lock_and_ccx_once(dkb_ps5_data_root());
}

static void ps5_probe_topology_once(void) {
    if (__builtin_expect(__atomic_load_n(&g_topo_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return;
    }
    int32_t exp = 0;
    if (!__atomic_compare_exchange_n(&g_topo_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        while (__atomic_load_n(&g_topo_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
        return;
    }

    int prio = 0;
    if (scePthreadGetprio(pthread_self(), &prio) == 0 && prio > 0) {
        g_base_prio = prio;
    } else {
        g_base_prio = 700;
    }

    uint64_t mask = 0;
    if (scePthreadGetaffinity(pthread_self(), &mask) != 0 || mask == 0) {
        mask = 0x1FFFULL; /* 13 usable SMT threads on PS5 Zen 2 */
    }
    g_cpu_all = mask;
    g_cpu_usable = (uint32_t)__builtin_popcountll(mask);
    g_cpu_first = 0;
    g_phys_core_count = 0;

    for (int i = 0; i < 64; ++i) {
        if (((mask >> i) & 1ULL) == 0ULL) {
            continue;
        }
        if (scePthreadSetaffinity(pthread_self(), 1ULL << i) != 0) {
            continue;
        }
        sched_yield();

        unsigned a = 0, b = 0, c = 0, d = 0, share = 0;
        __cpuid_count(0x8000001eu, 0u, a, b, c, d);
        unsigned apic = a;
        unsigned core = b & 0xffu;

        __cpuid_count(0x8000001du, 3u, a, b, c, d);
        if ((a & 0x1fu) != 0u && ((a >> 5) & 7u) == 3u) {
            share = ((a >> 14) & 0xfffu) + 1u;
        }
        int l3 = (int)apic;
        if (share > 0u) {
            for (unsigned s = share - 1u; s > 0u; s >>= 1) {
                l3 >>= 1;
            }
        }

        int found = -1;
        for (int k = 0; k < g_phys_core_count; ++k) {
            if (g_phys_cores[k].l3 == l3 && g_phys_cores[k].core == core) {
                found = k;
                break;
            }
        }
        if (found >= 0) {
            g_phys_cores[found].smt_mask |= (1ULL << i);
        } else if (g_phys_core_count < 64) {
            g_phys_cores[g_phys_core_count].l3 = l3;
            g_phys_cores[g_phys_core_count].core = core;
            g_phys_cores[g_phys_core_count].smt_mask = (1ULL << i);
            g_phys_core_count++;
            g_cpu_first |= (1ULL << i);
        }
    }
    (void)scePthreadSetaffinity(pthread_self(), mask);

    if (g_phys_core_count == 0) {
        for (int i = 0; i < 64 && g_phys_core_count < 64; ++i) {
            if (((mask >> i) & 1ULL) == 0ULL) {
                continue;
            }
            g_phys_cores[g_phys_core_count].l3 = 0;
            g_phys_cores[g_phys_core_count].core = (unsigned)i;
            g_phys_cores[g_phys_core_count].smt_mask = (1ULL << i);
            g_phys_core_count++;
            g_cpu_first |= (1ULL << i);
        }
    }

    /* Tier-2 Zen 2 CCX topology split: group physical cores by shared L3 cache ID.
     * On PS5 (7 game cores = 4-core CCX + 3-core CCX), the larger L3 domain hosts the 4-thread
     * parallel Vulkan replay + recorder + completion so the ring buffer and descriptor sets stay
     * L3-hot without cross-CCX Infinity Fabric traffic, while background workers run on the
     * secondary CCX. */
    int l3_ids[8];
    int l3_cores[8];
    uint64_t l3_masks[8];
    int nl3 = 0;
    for (int k = 0; k < g_phys_core_count; ++k) {
        int id = g_phys_cores[k].l3;
        int idx = -1;
        for (int j = 0; j < nl3; ++j) {
            if (l3_ids[j] == id) {
                idx = j;
                break;
            }
        }
        if (idx < 0 && nl3 < 8) {
            idx = nl3++;
            l3_ids[idx] = id;
            l3_cores[idx] = 0;
            l3_masks[idx] = 0ULL;
        }
        if (idx >= 0) {
            l3_cores[idx]++;
            l3_masks[idx] |= g_phys_cores[k].smt_mask;
        }
    }
    if (nl3 >= 2) {
        int best = 0;
        for (int j = 1; j < nl3; ++j) {
            if (l3_cores[j] > l3_cores[best]) {
                best = j;
            }
        }
        g_ccx_replay_l3 = l3_ids[best];
        g_ccx_replay_cores = l3_cores[best];
        g_ccx_replay_mask = l3_masks[best];
        g_ccx_bg_mask = 0ULL;
        g_ccx_bg_cores = 0;
        g_ccx_bg_l3 = -1;
        for (int j = 0; j < nl3; ++j) {
            if (j == best) {
                continue;
            }
            if (g_ccx_bg_l3 < 0) {
                g_ccx_bg_l3 = l3_ids[j];
            }
            g_ccx_bg_cores += l3_cores[j];
            g_ccx_bg_mask |= l3_masks[j];
        }
        char ccx_msg[192];
        snprintf(
            ccx_msg,
            sizeof(ccx_msg),
            "[dkb-ps5] ccx: replay_l3=%d(%d cores mask=0x%llx) bg_l3=%d(%d cores mask=0x%llx) total=%d cores/%u smt\n",
            g_ccx_replay_l3,
            g_ccx_replay_cores,
            (unsigned long long)g_ccx_replay_mask,
            g_ccx_bg_l3,
            g_ccx_bg_cores,
            (unsigned long long)g_ccx_bg_mask,
            g_phys_core_count,
            g_cpu_usable
        );
        dkb_ps5_klog(ccx_msg);
    }

    __atomic_store_n(&g_topo_state, 2, __ATOMIC_RELEASE);
}

/* ---- Per-user PS5 save isolation ---- */
static char g_user_save_dir[PLAT_PATH_MAX];
static volatile int32_t g_user_dir_state = 0;

static void ps5_init_user_save_dir_once(void) {
    if (__builtin_expect(__atomic_load_n(&g_user_dir_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return;
    }
    int32_t exp = 0;
    if (!__atomic_compare_exchange_n(&g_user_dir_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        while (__atomic_load_n(&g_user_dir_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
        return;
    }

    const char *root = dkb_ps5_data_root();
    char saves_root[320];
    char logs_dir[320];
    char tmp_dir[320];
    char mesa_dir[320];
    char exefs_dir[320];
    char romfs_dir[320];
    char mods_dir[320];
    char idx_path[320];
    char idx_parent[256];
    char shader_dir[320];
    char pipe_path[320];
    snprintf(saves_root, sizeof(saves_root), "%s/saves", root);
    snprintf(logs_dir, sizeof(logs_dir), "%s/logs", root);
    snprintf(tmp_dir, sizeof(tmp_dir), "%s/tmp", root);
    snprintf(mesa_dir, sizeof(mesa_dir), "%s/mesa-cache", root);
    snprintf(mods_dir, sizeof(mods_dir), "%s/mods", root);
    snprintf(pipe_path, sizeof(pipe_path), "%s/pipeline-cache.bin", root);

    (void)mkdir(root, 0777);
    (void)mkdir(saves_root, 0777);
    (void)mkdir(logs_dir, 0777);
    (void)mkdir(tmp_dir, 0777);
    (void)mkdir(mesa_dir, 0777);
    (void)mkdir(mods_dir, 0777);

    ps5_configure_stdio_once(root);
    ps5_open_log_file_once();
    ps5_seed_ini_from_app0(root);

    /* Read-only /app0 .ffpkg assets with automatic fallback to writable <data_root>. */
    char probe[384];
    if (ps5_path_readable("/app0/game/exefs/main.npdm")) {
        snprintf(exefs_dir, sizeof(exefs_dir), "/app0/game/exefs");
    } else if (ps5_path_readable("/app0/exefs/main.npdm")) {
        snprintf(exefs_dir, sizeof(exefs_dir), "/app0/exefs");
    } else {
        snprintf(probe, sizeof(probe), "%s/game/exefs/main.npdm", root);
        if (ps5_path_readable(probe)) {
            snprintf(exefs_dir, sizeof(exefs_dir), "%s/game/exefs", root);
        } else {
            snprintf(probe, sizeof(probe), "%s/exefs/main.npdm", root);
            if (ps5_path_readable(probe)) {
                snprintf(exefs_dir, sizeof(exefs_dir), "%s/exefs", root);
            } else {
                snprintf(exefs_dir, sizeof(exefs_dir), "%s/game/exefs", root);
            }
        }
    }

    int app0_romfs = 0;
    if (ps5_path_readable("/app0/game/romfs/romfs.bin") ||
        ps5_path_readable("/app0/game/romfs/index.json")) {
        snprintf(romfs_dir, sizeof(romfs_dir), "/app0/game/romfs");
        app0_romfs = 1;
    } else if (ps5_path_readable("/app0/romfs/romfs.bin") ||
               ps5_path_readable("/app0/romfs/index.json")) {
        snprintf(romfs_dir, sizeof(romfs_dir), "/app0/romfs");
        app0_romfs = 1;
    } else {
        snprintf(probe, sizeof(probe), "%s/game/romfs", root);
        if (ps5_dir_readable(probe)) {
            snprintf(romfs_dir, sizeof(romfs_dir), "%s/game/romfs", root);
        } else {
            snprintf(probe, sizeof(probe), "%s/romfs", root);
            if (ps5_dir_readable(probe)) {
                snprintf(romfs_dir, sizeof(romfs_dir), "%s/romfs", root);
            } else {
                snprintf(romfs_dir, sizeof(romfs_dir), "%s/game/romfs", root);
            }
        }
    }

    if (app0_romfs && ps5_path_readable("/app0/romfs-index.bin")) {
        snprintf(idx_path, sizeof(idx_path), "/app0/romfs-index.bin");
        snprintf(idx_parent, sizeof(idx_parent), "/app0");
    } else {
        snprintf(idx_path, sizeof(idx_path), "%s/romfs-index.bin", root);
        snprintf(idx_parent, sizeof(idx_parent), "%s", root);
        if (!ps5_path_readable(idx_path) && ps5_path_readable("/app0/romfs-index.bin")) {
            snprintf(idx_path, sizeof(idx_path), "/app0/romfs-index.bin");
            snprintf(idx_parent, sizeof(idx_parent), "/app0");
        }
    }

    {
        char writable_pack[360];
        char writable_flag[360];
        snprintf(writable_pack, sizeof(writable_pack), "%s/shader-cache/shader-cache.pack", root);
        snprintf(writable_flag, sizeof(writable_flag), "%s/shader-cache/.writable", root);
        if (ps5_path_readable(writable_pack) || ps5_path_readable(writable_flag)) {
            snprintf(shader_dir, sizeof(shader_dir), "%s/shader-cache", root);
        } else if (ps5_path_readable("/app0/shader-cache/shader-cache.pack")) {
            snprintf(shader_dir, sizeof(shader_dir), "/app0/shader-cache");
        } else {
            snprintf(shader_dir, sizeof(shader_dir), "%s/shader-cache", root);
        }
    }

    /* Ensure all runtime paths follow the resolved /app0 or storage root (/data, /mnt/ext1, /mnt/ext0, /mnt/usb0). */
    (void)setenv("DKB_EXEFS", exefs_dir, 1);
    (void)setenv("DKB_ROMFS", romfs_dir, 1);
    (void)setenv("DKB_ROMFS_INDEX", idx_path, 1);
    (void)setenv("DKB_ROMFS_MODS", mods_dir, 1);
    (void)setenv("DKB_SHADER_CACHE", shader_dir, 1);
    (void)setenv("DKB_PIPELINE_CACHE", pipe_path, 1);
    (void)setenv("MESA_SHADER_CACHE_DIR", mesa_dir, 1);

    /* Prompt overlays (romfs-patches-ps / romfs-patches-ps-nintendo): prefer <data_root>,
     * fall back to /app0 when bundled in .ffpkg and index_dir differs from chosen root. */
    {
        char ini_path[320];
        char pad_prompts_val[64] = {0};
        char pad_layout_val[64] = {0};
        snprintf(ini_path, sizeof(ini_path), "%s/dkb.ini", root);
        const char *env_prompts = getenv("DKB_PAD_PROMPTS");
        const char *env_layout = getenv("DKB_PAD_LAYOUT");
        if (env_prompts && *env_prompts) {
            snprintf(pad_prompts_val, sizeof(pad_prompts_val), "%s", env_prompts);
        } else {
            (void)ps5_read_ini_key(ini_path, "pad_prompts", pad_prompts_val, sizeof(pad_prompts_val));
        }
        if (env_layout && *env_layout) {
            snprintf(pad_layout_val, sizeof(pad_layout_val), "%s", env_layout);
        } else {
            (void)ps5_read_ini_key(ini_path, "pad_layout", pad_layout_val, sizeof(pad_layout_val));
        }

        if (!getenv("DKB_ROMFS_PATCHES") && !ps5_strieq(pad_prompts_val, "switch")) {
            const char *patch_name = ps5_strieq(pad_layout_val, "nintendo")
                                         ? "romfs-patches-ps-nintendo"
                                         : "romfs-patches-ps";
            char data_patches[384];
            char data_manifest[420];
            char app0_patches[128];
            char app0_manifest[160];
            const char *chosen_patches = NULL;
            const char *chosen_base = NULL;
            snprintf(data_patches, sizeof(data_patches), "%s/%s", root, patch_name);
            snprintf(data_manifest, sizeof(data_manifest), "%s/manifest.tsv", data_patches);
            snprintf(app0_patches, sizeof(app0_patches), "/app0/%s", patch_name);
            snprintf(app0_manifest, sizeof(app0_manifest), "%s/manifest.tsv", app0_patches);
            if (ps5_path_readable(data_manifest)) {
                chosen_patches = data_patches;
                chosen_base = root;
            } else if (ps5_path_readable(app0_manifest)) {
                chosen_patches = app0_patches;
                chosen_base = "/app0";
            }
            if (chosen_patches && strcmp(chosen_base, idx_parent) != 0) {
                (void)setenv("DKB_ROMFS_PATCHES", chosen_patches, 1);
            }
        }
    }

    (void)sceUserServiceInitialize(NULL);
    int32_t uid = 0;
    if (sceUserServiceGetInitialUser(&uid) == 0 && uid > 0) {
        snprintf(g_user_save_dir, sizeof(g_user_save_dir), "%s/user_%08x", saves_root, (unsigned)uid);
    } else {
        snprintf(g_user_save_dir, sizeof(g_user_save_dir), "%s/default", saves_root);
    }
    (void)mkdir(g_user_save_dir, 0777);
    (void)setenv("DKB_PROFILE_DIR", g_user_save_dir, 1);

    char msg[1024];
    snprintf(msg, sizeof(msg),
             "[dkb-ps5] storage: root=%s exefs=%s romfs=%s idx=%s shader=%s save-dir=%s (uid=0x%08x)\n",
             root, exefs_dir, romfs_dir, idx_path, shader_dir, g_user_save_dir, (unsigned)uid);
    dkb_ps5_klog(msg);

    __atomic_store_n(&g_user_dir_state, 2, __ATOMIC_RELEASE);
}

int dkb_ps5_user_save_dir(char *out, size_t cap) {
    ps5_init_user_save_dir_once();
    if (!out || cap == 0) {
        return 0;
    }
    int n = snprintf(out, cap, "%s", g_user_save_dir);
    return (n > 0 && (size_t)n < cap) ? 1 : 0;
}

/* ---- One-time platform initialization ---- */
static uint64_t g_start_ns = 0;
static volatile int32_t g_plat_init_state = 0;
static volatile int32_t g_async_preempt = 0;

void dkb_ps5_set_async_preempt(int enabled) {
    __atomic_store_n(&g_async_preempt, enabled ? 1 : 0, __ATOMIC_RELEASE);
}

int dkb_ps5_get_async_preempt(void) {
    return __atomic_load_n(&g_async_preempt, __ATOMIC_ACQUIRE);
}

void dkb_ps5_init_platform(void) {
    if (__builtin_expect(__atomic_load_n(&g_plat_init_state, __ATOMIC_ACQUIRE) == 2, 1)) {
        return;
    }
    int32_t exp = 0;
    if (__atomic_compare_exchange_n(&g_plat_init_state, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        const char *root = dkb_ps5_data_root();
        ps5_configure_stdio_once(root);
        ps5_open_log_file_once();
        /* Freeze wake-one lock mode and CCX pinning before ANY secondary thread is created. */
        ps5_configure_lock_and_ccx_once(root);
        if (dkb_ps5_write_watch_configure != NULL) {
            dkb_ps5_write_watch_configure();
        }
        (void)sceSystemServiceHideSplashScreen();
        ps5_init_tsc_once();
        ps5_probe_topology_once();
        ps5_init_user_save_dir_once();

        const char *ap_env = getenv("DKB_PS5_ASYNC_PREEMPT");
        if (ap_env && strcmp(ap_env, "1") == 0) {
            __atomic_store_n(&g_async_preempt, 1, __ATOMIC_RELEASE);
        }

        /* PS5 RADV NAVI21 supports VK_EXT_external_memory_host zero-copy UMA import
         * (UMA_ZERO_COPY_OK). Default DKB_SHADOW=0 unless explicitly overridden to avoid
         * duplicating CPU-visible pools and copying tens of GiB/s in vk_mem_shadow_sync(). */
        (void)setenv("DKB_SHADOW", "0", 0);
        /* Enable RADV parallel replay feedback tracking (DKB_FENCE_EARLY stays auto-off under UMA DKB_SHADOW=0). */
        (void)setenv("DKB_PAR_FB", "1", 0);

        uint64_t now = plat_now_ns();
        __atomic_store_n(&g_start_ns, now ? now : 1ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&g_plat_init_state, 2, __ATOMIC_RELEASE);
    } else {
        while (__atomic_load_n(&g_plat_init_state, __ATOMIC_ACQUIRE) != 2) {
            plat_pause();
        }
    }
}

/* ---- Threads ---- */
struct PlatThread {
    pthread_t pt;
    PlatThreadFn fn;
    void *arg;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int done;
    int detached;
    int queued;
    int stack_slot;
    void *stack_va;
    int64_t stack_phys;
    size_t stack_map_sz;
    struct PlatThread *reap_next;
    char name[32];
};

static _Thread_local uint32_t tl_tid = 0;
static volatile uint32_t g_next_tid = 1;

/* Thread stacks in direct memory, placed in a
 * reserved [2^39, 2^40) host VA pool (PS5_KERNEL_MAP_FIXED) with mandatory 64 KiB guard,
 * serialized uncached 220 MiB DMEM floor check, and process-lifetime exit-driven reaper. */
static volatile int g_dmem_stacks_enabled = 0;
static pthread_mutex_t g_reaper_init_mu = PTHREAD_MUTEX_INITIALIZER;
static int g_reaper_state = 0; /* 0 = uninit, 1 = ready, -1 = failed (fail-closed to FMEM) */
static volatile int g_reaper_stop = 0;
static pthread_mutex_t g_reap_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_reap_cv = PTHREAD_COND_INITIALIZER;
static struct PlatThread *g_reap_head = NULL;
static struct PlatThread *g_reap_tail = NULL;

static pthread_mutex_t g_dstack_alloc_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t g_dstack_va_base = 0;
static int g_dstack_va_failed = 0;
static uint64_t g_dstack_slot_used[DKB_PS5_DSTACK_MAX_SLOTS / 64u] = {0};

static volatile uint64_t g_dstack_alloc_ok = 0;
static volatile uint64_t g_dstack_alloc_fallback = 0;
static volatile uint64_t g_dstack_reaped = 0;
static volatile uint64_t g_dstack_joined = 0;
static volatile uint64_t g_dstack_live = 0;
static volatile uint64_t g_dstack_peak = 0;
static volatile uint64_t g_dstack_live_bytes = 0;
static volatile uint64_t g_dstack_retained_bytes = 0;
static volatile uint64_t g_dstack_unmap_failed = 0;
static volatile uint64_t g_dstack_release_failed = 0;
static volatile uint64_t g_dstack_join_failed = 0;
static volatile uint64_t g_dstack_va_min = 0;
static volatile uint64_t g_dstack_va_max = 0;

void dkb_ps5_apply_dmem_stacks(int enabled) {
    __atomic_store_n(&g_dmem_stacks_enabled, enabled ? 1 : 0, __ATOMIC_RELEASE);
}

int dkb_ps5_get_dmem_stacks(void) {
    return __atomic_load_n(&g_dmem_stacks_enabled, __ATOMIC_ACQUIRE);
}

void dkb_ps5_dmem_stack_stats(DkbPs5DmemStackStats *out) {
    if (!out) {
        return;
    }
    out->alloc_ok = __atomic_load_n(&g_dstack_alloc_ok, __ATOMIC_ACQUIRE);
    out->alloc_fallback = __atomic_load_n(&g_dstack_alloc_fallback, __ATOMIC_ACQUIRE);
    out->reaped = __atomic_load_n(&g_dstack_reaped, __ATOMIC_ACQUIRE);
    out->joined = __atomic_load_n(&g_dstack_joined, __ATOMIC_ACQUIRE);
    out->live_count = __atomic_load_n(&g_dstack_live, __ATOMIC_ACQUIRE);
    out->peak_count = __atomic_load_n(&g_dstack_peak, __ATOMIC_ACQUIRE);
    out->live_bytes = __atomic_load_n(&g_dstack_live_bytes, __ATOMIC_ACQUIRE);
    out->retained_bytes = __atomic_load_n(&g_dstack_retained_bytes, __ATOMIC_ACQUIRE);
    out->unmap_failed = __atomic_load_n(&g_dstack_unmap_failed, __ATOMIC_ACQUIRE);
    out->release_failed = __atomic_load_n(&g_dstack_release_failed, __ATOMIC_ACQUIRE);
    out->join_failed = __atomic_load_n(&g_dstack_join_failed, __ATOMIC_ACQUIRE);
    out->va_min = __atomic_load_n(&g_dstack_va_min, __ATOMIC_ACQUIRE);
    out->va_max = __atomic_load_n(&g_dstack_va_max, __ATOMIC_ACQUIRE);
}

int dkb_ps5_dmem_stack_format_summary(char *out, size_t cap) {
    if (!out || cap == 0u) {
        return 0;
    }
    DkbPs5DmemStackStats st;
    dkb_ps5_dmem_stack_stats(&st);
    if (!dkb_ps5_get_dmem_stacks() && st.alloc_ok == 0ULL && st.alloc_fallback == 0ULL) {
        out[0] = '\0';
        return 0;
    }
    (void)snprintf(
        out, cap,
        "ps5_stack: ok=%llu fb=%llu reaped=%llu joined=%llu live=%llu/%llu bytes=%.2fMiB retained=%lluKiB "
        "fail=%llu/%llu/%llu va=0x%llx..0x%llx",
        (unsigned long long)st.alloc_ok,
        (unsigned long long)st.alloc_fallback,
        (unsigned long long)st.reaped,
        (unsigned long long)st.joined,
        (unsigned long long)st.live_count,
        (unsigned long long)st.peak_count,
        (double)st.live_bytes / 1048576.0,
        (unsigned long long)(st.retained_bytes >> 10),
        (unsigned long long)st.unmap_failed,
        (unsigned long long)st.release_failed,
        (unsigned long long)st.join_failed,
        (unsigned long long)st.va_min,
        (unsigned long long)st.va_max
    );
    return 1;
}

static void ps5_dstack_note_fallback(const char *reason) {
    uint64_t fb = __atomic_add_fetch(&g_dstack_alloc_fallback, 1ULL, __ATOMIC_RELAXED);
    if (fb == 1ULL) {
        char msg[160];
        (void)snprintf(msg, sizeof(msg), "[dkb-ps5][stack] DMEM stack fallback to FMEM (first reason: %s)\n",
                       reason ? reason : "unknown");
        dkb_ps5_klog(msg);
    }
}

static void ps5_dmem_stack_free_locked(void *va, int64_t phys, size_t map_sz, int slot, int track_live) {
    if (!va || map_sz == 0u) {
        return;
    }
    if (track_live) {
        __atomic_sub_fetch(&g_dstack_live, 1ULL, __ATOMIC_RELAXED);
    }
    if (sceKernelMunmap(va, map_sz) != 0) {
        __atomic_add_fetch(&g_dstack_unmap_failed, 1ULL, __ATOMIC_RELAXED);
        __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
        static int logged_unmap = 0;
        if (__atomic_exchange_n(&logged_unmap, 1, __ATOMIC_RELAXED) == 0) {
            dkb_ps5_klog("[dkb-ps5][stack] sceKernelMunmap failed; retaining physical DMEM owner and VA slot safely\n");
        }
        return;
    }
    /* Re-reserve the freed sub-range before returning the VA slot to the bitmap. */
    if (slot >= 0 && (uint32_t)slot < DKB_PS5_DSTACK_MAX_SLOTS) {
        void *re_va = va;
        int32_t rrc = sceKernelReserveVirtualRange(&re_va, map_sz, 0, (size_t)DKB_PS5_DIRECT_UNIT);
        if (rrc == 0 && re_va == va) {
            uint32_t u = (uint32_t)slot;
            g_dstack_slot_used[u >> 6] &= ~(1ULL << (u & 63u));
        } else if (rrc == 0 && re_va != NULL) {
            (void)sceKernelMunmap(re_va, map_sz);
        }
    }
    if (sceKernelReleaseDirectMemory(phys, map_sz) != 0) {
        __atomic_add_fetch(&g_dstack_release_failed, 1ULL, __ATOMIC_RELAXED);
        __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
        static int logged_rel = 0;
        if (__atomic_exchange_n(&logged_rel, 1, __ATOMIC_RELAXED) == 0) {
            dkb_ps5_klog("[dkb-ps5][stack] sceKernelReleaseDirectMemory failed after successful munmap\n");
        }
        return;
    }
    if (track_live) {
        __atomic_sub_fetch(&g_dstack_live_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
    }
}

static void ps5_dmem_stack_free_raw(void *va, int64_t phys, size_t map_sz, int slot, int track_live) {
    if (!va || map_sz == 0u) {
        return;
    }
    pthread_mutex_lock(&g_dstack_alloc_mu);
    ps5_dmem_stack_free_locked(va, phys, map_sz, slot, track_live);
    pthread_mutex_unlock(&g_dstack_alloc_mu);
}

static int ps5_dstack_pool_init_locked(void) {
    if (g_dstack_va_base != 0ULL) {
        return 1;
    }
    if (g_dstack_va_failed) {
        return 0;
    }
    /* PS5 maps unplaced direct memory into [256, 512) GiB (RADV/guest window) and refuses >= 1 TiB.
     * Reserve a 2 GiB host VA pool in [2^39, 2^40) = [512 GiB, 1 TiB) so every stack VA is safely
     * outside guest space (< 2^39) and below the 1 TiB kernel ceiling. */
    static const uint64_t kHints[] = {
        0x8400000000ULL, /* 528 GiB */
        0x9000000000ULL, /* 576 GiB */
        0xA000000000ULL, /* 640 GiB */
        0xC000000000ULL  /* 768 GiB */
    };
    const size_t pool_sz = (size_t)DKB_PS5_DSTACK_MAX_SLOTS * (size_t)DKB_PS5_DSTACK_SLOT_STRIDE;
    const size_t unit = (size_t)DKB_PS5_DIRECT_UNIT;
    for (size_t i = 0; i < sizeof(kHints) / sizeof(kHints[0]); ++i) {
        void *va = (void *)(uintptr_t)kHints[i];
        int32_t rc = sceKernelReserveVirtualRange(&va, pool_sz, 0, unit);
        if (rc == 0 && va != NULL) {
            uint64_t va_u = (uint64_t)(uintptr_t)va;
            if ((va_u & ((uint64_t)unit - 1ULL)) == 0ULL &&
                va_u >= DKB_PS5_GUEST_VA_LIMIT &&
                va_u + (uint64_t)pool_sz > va_u &&
                va_u + (uint64_t)pool_sz <= DKB_PS5_HOST_VA_LIMIT) {
                g_dstack_va_base = va_u;
                char msg[192];
                (void)snprintf(
                    msg, sizeof(msg),
                    "[dkb-ps5][stack] reserved DMEM stack VA pool: va=0x%llx..0x%llx (%u slots x %uMiB)\n",
                    (unsigned long long)va_u,
                    (unsigned long long)(va_u + (uint64_t)pool_sz),
                    (unsigned)DKB_PS5_DSTACK_MAX_SLOTS,
                    (unsigned)(DKB_PS5_DSTACK_SLOT_STRIDE >> 20)
                );
                dkb_ps5_klog(msg);
                return 1;
            }
            (void)sceKernelMunmap(va, pool_sz);
        }
    }
    g_dstack_va_failed = 1;
    dkb_ps5_klog("[dkb-ps5][stack] failed to reserve [2^39, 2^40) host VA pool; fallback FMEM\n");
    return 0;
}

static void ps5_reaper_enqueue(struct PlatThread *t) {
    t->reap_next = NULL;
    pthread_mutex_lock(&g_reap_mu);
    if (g_reap_tail) {
        g_reap_tail->reap_next = t;
    } else {
        g_reap_head = t;
    }
    g_reap_tail = t;
    pthread_cond_signal(&g_reap_cv);
    pthread_mutex_unlock(&g_reap_mu);
}

static void *ps5_stack_reaper_main(void *arg) {
    (void)arg;
    (void)plat_thread_id();
    (void)pthread_set_name_np(pthread_self(), "dkb_stack_reap");

    int clock_fail_streak = 0;
    while (!__atomic_load_n(&g_reaper_stop, __ATOMIC_ACQUIRE)) {
        pthread_mutex_lock(&g_reap_mu);
        while (!g_reap_head && !__atomic_load_n(&g_reaper_stop, __ATOMIC_ACQUIRE)) {
            pthread_cond_wait(&g_reap_cv, &g_reap_mu);
        }
        if (!g_reap_head) {
            pthread_mutex_unlock(&g_reap_mu);
            break;
        }
        struct PlatThread *t = g_reap_head;
        g_reap_head = t->reap_next;
        if (!g_reap_head) {
            g_reap_tail = NULL;
        }
        t->reap_next = NULL;
        int queue_empty_now = (g_reap_head == NULL);
        pthread_mutex_unlock(&g_reap_mu);

        /* Check clock_gettime before constructing
         * the 200 ms absolute CLOCK_REALTIME deadline for pthread_timedjoin_np. */
        struct timespec ts;
        if (clock_gettime(CLOCK_REALTIME, &ts) != 0) {
            static int logged_clk = 0;
            if (__atomic_exchange_n(&logged_clk, 1, __ATOMIC_RELAXED) == 0) {
                dkb_ps5_klog("[dkb-ps5][stack] reaper clock_gettime(CLOCK_REALTIME) failed; backing off\n");
            }
            if (++clock_fail_streak >= 8) {
                __atomic_store_n(&g_dmem_stacks_enabled, 0, __ATOMIC_RELEASE);
            }
            (void)sceKernelUsleep(1000u);
            ps5_reaper_enqueue(t);
            continue;
        }
        clock_fail_streak = 0;
        uint64_t nsec = (uint64_t)ts.tv_nsec + 200000000ULL; /* 200 ms */
        ts.tv_sec += (time_t)(nsec / 1000000000ULL);
        ts.tv_nsec = (long)(nsec % 1000000000ULL);

        int jrc = pthread_timedjoin_np(t->pt, NULL, &ts);
        if (jrc == ETIMEDOUT) {
            if (queue_empty_now) {
                (void)sceKernelUsleep(1000u);
            }
            ps5_reaper_enqueue(t);
            continue;
        }
        if (jrc != 0) {
            __atomic_add_fetch(&g_dstack_join_failed, 1ULL, __ATOMIC_RELAXED);
            __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)t->stack_map_sz, __ATOMIC_RELAXED);
            static int logged_rjoin = 0;
            if (__atomic_exchange_n(&logged_rjoin, 1, __ATOMIC_RELAXED) == 0) {
                char msg[128];
                (void)snprintf(msg, sizeof(msg), "[dkb-ps5][stack] reaper pthread_timedjoin_np failed rc=%d; retaining stack\n", jrc);
                dkb_ps5_klog(msg);
            }
            continue;
        }
        ps5_dmem_stack_free_raw(t->stack_va, t->stack_phys, t->stack_map_sz, t->stack_slot, 1);
        __atomic_add_fetch(&g_dstack_reaped, 1ULL, __ATOMIC_RELAXED);
        pthread_mutex_destroy(&t->mu);
        pthread_cond_destroy(&t->cv);
        free(t);
    }
    return NULL;
}

/* Process-lifetime reaper thread: created lazily before the first DMEM stack
 * admission; any creation failure permanently fails-closed to FMEM. */
static int ps5_ensure_stack_reaper(void) {
    if (__atomic_load_n(&g_reaper_state, __ATOMIC_ACQUIRE) == 1) {
        return 1;
    }
    pthread_mutex_lock(&g_reaper_init_mu);
    if (g_reaper_state == 0) {
        pthread_attr_t rattr;
        int ok = 0;
        if (pthread_attr_init(&rattr) == 0) {
            if (pthread_attr_setstacksize(&rattr, (size_t)DKB_PS5_MIN_STACK_B) == 0 &&
                pthread_attr_setdetachstate(&rattr, PTHREAD_CREATE_DETACHED) == 0) {
                pthread_t rpt;
                if (pthread_create(&rpt, &rattr, ps5_stack_reaper_main, NULL) == 0) {
                    ok = 1;
                }
            }
            (void)pthread_attr_destroy(&rattr);
        }
        if (ok) {
            __atomic_store_n(&g_reaper_state, 1, __ATOMIC_RELEASE);
        } else {
            __atomic_store_n(&g_reaper_state, -1, __ATOMIC_RELEASE);
            /* Fail-closed to FMEM so detached DMEM stacks can never leak without a reaper. */
            __atomic_store_n(&g_dmem_stacks_enabled, 0, __ATOMIC_RELEASE);
            dkb_ps5_klog("[dkb-ps5][stack] reaper pthread_create failed; disabling DMEM stacks (fallback FMEM)\n");
        }
    }
    int ready = (g_reaper_state == 1);
    pthread_mutex_unlock(&g_reaper_init_mu);
    return ready;
}

static int ps5_dmem_stack_alloc(size_t requested_usable, void **va_out, int64_t *phys_out,
                                size_t *map_sz_out, size_t *usable_out, int *slot_out,
                                const char **fail_reason) {
    const size_t unit = (size_t)DKB_PS5_DIRECT_UNIT; /* 64 KiB guard + alignment */
    if (requested_usable == 0u || requested_usable > (SIZE_MAX - unit * 2u)) {
        if (fail_reason) *fail_reason = "bad_size";
        return 0;
    }
    size_t usable = (requested_usable + unit - 1u) & ~(unit - 1u);
    size_t map_sz = usable + unit;
    if (usable < requested_usable || map_sz <= usable || map_sz > (size_t)DKB_PS5_DSTACK_SLOT_STRIDE) {
        if (fail_reason) *fail_reason = "size_overflow";
        return 0;
    }

    int64_t dmem_limit = sceKernelGetDirectMemorySize();
    if (dmem_limit <= 0) {
        if (fail_reason) *fail_reason = "dmem_limit";
        return 0;
    }

    pthread_mutex_lock(&g_dstack_alloc_mu);
    if (!ps5_dstack_pool_init_locked()) {
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "va_pool";
        return 0;
    }

    int slot = -1;
    for (uint32_t w = 0; w < (DKB_PS5_DSTACK_MAX_SLOTS / 64u); ++w) {
        uint64_t free_bits = ~g_dstack_slot_used[w];
        if (free_bits != 0ULL) {
            uint32_t b = (uint32_t)__builtin_ctzll(free_bits);
            slot = (int)((w << 6) + b);
            break;
        }
    }
    if (slot < 0) {
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "va_slots_full";
        return 0;
    }

    /* Fail-closed, uncached 220 MiB DMEM floor check serialized
     * with allocation, followed by post-allocation fresh revalidation. */
    const uint64_t floor_b = (uint64_t)DKB_PS5_MEM_FLOOR_MB << 20;
    DkbPs5Arena arena;
    if (!dkb_mem_query_arena(&arena) || arena.dmem_free_bytes < floor_b + (uint64_t)map_sz) {
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "dmem_floor";
        return 0;
    }

    int64_t phys = 0;
    if (sceKernelAllocateDirectMemory(0, dmem_limit, map_sz, unit,
                                      PS5_KERNEL_DIRECT_TYPE_CPU, &phys) != 0) {
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "dmem_alloc";
        return 0;
    }
    DkbPs5Arena post_arena;
    if (!dkb_mem_query_arena(&post_arena) || post_arena.dmem_free_bytes < floor_b) {
        if (sceKernelReleaseDirectMemory(phys, map_sz) != 0) {
            __atomic_add_fetch(&g_dstack_release_failed, 1ULL, __ATOMIC_RELAXED);
            __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
        }
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "dmem_floor_post";
        return 0;
    }

    uint64_t slot_base = g_dstack_va_base + (uint64_t)(uint32_t)slot * (uint64_t)DKB_PS5_DSTACK_SLOT_STRIDE;
    void *va = (void *)(uintptr_t)slot_base;
    int32_t mrc = sceKernelMapDirectMemory(
        &va, map_sz,
        PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE,
        PS5_KERNEL_MAP_FIXED, phys, unit
    );
    if (mrc != 0) {
        if (sceKernelReleaseDirectMemory(phys, map_sz) != 0) {
            __atomic_add_fetch(&g_dstack_release_failed, 1ULL, __ATOMIC_RELAXED);
            __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
        }
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "dmem_map";
        return 0;
    }
    if (va == NULL) {
        /* Unexpected rc==0 with NULL VA: never release physical backing without unmap proof. */
        __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "dmem_map_null";
        return 0;
    }

    /* Require exact slot placement in [2^39, 2^40). */
    uint64_t va_u = (uint64_t)(uintptr_t)va;
    if (va_u != slot_base ||
        (va_u & ((uint64_t)unit - 1ULL)) != 0ULL ||
        va_u < DKB_PS5_GUEST_VA_LIMIT ||
        va_u + (uint64_t)map_sz <= va_u ||
        va_u + (uint64_t)map_sz > DKB_PS5_HOST_VA_LIMIT) {
        static int logged_va = 0;
        if (__atomic_exchange_n(&logged_va, 1, __ATOMIC_RELAXED) == 0) {
            char msg[160];
            (void)snprintf(msg, sizeof(msg),
                           "[dkb-ps5][stack] rejected DMEM stack VA=0x%llx (expected 0x%llx) map_sz=%zu; fallback FMEM\n",
                           (unsigned long long)va_u, (unsigned long long)slot_base, map_sz);
            dkb_ps5_klog(msg);
        }
        ps5_dmem_stack_free_locked(va, phys, map_sz, (va_u == slot_base) ? slot : -1, 0);
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "va_mismatch";
        return 0;
    }

    /* Mark slot used before guard protection so rollback cleanly restores/retires it. */
    g_dstack_slot_used[(uint32_t)slot >> 6] |= (1ULL << ((uint32_t)slot & 63u));

    /* Mandatory 64 KiB guard page at the bottom of the mapping. */
    if (sceKernelMprotect(va, unit, 0) != 0) {
        static int logged_guard = 0;
        if (__atomic_exchange_n(&logged_guard, 1, __ATOMIC_RELAXED) == 0) {
            dkb_ps5_klog("[dkb-ps5][stack] guard sceKernelMprotect(64 KiB, NONE) failed; fallback FMEM\n");
        }
        ps5_dmem_stack_free_locked(va, phys, map_sz, slot, 0);
        pthread_mutex_unlock(&g_dstack_alloc_mu);
        if (fail_reason) *fail_reason = "guard_mprotect";
        return 0;
    }

    pthread_mutex_unlock(&g_dstack_alloc_mu);
    *va_out = va;
    *phys_out = phys;
    *map_sz_out = map_sz;
    *usable_out = usable;
    *slot_out = slot;
    return 1;
}

static void ps5_dmem_stack_record_live(void *va, size_t map_sz, size_t usable_sz) {
    uint64_t va_u = (uint64_t)(uintptr_t)va;
    uint64_t va_end = va_u + (uint64_t)map_sz;
    __atomic_add_fetch(&g_dstack_alloc_ok, 1ULL, __ATOMIC_RELAXED);
    uint64_t live = __atomic_add_fetch(&g_dstack_live, 1ULL, __ATOMIC_RELAXED);
    __atomic_add_fetch(&g_dstack_live_bytes, (uint64_t)map_sz, __ATOMIC_RELAXED);

    uint64_t cur_peak = __atomic_load_n(&g_dstack_peak, __ATOMIC_RELAXED);
    while (live > cur_peak &&
           !__atomic_compare_exchange_n(&g_dstack_peak, &cur_peak, live, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
    }
    uint64_t cur_min = __atomic_load_n(&g_dstack_va_min, __ATOMIC_RELAXED);
    while ((cur_min == 0ULL || va_u < cur_min) &&
           !__atomic_compare_exchange_n(&g_dstack_va_min, &cur_min, va_u, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
    }
    uint64_t cur_max = __atomic_load_n(&g_dstack_va_max, __ATOMIC_RELAXED);
    while (va_end > cur_max &&
           !__atomic_compare_exchange_n(&g_dstack_va_max, &cur_max, va_end, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
    }

    static int logged_first = 0;
    if (__atomic_exchange_n(&logged_first, 1, __ATOMIC_RELAXED) == 0) {
        char msg[192];
        (void)snprintf(msg, sizeof(msg),
                       "[dkb-ps5][stack] first DMEM thread stack: va=0x%llx..0x%llx usable=%zuKiB (guard=64KiB)\n",
                       (unsigned long long)va_u, (unsigned long long)va_end, usable_sz >> 10);
        dkb_ps5_klog(msg);
    }
}

uint32_t plat_thread_id(void) {
    if (!tl_tid) {
        tl_tid = __atomic_fetch_add(&g_next_tid, 1u, __ATOMIC_RELAXED);
        if (!tl_tid) {
            tl_tid = __atomic_fetch_add(&g_next_tid, 1u, __ATOMIC_RELAXED);
        }
    }
    return tl_tid;
}

size_t dkb_ps5_stack_cap_for_name(const char *name, size_t requested) {
    int is_guest = 0;
    if (name && (strncmp(name, "guest", 5) == 0 ||
                 strncmp(name, "core", 4) == 0 ||
                 strcmp(name, "main") == 0)) {
        is_guest = 1;
    }
    size_t cap = is_guest ? (size_t)DKB_PS5_GUEST_STACK_B : (size_t)DKB_PS5_HOST_STACK_B;
    size_t st = (requested > 0u) ? requested : cap;
    if (st > cap) {
        st = cap;
    }
    if (st < (size_t)DKB_PS5_MIN_STACK_B) {
        st = (size_t)DKB_PS5_MIN_STACK_B;
    }
    return st;
}

static void ps5_apply_tier2_thread_policy(const char *name) {
    if (!name || !name[0]) {
        return;
    }
    if (!__atomic_load_n(&g_ccx_pin_enabled, __ATOMIC_ACQUIRE)) {
        return;
    }
    ps5_probe_topology_once();
    uint64_t replay_mask = g_ccx_replay_mask;
    uint64_t bg_mask = g_ccx_bg_mask;

    /* Present & FSR3 frame-gen pacing: keep highest priority so flips never miss vblank. */
    if (strcmp(name, "vk fg display") == 0 || strcmp(name, "vk present") == 0) {
        plat_thread_priority(PLAT_PRIO_HIGHEST);
        return;
    }
    /* Vulkan parallel replay + recorder + completion: pin to the 4-core L3 CCX so slice
     * recording, ring buffer head/tail, and RADV descriptor writes share one 16 MiB L3. */
    if (strcmp(name, "replay slices") == 0 ||
        strcmp(name, "vk replay") == 0 ||
        strcmp(name, "vk completion") == 0) {
        if (replay_mask != 0ULL) {
            (void)scePthreadSetaffinity(pthread_self(), replay_mask);
        }
        plat_thread_priority(PLAT_PRIO_ABOVE_NORMAL);
        return;
    }
    if (strcmp(name, "vk recorder") == 0) {
        if (replay_mask != 0ULL) {
            (void)scePthreadSetaffinity(pthread_self(), replay_mask);
        }
        return;
    }
    /* Background compile / ASTC / trim / movie workers: keep off the replay L3 CCX. */
    if (strcmp(name, "pipe prewarm") == 0 ||
        strcmp(name, "lib prebuild") == 0 ||
        strcmp(name, "pipe autosave") == 0) {
        if (bg_mask != 0ULL) {
            (void)scePthreadSetaffinity(pthread_self(), bg_mask);
        }
        plat_thread_priority(PLAT_PRIO_BELOW_NORMAL);
        return;
    }
    if (strcmp(name, "pipe worker") == 0 ||
        strcmp(name, "astc") == 0 ||
        strcmp(name, "dkb mem trim") == 0 ||
        strcmp(name, "vk headroom") == 0 ||
        strcmp(name, "movie") == 0) {
        if (bg_mask != 0ULL) {
            (void)scePthreadSetaffinity(pthread_self(), bg_mask);
        }
    }
}

static int ps5_dmem_maybe_enqueue_locked(PlatThread *t) {
    if (t->done && t->detached && !t->queued) {
        t->queued = 1;
        return 1;
    }
    return 0;
}

static void ps5_thread_cleanup(void *p) {
    PlatThread *t = (PlatThread *)p;

    int has_dmem = (t->stack_va != NULL);
    int det = 0;
    int do_reap = 0;

    pthread_mutex_lock(&t->mu);
    t->done = 1;
    det = t->detached;
    if (has_dmem) {
        do_reap = ps5_dmem_maybe_enqueue_locked(t);
    }
    pthread_cond_broadcast(&t->cv);
    pthread_mutex_unlock(&t->mu);

    if (has_dmem) {
        /* Never free(t) or unmap stack_va from inside the dying thread; hand off to reaper once. */
        if (do_reap) {
            ps5_reaper_enqueue(t);
        }
        return;
    }

    if (det) {
        pthread_mutex_destroy(&t->mu);
        pthread_cond_destroy(&t->cv);
        free(t);
    }
}

static void *ps5_thread_entry(void *p) {
    PlatThread *t = (PlatThread *)p;
    (void)plat_thread_id();
    if (t->name[0]) {
        (void)pthread_set_name_np(pthread_self(), t->name);
        ps5_apply_tier2_thread_policy(t->name);
    }
    /* Cleanup handler guarantees done=1, and reaper handoff even on
     * pthread_exit() or deferred cancellation. */
    pthread_cleanup_push(ps5_thread_cleanup, t);
    t->fn(t->arg);
    pthread_cleanup_pop(1);
    return NULL;
}

PlatThread *plat_thread_new_ex(PlatThreadFn fn, void *arg, const char *name, size_t stack) {
    if (!fn) {
        return NULL;
    }
    dkb_ps5_init_platform();
    PlatThread *t = (PlatThread *)calloc(1, sizeof(*t));
    if (!t) {
        return NULL;
    }
    t->fn = fn;
    t->arg = arg;
    t->stack_slot = -1;
    if (name && name[0]) {
        snprintf(t->name, sizeof(t->name), "%s", name);
    }
    if (pthread_mutex_init(&t->mu, NULL) != 0) {
        free(t);
        return NULL;
    }
    if (pthread_cond_init(&t->cv, NULL) != 0) {
        pthread_mutex_destroy(&t->mu);
        free(t);
        return NULL;
    }

    size_t st = dkb_ps5_stack_cap_for_name(name, stack);
    int rc = -1;

    /* DMEM stack path with dedicated attr (never reused for FMEM fallback). */
    if (__atomic_load_n(&g_dmem_stacks_enabled, __ATOMIC_ACQUIRE)) {
        if (!ps5_ensure_stack_reaper()) {
            ps5_dstack_note_fallback("reaper_init");
        } else {
            void *va = NULL;
            int64_t phys = 0;
            size_t map_sz = 0;
            size_t usable_sz = 0;
            int slot = -1;
            const char *fail_reason = NULL;
            if (ps5_dmem_stack_alloc(st, &va, &phys, &map_sz, &usable_sz, &slot, &fail_reason)) {
                pthread_attr_t attr_dmem;
                int attr_ok = (pthread_attr_init(&attr_dmem) == 0);
                if (attr_ok) {
                    if (pthread_attr_setguardsize(&attr_dmem, 0u) == 0 &&
                        pthread_attr_setstack(&attr_dmem, (char *)va + (size_t)DKB_PS5_DIRECT_UNIT, usable_sz) == 0) {
                        /* Publish immutable DMEM stack fields before pthread_create starts the thread. */
                        t->stack_slot = slot;
                        t->stack_va = va;
                        t->stack_phys = phys;
                        t->stack_map_sz = map_sz;
                        rc = pthread_create(&t->pt, &attr_dmem, ps5_thread_entry, t);
                    }
                    (void)pthread_attr_destroy(&attr_dmem);
                }
                if (rc == 0) {
                    ps5_dmem_stack_record_live(va, map_sz, usable_sz);
                } else {
                    t->stack_slot = -1;
                    t->stack_va = NULL;
                    t->stack_phys = 0;
                    t->stack_map_sz = 0;
                    ps5_dmem_stack_free_raw(va, phys, map_sz, slot, 0);
                    ps5_dstack_note_fallback("pthread_create");
                }
            } else {
                ps5_dstack_note_fallback(fail_reason);
            }
        }
    }

    /* Fresh FMEM pthread_attr_t path (default when disabled, or clean fallback after DMEM failure). */
    if (rc != 0) {
        pthread_attr_t attr;
        if (pthread_attr_init(&attr) == 0) {
            if (pthread_attr_setstacksize(&attr, st) == 0) {
                rc = pthread_create(&t->pt, &attr, ps5_thread_entry, t);
            }
            if (rc != 0 && st > (512u << 10)) {
                size_t reduced = (512u << 10);
                if (pthread_attr_setstacksize(&attr, reduced) == 0) {
                    rc = pthread_create(&t->pt, &attr, ps5_thread_entry, t);
                }
            }
            (void)pthread_attr_destroy(&attr);
        }
    }

    if (rc != 0) {
        pthread_mutex_destroy(&t->mu);
        pthread_cond_destroy(&t->cv);
        free(t);
        return NULL;
    }
    if (t->name[0]) {
        (void)pthread_set_name_np(t->pt, t->name);
    }
    return t;
}

PlatThread *plat_thread_new(PlatThreadFn fn, void *arg, const char *name) {
    return plat_thread_new_ex(fn, arg, name, 0);
}

int plat_thread_spawn(PlatThreadFn fn, void *arg, const char *name, size_t stack) {
    PlatThread *t = plat_thread_new_ex(fn, arg, name, stack);
    if (!t) {
        return 0;
    }
    plat_thread_detach(t);
    return 1;
}

static int ps5_thread_join_internal(PlatThread *t) {
    if (!t) {
        return 1;
    }
    int jrc = pthread_join(t->pt, NULL);
    if (jrc != 0) {
        __atomic_add_fetch(&g_dstack_join_failed, 1ULL, __ATOMIC_RELAXED);
        if (t->stack_va != NULL) {
            __atomic_add_fetch(&g_dstack_retained_bytes, (uint64_t)t->stack_map_sz, __ATOMIC_RELAXED);
        }
        static int logged_join = 0;
        if (__atomic_exchange_n(&logged_join, 1, __ATOMIC_RELAXED) == 0) {
            char msg[128];
            (void)snprintf(msg, sizeof(msg), "[dkb-ps5][stack] pthread_join failed rc=%d; retaining thread/stack safely\n", jrc);
            dkb_ps5_klog(msg);
        }
        return 0;
    }
    if (t->stack_va != NULL) {
        ps5_dmem_stack_free_raw(t->stack_va, t->stack_phys, t->stack_map_sz, t->stack_slot, 1);
        __atomic_add_fetch(&g_dstack_joined, 1ULL, __ATOMIC_RELAXED);
    }
    pthread_mutex_destroy(&t->mu);
    pthread_cond_destroy(&t->cv);
    free(t);
    return 1;
}

void plat_thread_join(PlatThread *t) {
    (void)ps5_thread_join_internal(t);
}

int plat_thread_join_ns(PlatThread *t, uint64_t ns) {
    if (!t) {
        return 1;
    }
    struct timespec ts;
    int clk_ok = (clock_gettime(CLOCK_REALTIME, &ts) == 0);
    if (clk_ok) {
        uint64_t nsec = (uint64_t)ts.tv_nsec + (ns % 1000000000ULL);
        ts.tv_sec += (time_t)(ns / 1000000000ULL + nsec / 1000000000ULL);
        ts.tv_nsec = (long)(nsec % 1000000000ULL);
    }

    pthread_mutex_lock(&t->mu);
    while (!t->done) {
        if (!clk_ok) {
            break;
        }
        if (pthread_cond_timedwait(&t->cv, &t->mu, &ts) == ETIMEDOUT) {
            break;
        }
    }
    int ok = t->done;
    pthread_mutex_unlock(&t->mu);
    if (ok) {
        /* Thread body already completed; never return 0 (timeout)
         * into while (!plat_thread_join_ns(...)) loops if pthread_join permanently fails. */
        (void)ps5_thread_join_internal(t);
        return 1;
    }
    return 0;
}

void plat_thread_detach(PlatThread *t) {
    if (!t) {
        return;
    }
    if (t->stack_va != NULL) {
        /* Never pthread_detach a DMEM-stack thread; transfer to reaper once done && detached. */
        int do_reap = 0;
        pthread_mutex_lock(&t->mu);
        t->detached = 1;
        do_reap = ps5_dmem_maybe_enqueue_locked(t);
        pthread_mutex_unlock(&t->mu);
        if (do_reap) {
            ps5_reaper_enqueue(t);
        }
        return;
    }
    (void)pthread_detach(t->pt);
    pthread_mutex_lock(&t->mu);
    t->detached = 1;
    int done = t->done;
    pthread_mutex_unlock(&t->mu);
    if (done) {
        pthread_mutex_destroy(&t->mu);
        pthread_cond_destroy(&t->cv);
        free(t);
    }
}

uint64_t plat_thread_affinity(PlatThread *t, uint64_t mask) {
    pthread_t pt = t ? t->pt : pthread_self();
    uint64_t prev = 0;
    if (scePthreadGetaffinity(pt, &prev) != 0) {
        return 0;
    }
    if (mask != 0 && scePthreadSetaffinity(pt, mask) != 0) {
        return 0;
    }
    return prev;
}

uint32_t plat_cpu_count(void) {
    ps5_probe_topology_once();
    return g_cpu_usable ? g_cpu_usable : 13u;
}

uint32_t plat_cpu_usable(void) {
    ps5_probe_topology_once();
    return g_cpu_usable ? g_cpu_usable : 13u;
}

uint64_t plat_thread_cpu_ns(uint32_t tid) {
    if (tid == plat_thread_id()) {
        return plat_self_cpu_ns();
    }
    return 0;
}

int plat_cpu_cores(uint64_t *all, uint64_t *first) {
    ps5_probe_topology_once();
    if (all) *all = g_cpu_all;
    if (first) *first = g_cpu_first;
    return g_phys_core_count;
}

int plat_process_affinity(uint64_t mask) {
    if (!mask) {
        return 0;
    }
    return (scePthreadSetaffinity(pthread_self(), mask) == 0) ? 1 : 0;
}

static int ps5_map_priority(int prio) {
    ps5_probe_topology_once();
    int off = 0;
    if (prio <= PLAT_PRIO_IDLE) off = 60;
    else if (prio <= PLAT_PRIO_LOWEST) off = 30;
    else if (prio == PLAT_PRIO_BELOW_NORMAL) off = 15;
    else if (prio == PLAT_PRIO_NORMAL) off = 0;
    else if (prio == PLAT_PRIO_ABOVE_NORMAL) off = -15;
    else if (prio == PLAT_PRIO_HIGHEST) off = -30;
    else off = -60;

    int p = g_base_prio + off;
    if (p < 256) p = 256;
    if (p > 767) p = 767;
    return p;
}

void plat_thread_priority(int prio) {
    (void)scePthreadSetprio(pthread_self(), ps5_map_priority(prio));
}

void plat_thread_set_priority(PlatThread *t, int prio) {
    (void)scePthreadSetprio(t ? t->pt : pthread_self(), ps5_map_priority(prio));
}

int plat_thread_priority_get(void) {
    ps5_probe_topology_once();
    int cur = g_base_prio;
    if (scePthreadGetprio(pthread_self(), &cur) != 0) {
        return PLAT_PRIO_NORMAL;
    }
    int diff = cur - g_base_prio;
    if (diff >= 50) return PLAT_PRIO_IDLE;
    if (diff >= 25) return PLAT_PRIO_LOWEST;
    if (diff >= 10) return PLAT_PRIO_BELOW_NORMAL;
    if (diff > -10) return PLAT_PRIO_NORMAL;
    if (diff > -25) return PLAT_PRIO_ABOVE_NORMAL;
    if (diff > -50) return PLAT_PRIO_HIGHEST;
    return PLAT_PRIO_TIME_CRITICAL;
}

void plat_yield(void) {
    sched_yield();
}

/* ---- Thread interruption (FreeBSD/PS5 ucontext_t mc_rip / mc_rsp + async_preempt safe toggle) ---- */
enum { DKB_INTR_IDLE = 0, DKB_INTR_REQ = 1, DKB_INTR_STOPPED = 2, DKB_INTR_GO = 3 };
#define DKB_INTR_WAIT_NS 200000ULL

struct PlatIntr {
    pthread_t pt;
    volatile int32_t state;
    uint64_t rip;
    uint64_t rsp;
    uint64_t to;
};

static _Thread_local PlatIntr *tl_intr_me = NULL;
static volatile int32_t g_intr_sig_installed = 0;

static void ps5_intr_handler(int sig, siginfo_t *si, void *uctx) {
    (void)sig;
    (void)si;
    PlatIntr *t = tl_intr_me;
    ucontext_t *uc = (ucontext_t *)uctx;
    if (!t || !uc) {
        return;
    }
    t->rip = (uint64_t)uc->uc_mcontext.mc_rip;
    t->rsp = (uint64_t)uc->uc_mcontext.mc_rsp;
    int32_t req = DKB_INTR_REQ;
    if (!__atomic_compare_exchange_n(&t->state, &req, DKB_INTR_STOPPED, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return;
    }
    while (__atomic_load_n(&t->state, __ATOMIC_ACQUIRE) != DKB_INTR_GO) {
        plat_pause();
    }
    if (t->to != 0) {
        uc->uc_mcontext.mc_rip = (__register_t)t->to;
    }
    __atomic_store_n(&t->state, DKB_INTR_IDLE, __ATOMIC_RELEASE);
}

static int ps5_install_intr_signal(void) {
    if (__atomic_load_n(&g_intr_sig_installed, __ATOMIC_ACQUIRE) == 2) {
        return 1;
    }
    int32_t exp = 0;
    if (__atomic_compare_exchange_n(&g_intr_sig_installed, &exp, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_sigaction = ps5_intr_handler;
        sa.sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK;
        sigemptyset(&sa.sa_mask);
        int ok = (sigaction(SIGUSR2, &sa, NULL) == 0) ? 2 : -1;
        __atomic_store_n(&g_intr_sig_installed, ok, __ATOMIC_RELEASE);
    } else {
        while (__atomic_load_n(&g_intr_sig_installed, __ATOMIC_ACQUIRE) == 1) {
            plat_pause();
        }
    }
    return __atomic_load_n(&g_intr_sig_installed, __ATOMIC_ACQUIRE) == 2;
}

PlatIntr *plat_intr_self(void) {
    dkb_ps5_init_platform();
    (void)ps5_install_intr_signal();
    PlatIntr *t = (PlatIntr *)calloc(1, sizeof(*t));
    if (!t) {
        return NULL;
    }
    t->pt = pthread_self();
    tl_intr_me = t;
    return t;
}

void plat_intr_free(PlatIntr *t) {
    if (!t) {
        return;
    }
    if (tl_intr_me == t) {
        tl_intr_me = NULL;
    }
    free(t);
}

int plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp) {
    if (!t || !__atomic_load_n(&g_async_preempt, __ATOMIC_ACQUIRE)) {
        if (rip) *rip = 0;
        if (rsp) *rsp = 0;
        return 0;
    }
    if (__atomic_load_n(&g_intr_sig_installed, __ATOMIC_ACQUIRE) != 2) {
        return 0;
    }
    int32_t idle = DKB_INTR_IDLE;
    if (!__atomic_compare_exchange_n(&t->state, &idle, DKB_INTR_REQ, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return 0;
    }
    if (pthread_kill(t->pt, SIGUSR2) != 0) {
        __atomic_store_n(&t->state, DKB_INTR_IDLE, __ATOMIC_RELEASE);
        return 0;
    }
    uint64_t end = plat_now_ns() + DKB_INTR_WAIT_NS;
    while (__atomic_load_n(&t->state, __ATOMIC_ACQUIRE) != DKB_INTR_STOPPED) {
        if (plat_now_ns() < end) {
            plat_pause();
            continue;
        }
        int32_t req = DKB_INTR_REQ;
        if (__atomic_compare_exchange_n(&t->state, &req, DKB_INTR_IDLE, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            return 0;
        }
    }
    if (rip) *rip = t->rip;
    if (rsp) *rsp = t->rsp;
    return 1;
}

int plat_intr_resume(PlatIntr *t, uint64_t to) {
    if (!t) {
        return 0;
    }
    if (__atomic_load_n(&t->state, __ATOMIC_ACQUIRE) != DKB_INTR_STOPPED) {
        return 0;
    }
    t->to = to;
    __atomic_store_n(&t->state, DKB_INTR_GO, __ATOMIC_RELEASE);
    return 1;
}

/* ---- Fibers (x86_64 SysV ABI callee-saved context switch + DMEM-backed guard-paged stacks) ---- */
struct PlatFiber {
    void *sp;
    void *stack_base;
    size_t stack_size;
    int64_t dmem_off;
    int is_self;
};

void dkb_ps5_fiber_swap(void **save, void *load);
void dkb_ps5_fiber_entry(void);
__asm__(".text\n"
        ".globl dkb_ps5_fiber_swap\n"
        ".type dkb_ps5_fiber_swap, @function\n"
        ".p2align 4\n"
        "dkb_ps5_fiber_swap:\n"
        "    .cfi_startproc\n"
        "    pushq %rbp\n"
        "    pushq %rbx\n"
        "    pushq %r12\n"
        "    pushq %r13\n"
        "    pushq %r14\n"
        "    pushq %r15\n"
        "    subq $16, %rsp\n"
        "    stmxcsr 8(%rsp)\n"
        "    fnstcw (%rsp)\n"
        "    movq %rsp, (%rdi)\n"
        "    movq %rsi, %rsp\n"
        "    fldcw (%rsp)\n"
        "    ldmxcsr 8(%rsp)\n"
        "    addq $16, %rsp\n"
        "    popq %r15\n"
        "    popq %r14\n"
        "    popq %r13\n"
        "    popq %r12\n"
        "    popq %rbx\n"
        "    popq %rbp\n"
        "    ret\n"
        "    .cfi_endproc\n"
        ".size dkb_ps5_fiber_swap, .-dkb_ps5_fiber_swap\n"
        ".globl dkb_ps5_fiber_entry\n"
        ".type dkb_ps5_fiber_entry, @function\n"
        ".p2align 4\n"
        "dkb_ps5_fiber_entry:\n"
        "    movq %r13, %rdi\n"
        "    callq *%r12\n"
        "    ud2\n"
        ".size dkb_ps5_fiber_entry, .-dkb_ps5_fiber_entry\n");

static _Thread_local PlatFiber *tl_fiber_cur = NULL;
static _Thread_local PlatFiber tl_fiber_own;

PlatFiber *plat_fiber_self(void) {
    memset(&tl_fiber_own, 0, sizeof(tl_fiber_own));
    tl_fiber_own.dmem_off = -1;
    tl_fiber_own.is_self = 1;
    tl_fiber_cur = &tl_fiber_own;
    return &tl_fiber_own;
}

void plat_fiber_unself(void) {
    tl_fiber_cur = NULL;
}

PlatFiber *plat_fiber_new(size_t stack, void (*fn)(void *arg), void *arg) {
    if (!fn) {
        return NULL;
    }
    PlatFiber *f = (PlatFiber *)calloc(1, sizeof(*f));
    if (!f) {
        return NULL;
    }
    f->dmem_off = -1;

    size_t sz = stack ? stack : (1u << 20);
    if (sz > (size_t)DKB_PS5_GUEST_STACK_B) {
        sz = (size_t)DKB_PS5_GUEST_STACK_B;
    }
    if (sz < (size_t)DKB_PS5_MIN_STACK_B) {
        sz = (size_t)DKB_PS5_MIN_STACK_B;
    }
    sz = (sz + (size_t)DKB_PS5_DIRECT_UNIT - 1u) & ~((size_t)DKB_PS5_DIRECT_UNIT - 1u);

    void *mem = NULL;
    int64_t dmem_limit = sceKernelGetDirectMemorySize();
    if (dmem_limit > 0) {
        int64_t phys = 0;
        if (sceKernelAllocateDirectMemory(0, dmem_limit, sz, (size_t)DKB_PS5_DIRECT_UNIT,
                                          PS5_KERNEL_DIRECT_TYPE_CPU, &phys) == 0) {
            void *va = NULL;
            if (sceKernelMapDirectMemory(&va, sz,
                                         PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE,
                                         0, phys, (size_t)DKB_PS5_DIRECT_UNIT) == 0 && va != NULL) {
                mem = va;
                f->dmem_off = phys;
                /* Protect the lowest 16 KiB hardware page as an overflow guard. */
                (void)sceKernelMprotect(mem, (size_t)DKB_PS5_PAGE_SIZE, 0);
            } else {
                (void)sceKernelReleaseDirectMemory(phys, sz);
            }
        }
    }

    if (!mem) {
        if (posix_memalign(&mem, (size_t)DKB_PS5_PAGE_SIZE, sz) != 0 || !mem) {
            free(f);
            return NULL;
        }
    }

    f->stack_base = mem;
    f->stack_size = sz;

    uint64_t *top = (uint64_t *)(((uintptr_t)mem + sz) & ~(uintptr_t)15u);
    uint64_t *sp = top - 10;
    sp[0] = 0x037fULL; /* x87 control word default */
    sp[1] = 0x1f80ULL; /* MXCSR default */
    sp[2] = 0;         /* r15 */
    sp[3] = 0;         /* r14 */
    sp[4] = (uint64_t)(uintptr_t)arg; /* r13 */
    sp[5] = (uint64_t)(uintptr_t)fn;  /* r12 */
    sp[6] = 0;         /* rbx */
    sp[7] = 0;         /* rbp */
    sp[8] = (uint64_t)(uintptr_t)&dkb_ps5_fiber_entry;
    sp[9] = 0;
    f->sp = sp;
    return f;
}

void plat_fiber_switch(PlatFiber *to) {
    PlatFiber *from = tl_fiber_cur;
    if (!from || !to || from == to) {
        return;
    }
    tl_fiber_cur = to;
    dkb_ps5_fiber_swap(&from->sp, to->sp);
}

void plat_fiber_free(PlatFiber *f) {
    if (!f || f->is_self) {
        return;
    }
    if (f->stack_base) {
        if (f->dmem_off >= 0) {
            (void)sceKernelMunmap(f->stack_base, f->stack_size);
            (void)sceKernelReleaseDirectMemory(f->dmem_off, f->stack_size);
        } else {
            free(f->stack_base);
        }
    }
    free(f);
}

/* ---- Time & sleep ---- */
uint64_t plat_now_ns(void) {
    ps5_init_tsc_once();
    return plat_scaled(g_tsc_scale, sceKernelReadTsc());
}

uint64_t plat_counter(void) {
    return sceKernelReadTsc();
}

uint64_t plat_counter_hz(void) {
    ps5_init_tsc_once();
    return g_tsc_hz;
}

void plat_timer_1ms(void) {}

const char *plat_console_hide(void) {
    return NULL;
}

static void ps5_usleep_chunked(uint64_t ns) {
    if (ns == 0) {
        return;
    }
    if (ns > 60000000000ULL) {
        ns = 60000000000ULL;
    }
    uint64_t us = (ns + 999ULL) / 1000ULL;
    while (us > 1000000ULL) {
        (void)sceKernelUsleep(1000000u);
        us -= 1000000ULL;
    }
    if (us > 0) {
        (void)sceKernelUsleep((uint32_t)us);
    }
}

void plat_sleep_ns(uint64_t ns) {
    if (ns == 0) {
        return;
    }
    if (ns > 60000000000ULL) {
        ns = 60000000000ULL;
    }
    uint64_t deadline = plat_now_ns() + ns;
    for (;;) {
        uint64_t now = plat_now_ns();
        if (now >= deadline) {
            return;
        }
        uint64_t rem = deadline - now;
        if (rem <= 200000ULL) {
            break;
        }
        uint64_t us = (rem - 120000ULL) / 1000ULL;
        if (us > 1000000ULL) {
            us = 1000000ULL;
        }
        if (us > 0) {
            (void)sceKernelUsleep((uint32_t)us);
        }
    }
    while (plat_now_ns() < deadline) {
        plat_pause();
    }
}

void plat_wait_ns(uint64_t ns) {
    ps5_usleep_chunked(ns);
}

void plat_sleep_ms(uint32_t ms) {
    ps5_usleep_chunked((uint64_t)ms * 1000000ULL);
}

/* ---- Locks & condition variables (_umtx_op single-word RW lock & seq/waiter condvar) ---- */
_Static_assert(sizeof(PlatMutex) >= sizeof(uint32_t), "PlatMutex must hold a 32-bit lock word");
_Static_assert(sizeof(PlatCond) >= 2u * sizeof(uint32_t), "PlatCond must hold seq + waiter count");

#define DKB_LK_WAIT(addr, val) \
    ((void)_umtx_op((void *)(uintptr_t)(addr), UMTX_OP_WAIT_UINT_PRIVATE, (val), NULL, NULL))
#define DKB_LK_WAKE(addr, n) \
    ((void)_umtx_op((void *)(uintptr_t)(addr), UMTX_OP_WAKE_PRIVATE, (n), NULL, NULL))
#define DKB_LK_PAUSE() plat_pause()
#include "dkb_lock_ps5.h"

static inline dkb_u32_v *mtx_word(PlatMutex *m) {
    return (dkb_u32_v *)&m->p;
}

static inline dkb_u32_v *cv_seq(PlatCond *c) {
    return (dkb_u32_v *)&c->p;
}

static inline dkb_u32_v *cv_waiters(PlatCond *c) {
    return ((dkb_u32_v *)&c->p) + 1;
}

void plat_mutex_init(PlatMutex *m) {
    m->p = NULL;
    __atomic_store_n(mtx_word(m), 0u, __ATOMIC_RELAXED);
}

int plat_mutex_trylock(PlatMutex *m) {
    return dkb_lk_trylock(mtx_word(m));
}

void plat_mutex_lock(PlatMutex *m) {
    dkb_lk_lock(mtx_word(m), __atomic_load_n(&g_lock_wake_one, __ATOMIC_RELAXED));
}

void plat_mutex_unlock(PlatMutex *m) {
    dkb_lk_unlock(mtx_word(m), __atomic_load_n(&g_lock_wake_one, __ATOMIC_RELAXED));
}

int plat_mutex_trylock_shared(PlatMutex *m) {
    return dkb_lk_trylock_shared(mtx_word(m));
}

void plat_mutex_lock_shared(PlatMutex *m) {
    dkb_lk_lock_shared(mtx_word(m), __atomic_load_n(&g_lock_wake_one, __ATOMIC_RELAXED));
}

void plat_mutex_unlock_shared(PlatMutex *m) {
    dkb_lk_unlock_shared(mtx_word(m), __atomic_load_n(&g_lock_wake_one, __ATOMIC_RELAXED));
}

void plat_cond_init(PlatCond *c) {
    c->p = NULL;
    __atomic_store_n(cv_seq(c), 0u, __ATOMIC_RELAXED);
    __atomic_store_n(cv_waiters(c), 0u, __ATOMIC_RELAXED);
}

void plat_cond_wait(PlatCond *c, PlatMutex *m) {
    uint32_t seq = __atomic_load_n(cv_seq(c), __ATOMIC_SEQ_CST);
    __atomic_add_fetch(cv_waiters(c), 1u, __ATOMIC_SEQ_CST);
    plat_mutex_unlock(m);
    (void)_umtx_op((void *)(uintptr_t)cv_seq(c), UMTX_OP_WAIT_UINT_PRIVATE, seq, NULL, NULL);
    __atomic_sub_fetch(cv_waiters(c), 1u, __ATOMIC_SEQ_CST);
    plat_mutex_lock(m);
}

int plat_cond_wait_ns(PlatCond *c, PlatMutex *m, uint64_t ns) {
    if (ns == 0) {
        plat_mutex_unlock(m);
        plat_mutex_lock(m);
        return 0;
    }
    const uint64_t max_ns = 31536000ULL * 1000000000ULL;
    if (ns > max_ns) {
        ns = max_ns;
    }
    uint32_t seq = __atomic_load_n(cv_seq(c), __ATOMIC_SEQ_CST);
    struct timespec rel = {
        .tv_sec = (time_t)(ns / 1000000000ULL),
        .tv_nsec = (long)(ns % 1000000000ULL),
    };
    __atomic_add_fetch(cv_waiters(c), 1u, __ATOMIC_SEQ_CST);
    plat_mutex_unlock(m);
    errno = 0;
    int rc = _umtx_op((void *)(uintptr_t)cv_seq(c), UMTX_OP_WAIT_UINT_PRIVATE, seq,
                      (void *)(uintptr_t)sizeof(rel), &rel);
    int timed_out = (rc == ETIMEDOUT || (rc < 0 && errno == ETIMEDOUT));
    __atomic_sub_fetch(cv_waiters(c), 1u, __ATOMIC_SEQ_CST);
    plat_mutex_lock(m);
    return timed_out ? 0 : 1;
}

void plat_cond_signal(PlatCond *c) {
    __atomic_add_fetch(cv_seq(c), 1u, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(cv_waiters(c), __ATOMIC_SEQ_CST) != 0u) {
        (void)_umtx_op((void *)(uintptr_t)cv_seq(c), UMTX_OP_WAKE_PRIVATE, 1, NULL, NULL);
    }
}

void plat_cond_broadcast(PlatCond *c) {
    __atomic_add_fetch(cv_seq(c), 1u, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(cv_waiters(c), __ATOMIC_SEQ_CST) != 0u) {
        (void)_umtx_op((void *)(uintptr_t)cv_seq(c), UMTX_OP_WAKE_PRIVATE, INT_MAX, NULL, NULL);
    }
}

/* ---- Process & wall clocks ---- */
_Noreturn void plat_exit(int code) {
    char msg[64];
    snprintf(msg, sizeof(msg), "[dkb-ps5] plat_exit(code=%d)\n", code);
    dkb_ps5_klog_signal_safe(msg);
    fflush(stdout);
    fflush(stderr);
    if (code == 0) {
        /* Clean exit through the PS5 shell so returning to Home never triggers CE-108255-1. */
        (void)sceSystemServiceLoadExec("exit", NULL);
    }
    _exit(code);
}

_Noreturn void plat_reexec(void) {
    dkb_ps5_klog("[dkb-ps5] plat_reexec: relaunching /app0/eboot.bin\n");
    fflush(stdout);
    fflush(stderr);
    (void)sceSystemServiceLoadExec("/app0/eboot.bin", NULL);
    _exit(70);
}

int plat_setenv(const char *name, const char *value) {
    if (!name) {
        return 0;
    }
    return ((value ? setenv(name, value, 1) : unsetenv(name)) == 0) ? 1 : 0;
}

uint32_t plat_process_id(void) {
    return (uint32_t)getpid();
}

uint64_t plat_process_cpu_ns(void) {
#ifdef CLOCK_PROCESS_CPUTIME_ID
    struct timespec ts;
    if (sceKernelClockGettime(CLOCK_PROCESS_CPUTIME_ID, &ts) == 0) {
        return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
    }
#endif
    return 0;
}

uint64_t plat_self_cpu_ns(void) {
#ifdef CLOCK_THREAD_CPUTIME_ID
    struct timespec ts;
    if (sceKernelClockGettime(CLOCK_THREAD_CPUTIME_ID, &ts) == 0) {
        return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
    }
#endif
    return 0;
}

uint64_t plat_process_uptime_ns(void) {
    dkb_ps5_init_platform();
    uint64_t now = plat_now_ns();
    uint64_t start = __atomic_load_n(&g_start_ns, __ATOMIC_ACQUIRE);
    return (now >= start) ? (now - start) : 0ULL;
}

uint64_t plat_unix_time_ns(void) {
    struct timespec ts;
    if (sceKernelClockGettime(CLOCK_REALTIME, &ts) != 0) {
        clock_gettime(CLOCK_REALTIME, &ts);
    }
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

void plat_local_time(struct tm *out) {
    if (!out) {
        return;
    }
    time_t t = (time_t)(plat_unix_time_ns() / 1000000000ULL);
    (void)ps5_localtime_r(&t, out);
}

int plat_localtime(int64_t unix_s, struct tm *out) {
    if (!out || unix_s < 0 || unix_s > DKB_PLAT_TIME_MAX) {
        return 0;
    }
    time_t t = (time_t)unix_s;
    return ps5_localtime_r(&t, out) != NULL ? 1 : 0;
}

int plat_gmtime(int64_t unix_s, struct tm *out) {
    if (!out || unix_s < 0 || unix_s > DKB_PLAT_TIME_MAX) {
        return 0;
    }
    time_t t = (time_t)unix_s;
    return ps5_gmtime_r(&t, out) != NULL ? 1 : 0;
}

long plat_tz_west(void) {
    return 0L;
}

int plat_run_self(const char *env_name, const char *env_value, char *out, size_t cap, uint32_t timeout_ms) {
    (void)env_name;
    (void)env_value;
    (void)timeout_ms;
    if (out && cap > 0) {
        out[0] = '\0';
    }
    return -1;
}

int plat_random(void *out, size_t n) {
    if (!out || n == 0) {
        return 1;
    }
    ps5_arc4random_buf(out, n);
    return 1;
}

/* ---- Files & Host FS ---- */
static void normalize_path(const char *in, char *out, size_t cap) {
    if (!in || !out || cap == 0) {
        return;
    }
    size_t i = 0;
    for (; in[i] && i + 1 < cap; ++i) {
        out[i] = (in[i] == '\\') ? '/' : in[i];
    }
    out[i] = '\0';
}

static int write_all_fd(int fd, const void *data, size_t n) {
    const uint8_t *p = (const uint8_t *)data;
    while (n > 0) {
        ssize_t k = write(fd, p, n);
        if (k < 0 && errno == EINTR) {
            continue;
        }
        if (k <= 0) {
            return 0;
        }
        p += (size_t)k;
        n -= (size_t)k;
    }
    return 1;
}

int plat_file_exists(const char *path) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    return (stat(norm, &st) == 0 && !S_ISDIR(st.st_mode)) ? 1 : 0;
}

int plat_dir_exists(const char *path) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    return (stat(norm, &st) == 0 && S_ISDIR(st.st_mode)) ? 1 : 0;
}

int plat_full_path(const char *path, char *out, size_t cap) {
    if (!path || !out || cap == 0) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    if (norm[0] == '/') {
        int n = snprintf(out, cap, "%s", norm);
        return (n >= 0 && (size_t)n < cap) ? 1 : 0;
    }
    char cwd[PLAT_PATH_MAX];
    const char *base = ps5_getcwd(cwd, sizeof(cwd));
    if (!base || !*base) {
        base = dkb_ps5_data_root();
    }
    int n = snprintf(out, cap, "%s/%s", base, norm);
    return (n >= 0 && (size_t)n < cap) ? 1 : 0;
}

void plat_file_mkdir_p(const char *path) {
    if (!path || !*path) {
        return;
    }
    char tmp[PLAT_PATH_MAX];
    normalize_path(path, tmp, sizeof(tmp));
    for (char *p = tmp + 1; *p; ++p) {
        if (*p == '/') {
            *p = '\0';
            (void)mkdir(tmp, 0777);
            *p = '/';
        }
    }
    (void)mkdir(tmp, 0777);
}

uint8_t *plat_file_read(const char *path, uint64_t *size) {
    if (!path || !*path) {
        return NULL;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        return NULL;
    }
    struct stat st;
    uint8_t *buf = NULL;
    if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size < (1LL << 30)) {
        size_t total = (size_t)st.st_size;
        buf = (uint8_t *)malloc(total + 1u);
        size_t got = 0;
        while (buf && got < total) {
            ssize_t k = read(fd, buf + got, total - got);
            if (k < 0 && errno == EINTR) {
                continue;
            }
            if (k <= 0) {
                break;
            }
            got += (size_t)k;
        }
        if (buf && got != total) {
            free(buf);
            buf = NULL;
        }
        if (buf) {
            buf[total] = 0;
            if (size) {
                *size = (uint64_t)total;
            }
        }
    }
    close(fd);
    return buf;
}

int plat_file_write(const char *path, const void *data, size_t n) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    if (fd < 0) {
        return 0;
    }
    int ok = write_all_fd(fd, data, n);
    return (close(fd) == 0 && ok) ? 1 : 0;
}

static void ps5_sync_parent_dir(const char *path) {
    char dir[PLAT_PATH_MAX];
    normalize_path(path, dir, sizeof(dir));
    char *slash = strrchr(dir, '/');
    if (slash == dir) {
        slash[1] = '\0';
    } else if (slash) {
        *slash = '\0';
    } else {
        strcpy(dir, ".");
    }
    int fd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd >= 0) {
        (void)fsync(fd);
        close(fd);
    }
}

int plat_file_replace(const char *from, const char *to) {
    if (!from || !to) {
        return 0;
    }
    char nf[PLAT_PATH_MAX], nt[PLAT_PATH_MAX];
    normalize_path(from, nf, sizeof(nf));
    normalize_path(to, nt, sizeof(nt));
    if (rename(nf, nt) != 0) {
        return 0;
    }
    ps5_sync_parent_dir(nt);
    return 1;
}

int plat_file_write_atomic(const char *path, const void *data, size_t n) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    if (ps5_access(norm, W_OK) != 0 && errno != ENOENT) {
        return 0;
    }
    char tmp[PLAT_PATH_MAX + 48];
    int len = snprintf(tmp, sizeof(tmp), "%s.%u.%u.tmp", norm, plat_process_id(), plat_thread_id());
    if (len < 0 || (size_t)len >= sizeof(tmp)) {
        return 0;
    }
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    if (fd < 0) {
        return 0;
    }
    int ok = write_all_fd(fd, data, n) && (fsync(fd) == 0);
    ok = (close(fd) == 0) && ok;
    if (ok && rename(tmp, norm) == 0) {
        ps5_sync_parent_dir(norm);
        return 1;
    }
    (void)unlink(tmp);
    return 0;
}

int plat_file_replace_cache(const char *from, const char *to) {
    if (!from || !to) {
        return 0;
    }
    char nf[PLAT_PATH_MAX], nt[PLAT_PATH_MAX];
    normalize_path(from, nf, sizeof(nf));
    normalize_path(to, nt, sizeof(nt));
    return (rename(nf, nt) == 0) ? 1 : 0;
}

int plat_file_write_cache(const char *path, const void *data, size_t n) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    if (ps5_access(norm, W_OK) != 0 && errno != ENOENT) {
        return 0;
    }
    char tmp[PLAT_PATH_MAX + 48];
    int len = snprintf(tmp, sizeof(tmp), "%s.%u.%u.tmp", norm, plat_process_id(), plat_thread_id());
    if (len < 0 || (size_t)len >= sizeof(tmp)) {
        return 0;
    }
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    if (fd < 0) {
        return 0;
    }
    int ok = write_all_fd(fd, data, n);
    ok = (close(fd) == 0) && ok;
    if (ok && rename(tmp, norm) == 0) {
        return 1;
    }
    (void)unlink(tmp);
    return 0;
}

int plat_file_flush(const char *path) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        fd = open(norm, O_RDONLY | O_CLOEXEC);
    }
    if (fd < 0) {
        return 0;
    }
    int ok = (fsync(fd) == 0) ? 1 : 0;
    close(fd);
    return ok;
}

int plat_file_sync(FILE *f) {
    if (!f) {
        return 0;
    }
    return (fflush(f) == 0 && fsync(fileno(f)) == 0) ? 1 : 0;
}

void plat_file_delete(const char *path) {
    if (!path || !*path) {
        return;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    (void)unlink(norm);
}

int plat_file_truncate(const char *path, uint64_t size) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    return (truncate(norm, (off_t)size) == 0) ? 1 : 0;
}

int64_t plat_file_size(const char *path) {
    if (!path || !*path) {
        return -1;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    return (stat(norm, &st) == 0) ? (int64_t)st.st_size : -1;
}

int plat_file_set_readonly(const char *path, int on) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    if (stat(norm, &st) != 0) {
        return 0;
    }
    mode_t m = on ? (st.st_mode & ~(mode_t)0222) : (st.st_mode | S_IWUSR);
    return (chmod(norm, m & 07777) == 0) ? 1 : 0;
}

struct PlatAppend {
    int fd;
};

PlatAppend *plat_append_open(const char *path) {
    if (!path || !*path) {
        return NULL;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND | O_CLOEXEC, 0666);
    if (fd < 0) {
        return NULL;
    }
    PlatAppend *a = (PlatAppend *)malloc(sizeof(*a));
    if (!a) {
        close(fd);
        return NULL;
    }
    a->fd = fd;
    return a;
}

int plat_append_write(PlatAppend *f, const void *data, size_t n) {
    if (!f) {
        return 0;
    }
    ssize_t k;
    do {
        k = write(f->fd, data, n);
    } while (k < 0 && errno == EINTR);
    return (k == (ssize_t)n) ? 1 : 0;
}

int plat_file_list(const char *dir, const char *ext, int (*cb)(const char *name, void *ctx), void *ctx) {
    if (!dir || !cb) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(dir, norm, sizeof(norm));
    DIR *d = ps5_opendir(norm);
    if (!d) {
        return 0;
    }
    size_t el = ext ? strlen(ext) : 0u;
    struct dirent *e;
    while ((e = ps5_readdir(d)) != NULL) {
        if (e->d_name[0] == '.') {
            continue;
        }
        size_t n = strlen(e->d_name);
        if (el > 0 && (n < el || strcmp(e->d_name + n - el, ext) != 0)) {
            continue;
        }
        if (!cb(e->d_name, ctx)) {
            break;
        }
    }
    (void)ps5_closedir(d);
    return 1;
}

struct PlatFile {
    int fd;
    void *mapped;
    size_t mapped_size;
};

PlatFile *plat_file_open(const char *path) {
    if (!path || !*path) {
        return NULL;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        return NULL;
    }
    PlatFile *f = (PlatFile *)calloc(1, sizeof(*f));
    if (!f) {
        close(fd);
        return NULL;
    }
    f->fd = fd;
    return f;
}

PlatFile *plat_file_open_unbuffered(const char *path) {
    return plat_file_open(path);
}

void plat_file_close(PlatFile *f) {
    if (!f) {
        return;
    }
    if (f->fd >= 0) {
        close(f->fd);
    }
    free(f);
}

int64_t plat_file_pread(PlatFile *f, void *buf, uint32_t n, uint64_t off) {
    if (!f || f->fd < 0) {
        return -1;
    }
    if (n > 0 && (uintptr_t)buf < DKB_PS5_GUEST_VA_LIMIT) {
        if (!dkb_ps5_mem_back_range((uint64_t)(uintptr_t)buf, (uint64_t)n, 1)) {
            return -2;
        }
    }
    ssize_t k;
    do {
        k = pread(f->fd, buf, (size_t)n, (off_t)off);
    } while (k < 0 && errno == EINTR);
    if (k >= 0) {
        return (int64_t)k;
    }
    return (errno == EFAULT) ? -2 : -1;
}

int plat_file_id(PlatFile *f, PlatFileId *out) {
    if (!f || !out || f->fd < 0) {
        return 0;
    }
    struct stat st;
    if (fstat(f->fd, &st) != 0) {
        return 0;
    }
    out->volume = (uint64_t)st.st_dev;
    out->file_id = (uint64_t)st.st_ino;
    out->size = (uint64_t)st.st_size;
    out->write_time = (uint64_t)st.st_mtim.tv_sec * 1000000000ULL + (uint64_t)st.st_mtim.tv_nsec;
    out->create_time = (uint64_t)st.st_ctim.tv_sec * 1000000000ULL + (uint64_t)st.st_ctim.tv_nsec;
    return 1;
}

const void *plat_file_map(PlatFile *f) {
    if (!f || f->fd < 0) {
        return NULL;
    }
    if (f->mapped) {
        return f->mapped;
    }
    struct stat st;
    if (fstat(f->fd, &st) != 0 || st.st_size <= 0) {
        return NULL;
    }
    void *v = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, f->fd, 0);
    if (v == MAP_FAILED) {
        return NULL;
    }
    f->mapped = v;
    f->mapped_size = (size_t)st.st_size;
    return v;
}

static int map_fs_err(int e) {
    switch (e) {
    case 0:
        return PLAT_FS_OK;
    case ENOENT:
    case ENOTDIR:
        return PLAT_FS_NOT_FOUND;
    case EEXIST:
        return PLAT_FS_EXISTS;
    case ENOTEMPTY:
        return PLAT_FS_NOT_EMPTY;
    case EBUSY:
    case ETXTBSY:
        return PLAT_FS_BUSY;
    default:
        return PLAT_FS_ERROR;
    }
}

int plat_fs_kind(const char *path) {
    if (!path || !*path) {
        return PLAT_FS_MISSING;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    if (lstat(norm, &st) != 0) {
        /* PS5 libkernel may reject lstat() in sandboxed contexts; fall back to stat(). */
        if (stat(norm, &st) != 0) {
            return PLAT_FS_MISSING;
        }
    }
    if (S_ISLNK(st.st_mode)) return PLAT_FS_LINK;
    if (S_ISDIR(st.st_mode)) return PLAT_FS_DIR;
    return PLAT_FS_FILE;
}

int plat_fs_mkdir(const char *path) {
    if (!path || !*path) {
        return PLAT_FS_ERROR;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    if (mkdir(norm, 0777) == 0) {
        return PLAT_FS_OK;
    }
    int e = errno;
    struct stat st;
    if (stat(norm, &st) == 0) {
        return PLAT_FS_EXISTS;
    }
    return map_fs_err(e);
}

int plat_fs_rmdir(const char *path) {
    if (!path || !*path) {
        return PLAT_FS_ERROR;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    if (lstat(norm, &st) == 0 && S_ISLNK(st.st_mode)) {
        return (unlink(norm) == 0) ? PLAT_FS_OK : map_fs_err(errno);
    }
    return (rmdir(norm) == 0) ? PLAT_FS_OK : map_fs_err(errno);
}

int plat_fs_unlink(const char *path) {
    if (!path || !*path) {
        return PLAT_FS_ERROR;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    return (unlink(norm) == 0) ? PLAT_FS_OK : map_fs_err(errno);
}

int plat_fs_rename(const char *from, const char *to, int durable) {
    if (!from || !to) {
        return PLAT_FS_ERROR;
    }
    char nf[PLAT_PATH_MAX], nt[PLAT_PATH_MAX];
    normalize_path(from, nf, sizeof(nf));
    normalize_path(to, nt, sizeof(nt));
    if (plat_fs_kind(nt) != PLAT_FS_MISSING) {
        return PLAT_FS_EXISTS;
    }
    if (rename(nf, nt) != 0) {
        return map_fs_err(errno);
    }
    if (durable) {
        ps5_sync_parent_dir(nf);
        ps5_sync_parent_dir(nt);
    }
    return PLAT_FS_OK;
}

int plat_fs_link(const char *existing, const char *path) {
    /* PS5 libkernel does not support hard links; callers fall back to copy. */
    (void)existing;
    (void)path;
    return PLAT_FS_ERROR;
}

int plat_fs_links(const char *path) {
    if (!path || !*path) {
        return 0;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    struct stat st;
    return (stat(norm, &st) == 0) ? (int)st.st_nlink : 0;
}

void plat_fs_sync_dir(const char *path) {
    if (!path || !*path) {
        return;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd >= 0) {
        (void)fsync(fd);
        close(fd);
    }
}

void plat_fs_busy_reason(const char *dir, char *out, size_t cap) {
    (void)dir;
    if (out && cap > 0) {
        out[0] = '\0';
    }
}

int plat_fs_list(const char *dir, int (*cb)(const char *name, int kind, uint64_t size, void *ctx), void *ctx) {
    if (!dir || !cb) {
        return PLAT_FS_ERROR;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(dir, norm, sizeof(norm));
    DIR *d = ps5_opendir(norm);
    if (!d) {
        return map_fs_err(errno);
    }
    int status = PLAT_FS_OK;
    struct dirent *e;
    char full[PLAT_PATH_MAX];
    for (;;) {
        errno = 0;
        e = ps5_readdir(d);
        if (!e) {
            if (errno != 0) {
                status = map_fs_err(errno);
            }
            break;
        }
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) {
            continue;
        }
        int n = snprintf(full, sizeof(full), "%s/%s", norm, e->d_name);
        if (n < 0 || (size_t)n >= sizeof(full)) {
            status = PLAT_FS_ERROR;
            break;
        }
        struct stat st;
        if (lstat(full, &st) != 0 && stat(full, &st) != 0) {
            int err = errno;
            int mapped = err ? map_fs_err(err) : PLAT_FS_ERROR;
            /* An entry already returned by readdir failing stat must not look like a missing directory. */
            status = (mapped == PLAT_FS_NOT_FOUND) ? PLAT_FS_ERROR : mapped;
            break;
        }
        int kind = S_ISLNK(st.st_mode) ? PLAT_FS_LINK
                 : S_ISDIR(st.st_mode) ? PLAT_FS_DIR
                                       : PLAT_FS_FILE;
        uint64_t sz = (kind == PLAT_FS_FILE) ? (uint64_t)st.st_size : 0ULL;
        if (!cb(e->d_name, kind, sz, ctx)) {
            break;
        }
    }
    (void)ps5_closedir(d);
    return status;
}

PlatFile *plat_fs_open(const char *path, int write_mode, int *err) {
    if (!path || !*path) {
        if (err) *err = PLAT_FS_ERROR;
        return NULL;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, (write_mode ? O_RDWR : O_RDONLY) | O_CLOEXEC);
    struct stat st;
    int why = 0;   /* a file that opens but cannot be queried is an error, not a missing file (ov_system.c load_uid) */
    if (fd >= 0 && fstat(fd, &st) != 0) {
        why = errno ? errno : EIO;
    } else if (fd >= 0 && !S_ISREG(st.st_mode)) {
        why = ENOENT;
    }
    if (why) {
        close(fd);
        fd = -1;
        errno = why;
    }
    if (fd < 0) {
        if (err) *err = map_fs_err(errno);
        return NULL;
    }
    PlatFile *f = (PlatFile *)calloc(1, sizeof(*f));
    if (!f) {
        close(fd);
        if (err) *err = PLAT_FS_ERROR;
        return NULL;
    }
    f->fd = fd;
    if (err) *err = PLAT_FS_OK;
    return f;
}

PlatFile *plat_fs_create(const char *path, int *err) {
    if (!path || !*path) {
        if (err) *err = PLAT_FS_ERROR;
        return NULL;
    }
    char norm[PLAT_PATH_MAX];
    normalize_path(path, norm, sizeof(norm));
    int fd = open(norm, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0666);
    if (fd < 0) {
        if (err) *err = map_fs_err(errno);
        return NULL;
    }
    PlatFile *f = (PlatFile *)calloc(1, sizeof(*f));
    if (!f) {
        close(fd);
        if (err) *err = PLAT_FS_ERROR;
        return NULL;
    }
    f->fd = fd;
    if (err) *err = PLAT_FS_OK;
    return f;
}

int64_t plat_file_pwrite(PlatFile *f, const void *buf, uint32_t n, uint64_t off) {
    if (!f || f->fd < 0) {
        return -1;
    }
    if (n > 0 && (uintptr_t)buf < DKB_PS5_GUEST_VA_LIMIT) {
        if (!dkb_ps5_mem_back_range((uint64_t)(uintptr_t)buf, (uint64_t)n, 0)) {
            return -1;
        }
    }
    ssize_t k;
    do {
        k = pwrite(f->fd, buf, (size_t)n, (off_t)off);
    } while (k < 0 && errno == EINTR);
    return (int64_t)k;
}

int plat_file_set_size(PlatFile *f, uint64_t size) {
    if (!f || f->fd < 0) {
        return PLAT_FS_ERROR;
    }
    return (ftruncate(f->fd, (off_t)size) == 0) ? PLAT_FS_OK : map_fs_err(errno);
}

int plat_file_fsync(PlatFile *f) {
    return (f && f->fd >= 0 && fsync(f->fd) == 0) ? 1 : 0;
}

int plat_temp_dir(char *out, size_t cap) {
    if (!out || cap == 0) {
        return 0;
    }
    char tmp_dir[320];
    snprintf(tmp_dir, sizeof(tmp_dir), "%s/tmp", dkb_ps5_data_root());
    plat_file_mkdir_p(tmp_dir);
    int n = snprintf(out, cap, "%s", tmp_dir);
    return (n > 0 && (size_t)n < cap) ? 1 : 0;
}

int plat_exe_path(char *out, size_t cap) {
    if (!out || cap == 0) {
        return 0;
    }
    /* main() resolves DKB_PROFILE_DIR through portable_paths() -> plat_exe_path() before any thread starts the
     * platform init, so set the per-user save dir here or every PS5 user shares /data/dkb-ps5/saves. */
    ps5_init_user_save_dir_once();
    int n = snprintf(out, cap, "%s/eboot.bin", dkb_ps5_data_root());
    return (n > 0 && (size_t)n < cap) ? 1 : 0;
}

uintptr_t plat_exe_base(void) {
    Dl_info d;
    memset(&d, 0, sizeof(d));
    return ps5_dladdr((const void *)&plat_exe_base, &d) ? (uintptr_t)d.dli_fbase : 0u;
}

int plat_module_of(uintptr_t addr, char *name, size_t cap, uintptr_t *base) {
    Dl_info d;
    memset(&d, 0, sizeof(d));
    if (!ps5_dladdr((const void *)addr, &d) || !d.dli_fname) {
        if (name && cap > 0) name[0] = '\0';
        if (base) *base = 0u;
        return 0;
    }
    const char *slash = strrchr(d.dli_fname, '/');
    if (base) *base = (uintptr_t)d.dli_fbase;
    if (!name || cap == 0) {
        return 1;
    }
    int n = snprintf(name, cap, "%s", slash ? slash + 1 : d.dli_fname);
    return (n >= 0 && (size_t)n < cap) ? 1 : 0;
}

size_t plat_getenv(const char *name, char *out, size_t cap) {
    if (!name || !out || cap == 0) {
        return 0;
    }
    const char *v = getenv(name);
    if (!v || !*v) {
        return 0;
    }
    size_t n = strlen(v);
    if (n >= cap) {
        return 0;
    }
    memcpy(out, v, n + 1u);
    return n;
}

void plat_firmware_ids(char sys_vendor[64], char product[64], char board_vendor[64], char board[64]) {
    if (sys_vendor)   snprintf(sys_vendor, 64, "Sony Interactive Entertainment");
    if (product)      snprintf(product, 64, "PlayStation 5");
    if (board_vendor) board_vendor[0] = '\0';
    if (board)        board[0] = '\0';
}

static const char *ps5_system_lang_bcp47(void) {
    static const char *const kLangTable[] = {
        "ja-JP",   /*  0 */
        "en-US",   /*  1 */
        "fr-FR",   /*  2 */
        "es-ES",   /*  3 */
        "de-DE",   /*  4 */
        "it-IT",   /*  5 */
        "nl-NL",   /*  6 */
        "pt-PT",   /*  7 */
        "ru-RU",   /*  8 */
        "ko-KR",   /*  9 */
        "zh-Hant", /* 10 */
        "zh-Hans", /* 11 */
        "fi-FI",   /* 12 */
        "sv-SE",   /* 13 */
        "da-DK",   /* 14 */
        "nb-NO",   /* 15 */
        "pl-PL",   /* 16 */
        "pt-BR",   /* 17 */
        "en-GB",   /* 18 */
        "tr-TR",   /* 19 */
        "es-419",  /* 20 */
        "ar-AE",   /* 21 */
        "fr-CA",   /* 22 */
        "cs-CZ",   /* 23 */
        "hu-HU",   /* 24 */
        "el-GR",   /* 25 */
        "ro-RO",   /* 26 */
        "th-TH",   /* 27 */
        "vi-VN",   /* 28 */
        "id-ID",   /* 29 */
        "uk-UA",   /* 30 */
    };
    int32_t lang = 1;
    if (sceSystemServiceParamGetInt(DKB_SCE_SYS_PARAM_ID_LANG, &lang) == 0 &&
        lang >= 0 && (size_t)lang < (sizeof(kLangTable) / sizeof(kLangTable[0]))) {
        return kLangTable[lang];
    }
    return "en-US";
}

const char *plat_ui_language(void) {
    static const char *cached = NULL;
    if (!cached) {
        cached = ps5_system_lang_bcp47();
    }
    return cached;
}

const char *plat_user_locale(void) {
    return plat_ui_language();
}

int plat_font_path(const char *lang, char *out, size_t cap) {
    (void)lang;
    if (out && cap > 0) {
        out[0] = '\0';
    }
    return 0;
}

int plat_os_version(char *out, size_t cap) {
    if (!out || cap == 0) {
        return 0;
    }
    struct ps5_kernel_sw_version sw;
    memset(&sw, 0, sizeof(sw));
    sw.size = sizeof(sw);
    if (sceKernelGetSystemSwVersion(&sw) == 0 && sw.text[0]) {
        sw.text[sizeof(sw.text) - 1] = '\0';
        int n = snprintf(out, cap, "PS5 FW %s", sw.text);
        return (n > 0 && (size_t)n < cap) ? 1 : 0;
    }
    int n = snprintf(out, cap, "PS5");
    return (n > 0 && (size_t)n < cap) ? 1 : 0;
}

int plat_stderr_path(char *out, size_t cap) {
    /* On PS5 stderr is piped to klog, not redirected to a regular file.
     * Returning 0 lets runtime/main.c:log_open() create and rotate
     * /data/dkb-ps5/logs/dkb.log for all rt_log/rt_fatal/crash_handler output. */
    (void)out;
    (void)cap;
    return 0;
}

/* ---- Desktop stubs ---- */
int plat_clipboard_set(const char *utf8) {
    (void)utf8;
    return 0;
}

int plat_open_folder(const char *path) {
    (void)path;
    return 0;
}

/* ---- Dynamic libraries (static Mesa RADV PS5 Vulkan bridge) ---- */
static int g_radv_sentinel = 1;

void *plat_lib_open(const char *name) {
    if (name && strstr(name, "vulkan") != NULL && vk_icdGetInstanceProcAddr != NULL) {
        return &g_radv_sentinel;
    }
    return NULL;
}

void *plat_lib_sym(void *lib, const char *name) {
    if (lib == &g_radv_sentinel && name != NULL && vk_icdGetInstanceProcAddr != NULL) {
        if (strcmp(name, "vkGetInstanceProcAddr") == 0 ||
            strcmp(name, "vk_icdGetInstanceProcAddr") == 0) {
            return (void *)(uintptr_t)vk_icdGetInstanceProcAddr;
        }
    }
    return NULL;
}

/* ---- Machine load counters ---- */
struct PlatLoad {
    uint64_t prev_wall_ns;
    uint64_t prev_cpu_ns;
};

PlatLoad *plat_load_open(const uint8_t *gpu_luid, int pci_bus) {
    (void)gpu_luid;
    (void)pci_bus;
    PlatLoad *l = (PlatLoad *)calloc(1, sizeof(*l));
    return l;
}

void plat_load_close(PlatLoad *l) {
    free(l);
}

void plat_cpu_load(PlatLoad *l, float *total_pct, float *proc_pct, float *temp_c) {
    if (total_pct) *total_pct = -1.0f;
    if (proc_pct) *proc_pct = -1.0f;
    if (temp_c) *temp_c = -1.0f;
    if (!l) {
        return;
    }
    uint64_t wall = plat_now_ns();
    uint64_t cpu = plat_process_cpu_ns();
    if (l->prev_wall_ns != 0 && wall > l->prev_wall_ns && cpu >= l->prev_cpu_ns) {
        uint64_t dt_wall = wall - l->prev_wall_ns;
        uint64_t dt_cpu = cpu - l->prev_cpu_ns;
        uint32_t cpus = plat_cpu_usable();
        if (cpus > 0 && proc_pct) {
            *proc_pct = (float)(100.0 * (double)dt_cpu / ((double)dt_wall * (double)cpus));
        }
    }
    l->prev_wall_ns = wall;
    l->prev_cpu_ns = cpu;
}

void plat_gpu_load(PlatLoad *l, float *load_pct, float *vram_used_mb) {
    (void)l;
    if (load_pct) *load_pct = -1.0f;
    if (vram_used_mb) *vram_used_mb = -1.0f;
}

/* ---- Child processes (offline: unsupported; dev bring-up: optional tcp:// remote xlate bridge) ---- */
struct PlatChild {
    int fd;
    char *req_buf;
    size_t req_len;
    size_t req_cap;
    char *resp_buf;
    size_t resp_len;
    size_t resp_pos;
};

static int xlate_send_all(int fd, const void *buf, size_t n) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    while (sent < n) {
        ssize_t w = send(fd, p + sent, n - sent, 0);
        if (w <= 0) {
            if (w < 0 && errno == EINTR) continue;
            return 0;
        }
        sent += (size_t)w;
    }
    return 1;
}

static int xlate_recv_all(int fd, void *buf, size_t n) {
    uint8_t *p = (uint8_t *)buf;
    size_t got = 0;
    while (got < n) {
        ssize_t r = recv(fd, p + got, n - got, 0);
        if (r <= 0) {
            if (r < 0 && errno == EINTR) continue;
            return 0;
        }
        got += (size_t)r;
    }
    return 1;
}

static int xlate_extract_json_str(const char *json, const char *field, char *out, size_t cap) {
    char pat[64];
    int plen = snprintf(pat, sizeof(pat), "\"%s\":\"", field);
    if (plen <= 0 || (size_t)plen >= sizeof(pat)) return 0;
    const char *p = strstr(json, pat);
    if (!p) return 0;
    p += plen;
    size_t oi = 0;
    while (*p && *p != '"' && oi + 1u < cap) {
        if (*p == '\\' && p[1]) {
            ++p;
        }
        out[oi++] = *p++;
    }
    out[oi] = '\0';
    return (*p == '"') ? 1 : 0;
}

static uint8_t *xlate_read_file(const char *path, size_t *out_len) {
    *out_len = 0;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return NULL;
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < 0 || st.st_size > (64LL << 20)) {
        (void)close(fd);
        return NULL;
    }
    size_t sz = (size_t)st.st_size;
    uint8_t *buf = (uint8_t *)malloc(sz ? sz : 1u);
    if (!buf) {
        (void)close(fd);
        return NULL;
    }
    size_t off = 0;
    while (off < sz) {
        ssize_t r = read(fd, buf + off, sz - off);
        if (r <= 0) {
            if (r < 0 && errno == EINTR) continue;
            free(buf);
            (void)close(fd);
            return NULL;
        }
        off += (size_t)r;
    }
    (void)close(fd);
    *out_len = sz;
    return buf;
}

static int xlate_write_file(const char *path, const void *data, size_t n) {
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    if (fd < 0) return 0;
    int ok = write_all_fd(fd, data, n);
    (void)close(fd);
    return ok;
}

PlatChild *plat_child_start(const char *exe, const char *arg, uint32_t *err) {
    if (exe && *exe) {
        int fd = open(exe, O_RDONLY);
        if (fd >= 0) {
            char spec[128];
            ssize_t n = read(fd, spec, sizeof(spec) - 1u);
            (void)close(fd);
            if (n > 6) {
                spec[n] = '\0';
                while (n > 0 && (spec[n - 1] == '\n' || spec[n - 1] == '\r' || spec[n - 1] == ' ')) {
                    spec[--n] = '\0';
                }
                if (strncmp(spec, "tcp://", 6) == 0) {
                    const char *hp = spec + 6;
                    const char *colon = strchr(hp, ':');
                    if (colon && colon > hp) {
                        char host[64];
                        size_t hlen = (size_t)(colon - hp);
                        if (hlen < sizeof(host)) {
                            memcpy(host, hp, hlen);
                            host[hlen] = '\0';
                            int port = atoi(colon + 1);
                            struct sockaddr_in sa;
                            memset(&sa, 0, sizeof(sa));
                            sa.sin_len = (uint8_t)sizeof(sa);
                            sa.sin_family = AF_INET;
                            sa.sin_port = htons((uint16_t)port);
                            if (port > 0 && port < 65536 && inet_pton(AF_INET, host, &sa.sin_addr) == 1) {
                                int s = socket(AF_INET, SOCK_STREAM, 0);
                                if (s >= 0) {
                                    struct timeval tv;
                                    tv.tv_sec = 3;
                                    tv.tv_usec = 0;
                                    (void)setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
                                    (void)setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
                                    if (connect(s, (const struct sockaddr *)&sa, sizeof(sa)) == 0) {
                                        tv.tv_sec = 15;
                                        (void)setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
                                        PlatChild *c = (PlatChild *)calloc(1, sizeof(*c));
                                        if (c) {
                                            c->fd = s;
                                            char msg[192];
                                            snprintf(msg, sizeof(msg),
                                                     "[dkb-ps5][xlate] connected remote translator %s:%d\n",
                                                     host, port);
                                            dkb_ps5_klog(msg);
                                            return c;
                                        }
                                    } else {
                                        int ce = errno;
                                        char emsg[192];
                                        snprintf(emsg, sizeof(emsg),
                                                 "[dkb-ps5][xlate] connect(%s:%d) failed errno=%d\n",
                                                 host, port, ce);
                                        dkb_ps5_klog(emsg);
                                    }
                                    (void)close(s);
                                } else {
                                    int se = errno;
                                    char emsg[160];
                                    snprintf(emsg, sizeof(emsg),
                                             "[dkb-ps5][xlate] socket() failed errno=%d\n", se);
                                    dkb_ps5_klog(emsg);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    char msg[256];
    snprintf(
        msg, sizeof(msg),
        "[dkb-ps5] plat_child_start(%s, %s): child processes unsupported on PS5\n",
        exe ? exe : "(null)", arg ? arg : "(null)"
    );
    dkb_ps5_klog(msg);
    if (err) {
        *err = (uint32_t)ENOENT;
    }
    return NULL;
}

void plat_child_stop(PlatChild *c) {
    if (!c) return;
    if (c->fd >= 0) {
        (void)close(c->fd);
    }
    free(c->req_buf);
    free(c->resp_buf);
    free(c);
}

int plat_child_write(PlatChild *c, const void *data, size_t n) {
    if (!c || c->fd < 0 || (!data && n > 0)) {
        return 0;
    }
    if (n == 0) {
        return 1;
    }
    if (c->req_len + n + 1u > c->req_cap) {
        size_t ncap = c->req_cap ? c->req_cap * 2u : 4096u;
        while (ncap < c->req_len + n + 1u) {
            ncap *= 2u;
        }
        char *nb = (char *)realloc(c->req_buf, ncap);
        if (!nb) return 0;
        c->req_buf = nb;
        c->req_cap = ncap;
    }
    memcpy(c->req_buf + c->req_len, data, n);
    c->req_len += n;
    c->req_buf[c->req_len] = '\0';

    if (!memchr(data, '\n', n)) {
        return 1;
    }
    /* Strip trailing newline(s) for framing. */
    size_t line_len = c->req_len;
    while (line_len > 0 && (c->req_buf[line_len - 1u] == '\n' || c->req_buf[line_len - 1u] == '\r')) {
        --line_len;
    }
    c->req_buf[line_len] = '\0';

    char key[128] = {0}, code_path[PLAT_PATH_MAX] = {0}, out_dir[PLAT_PATH_MAX] = {0};
    if (!xlate_extract_json_str(c->req_buf, "key", key, sizeof(key)) ||
        !xlate_extract_json_str(c->req_buf, "code", code_path, sizeof(code_path)) ||
        !xlate_extract_json_str(c->req_buf, "out", out_dir, sizeof(out_dir))) {
        c->req_len = 0;
        return 0;
    }

    size_t code_len = 0;
    uint8_t *code_buf = xlate_read_file(code_path, &code_len);
    if (!code_buf) {
        c->req_len = 0;
        return 0;
    }

    uint32_t hdr[2];
    hdr[0] = (uint32_t)line_len;
    hdr[1] = (uint32_t)code_len;
    int ok = xlate_send_all(c->fd, hdr, sizeof(hdr)) &&
             xlate_send_all(c->fd, c->req_buf, line_len) &&
             (code_len == 0 || xlate_send_all(c->fd, code_buf, code_len));
    free(code_buf);
    c->req_len = 0;
    if (!ok) {
        return 0;
    }

    uint32_t rhdr[3] = {0, 0, 0};
    if (!xlate_recv_all(c->fd, rhdr, sizeof(rhdr))) {
        return 0;
    }
    uint32_t reply_len = rhdr[0];
    uint32_t spv_len = rhdr[1];
    uint32_t res_len = rhdr[2];
    if (reply_len > (1u << 20) || spv_len > (32u << 20) || res_len > (8u << 20)) {
        return 0;
    }

    char *reply = (char *)malloc((size_t)reply_len + 2u);
    uint8_t *spv = spv_len ? (uint8_t *)malloc(spv_len) : NULL;
    uint8_t *res = res_len ? (uint8_t *)malloc(res_len) : NULL;
    if (!reply || (spv_len && !spv) || (res_len && !res)) {
        free(reply);
        free(spv);
        free(res);
        return 0;
    }

    ok = (reply_len == 0 || xlate_recv_all(c->fd, reply, reply_len)) &&
         (spv_len == 0 || xlate_recv_all(c->fd, spv, spv_len)) &&
         (res_len == 0 || xlate_recv_all(c->fd, res, res_len));
    if (!ok) {
        free(reply);
        free(spv);
        free(res);
        return 0;
    }

    if (spv_len > 0 && res_len > 0) {
        char spv_path[PLAT_PATH_MAX + 96];
        char res_path[PLAT_PATH_MAX + 96];
        snprintf(spv_path, sizeof(spv_path), "%s/%s.spv", out_dir, key);
        snprintf(res_path, sizeof(res_path), "%s/%s.res.json", out_dir, key);
        (void)xlate_write_file(spv_path, spv, spv_len);
        (void)xlate_write_file(res_path, res, res_len);
    }
    free(spv);
    free(res);

    reply[reply_len] = '\n';
    reply[reply_len + 1u] = '\0';
    free(c->resp_buf);
    c->resp_buf = reply;
    c->resp_len = (size_t)reply_len + 1u;
    c->resp_pos = 0;
    return 1;
}

long plat_child_read(PlatChild *c, void *buf, size_t cap) {
    if (!c || !buf || cap == 0) {
        return -1L;
    }
    if (!c->resp_buf || c->resp_pos >= c->resp_len) {
        return 0L;
    }
    size_t avail = c->resp_len - c->resp_pos;
    size_t take = (avail < cap) ? avail : cap;
    memcpy(buf, c->resp_buf + c->resp_pos, take);
    c->resp_pos += take;
    return (long)take;
}
