"""Save recovery when the host file system fails: the real functions of fs_host.c over a directory with injected errors."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FS_HOST = ROOT / "third_party" / "dkb-pc-recomp" / "runtime" / "fs_host.c"
CC = shutil.which("clang") or shutil.which("cc")
pytestmark = pytest.mark.skipif(not CC, reason="needs a host C compiler")

HEAD = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
enum { PLAT_FS_OK, PLAT_FS_NOT_FOUND, PLAT_FS_EXISTS, PLAT_FS_NOT_EMPTY, PLAT_FS_BUSY, PLAT_FS_ERROR };
enum { PLAT_FS_MISSING = -1, PLAT_FS_FILE, PLAT_FS_DIR, PLAT_FS_LINK };
typedef struct { char *name; int kind; uint64_t size; } Listed;
typedef struct { Listed *e; int n, cap; } Listing;
static char save_root[1100], tx_root[1100], backup_root[1100], new_root[1100], old_root[1100], work_root[1100];
static char ready_root[1100];
static unsigned ready_seq;
static int list_fails, list_after, list_err = PLAT_FS_ERROR, changes;   /* list_fails: how many listings of tx_root fail */
static const char *blind; static int blind_n;                           /* a path whose next blind_n queries fail */
static const char *skipped;                                              /* an entry of tx_root the first listing leaves out */
static const char *stuck;                                                /* a path that cannot be removed */
static void rt_fatal(const char *f, ...) { (void)f; printf("FATAL changes=%d\n", changes); exit(70); }
static void rt_log(const char *f, ...) { (void)f; }
static void need(int c, const char *m) { if (!c) rt_fatal("%s", m); }
static int crashed(void) { return 0; }
static void plat_sleep_ms(uint32_t ms) { (void)ms; }
static uint64_t plat_unix_time_ns(void) { static uint64_t t = 1700000000000000000ull; return t += 1000000000ull; }
static void plat_gmtime(int64_t s, struct tm *t) { time_t x = s; gmtime_r(&x, t); }
static void plat_fs_busy_reason(const char *p, char *b, size_t n) { (void)p; snprintf(b, n, "test"); }
static int kind_of(const char *p) {
    struct stat s;
    return lstat(p, &s) ? PLAT_FS_MISSING : S_ISDIR(s.st_mode) ? PLAT_FS_DIR : PLAT_FS_FILE;
}
static int plat_fs_kind(const char *p) {
    if (blind && !strcmp(p, blind) && blind_n > 0) return blind_n--, PLAT_FS_MISSING;   /* as the PS5 layer: an error */
    return kind_of(p);
}
static int plat_fs_unlink(const char *p) {
    if (stuck && !strncmp(p, stuck, strlen(stuck))) return PLAT_FS_ERROR;
    changes++;
    return unlink(p) ? PLAT_FS_ERROR : 0;
}
static int plat_fs_rmdir(const char *p) {
    if (stuck && !strncmp(p, stuck, strlen(stuck))) return PLAT_FS_ERROR;
    changes++;
    return rmdir(p) ? PLAT_FS_ERROR : 0;
}
static int plat_fs_rename(const char *a, const char *b, int durable) {
    (void)durable;
    if (plat_fs_kind(b) != PLAT_FS_MISSING) return PLAT_FS_EXISTS;
    changes++;
    return rename(a, b) ? PLAT_FS_ERROR : 0;
}
static int plat_fs_list(const char *dir, int (*cb)(const char *, int, uint64_t, void *), void *ctx) {
    int fail = !strcmp(dir, tx_root) && list_fails > 0, left = list_after;
    if (fail) list_fails--;
    DIR *d = opendir(dir);
    if (!d) return PLAT_FS_NOT_FOUND;
    for (struct dirent *e; (e = readdir(d));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (fail && !left--) break;
        if (skipped && !strcmp(dir, tx_root) && !strcmp(e->d_name, skipped)) { skipped = NULL; continue; }
        char p[2300];
        snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        cb(e->d_name, kind_of(p), 0, ctx);
    }
    closedir(d);
    return fail ? list_err : PLAT_FS_OK;
}
"""

TAIL = r"""
static void put(const char *dir, const char *text) {
    char p[1300];
    assert(!mkdir(dir, 0755));
    snprintf(p, sizeof p, "%s/s.sav", dir);
    FILE *f = fopen(p, "w");
    assert(f && fputs(text, f) >= 0 && !fclose(f));
}
static const char *get(const char *dir) {
    static char b[64];
    char p[1300];
    snprintf(p, sizeof p, "%s/s.sav", dir);
    FILE *f = fopen(p, "r");
    if (!f) return "none";
    b[fread(b, 1, sizeof b - 1, f)] = 0;
    fclose(f);
    return b;
}
static void ready_dir(char *out, unsigned n) { snprintf(out, 1100, "%s/ready-%010u", tx_root, n); }
/* A new process on the same disk. */
static void boot(void) { *ready_root = 0, ready_seq = 0, save_recover(); }
/* Commit's steps after the staging copy; what follows the rename is save_commit_locked's own text. */
static int commit(const char *text) {
    char ready[1100];
    put(new_root, text);
    ready_dir(ready, ready_seq + 1);
    assert(!move_dir(new_root, ready, MOVE_TRIES));
@PROMOTE@
    return swap_in();
}
int main(int argc, char **argv) {
    assert(argc == 3);
    const char *top = argv[1], *what = argv[2];
    char r1[1100], r2[1100];
    snprintf(save_root, sizeof save_root, "%s/save", top);
    snprintf(tx_root, sizeof tx_root, "%s/save-tx", top);
    snprintf(backup_root, sizeof backup_root, "%s/save-backup", top);
    snprintf(new_root, sizeof new_root, "%s/new", tx_root);
    snprintf(old_root, sizeof old_root, "%s/old", tx_root);
    snprintf(work_root, sizeof work_root, "%s/work", tx_root);
    ready_dir(r1, 1), ready_dir(r2, 2);
    if (!strcmp(what, "again")) {   /* the start after a stopped one, without the error */
        boot();
        assert(!strcmp(get(save_root), "newest") && !*ready_root && !strcmp(get(r2), "none"));
        return 0;
    }
    assert(!mkdir(tx_root, 0755) && !mkdir(backup_root, 0755));
    put(save_root, "older");
    if (!strcmp(what, "skipped")) {
        put(r1, "middle"), put(r2, "newest");
        skipped = "ready-0000000002";
        boot();
        printf("CONTINUED with %s\n", get(newest_save()));
        return 0;
    }
    if (!strcmp(what, "eio") || !strcmp(what, "partial") || !strcmp(what, "vanished")) {
        put(r2, "newest");
        put(work_root, "work");
        list_fails = 1000, list_after = !strcmp(what, "partial");
        if (!strcmp(what, "vanished")) list_err = PLAT_FS_NOT_FOUND;
        boot();
        printf("CONTINUED with %s\n", get(newest_save()));
        return 0;
    }
    if (!strcmp(what, "transient")) {
        put(r2, "newest");
        list_fails = 2;
        boot();
        assert(!strcmp(get(save_root), "newest") && !*ready_root);
        return 0;
    }
    if (!strcmp(what, "stuck_start")) {   /* a superseded commit that cannot be deleted must not come back */
        put(r1, "superseded"), put(r2, "newest");
        stuck = r1;
        boot();
        assert(!strcmp(get(newest_save()), "newest"));
        boot();
        assert(!strcmp(get(newest_save()), "newest"));
        stuck = NULL;
        boot();
        assert(!strcmp(get(save_root), "newest") && !strcmp(get(r1), "none") && !*ready_root);
        return 0;
    }
    if (!strcmp(what, "blind_start")) {   /* listed, then its query fails: remove_tree reports it gone */
        put(r1, "superseded"), put(r2, "newest");
        blind = r1, blind_n = 1;
        boot();
        assert(!strcmp(get(newest_save()), "newest"));
        blind_n = 0;
        boot();
        assert(!strcmp(get(save_root), "newest") && !strcmp(get(r1), "none") && !*ready_root);
        return 0;
    }
    if (!strcmp(what, "blind_new")) {   /* an older build's finished copy: save absent, new and old there */
        assert(!rename(save_root, old_root));
        put(new_root, "newest");
        blind = new_root, blind_n = 1;
        boot();
        assert(!strcmp(get(save_root), "newest"));
        return 0;
    }
    if (!strcmp(what, "blind_save")) {   /* save query fails while old exists: must not roll old over save */
        put(old_root, "backup");
        blind = save_root, blind_n = 1;
        boot();
        assert(!strcmp(get(save_root), "older") && !strcmp(get(old_root), "none"));
        return 0;
    }
    if (!strcmp(what, "remove_unreadable")) {
        put(r1, "superseded");
        list_fails = 1000;
        assert(remove_tree(tx_root) != 0);
        return 0;
    }
    if (!strcmp(what, "stuck_commit")) {
        put(r1, "superseded");
        snprintf(ready_root, sizeof ready_root, "%s", r1), ready_seq = 1;   /* waits since an earlier Commit */
        stuck = r1;
        assert(commit("newer") && !strcmp(get(newest_save()), "newer"));
        assert(commit("newest") && !strcmp(get(newest_save()), "newest"));
        boot();
        assert(!strcmp(get(newest_save()), "newest"));
        stuck = NULL;
        boot();
        assert(!strcmp(get(save_root), "newest") && !strcmp(get(r1), "none") && !strcmp(get(r2), "none"));
        return 0;
    }
    if (!strcmp(what, "no_pile")) {   /* save-tx unreadable for the whole session: one waiting commit, not one each */
        list_fails = 1000;
        for (int i = 0; i < 5; i++) assert(commit(i == 4 ? "newest" : "mid"));
        list_fails = 0;
        Listing l;
        assert(!list_dir(tx_root, &l) && l.n == 1);
        listing_free(l.e, l.n);
        boot();
        assert(!strcmp(get(save_root), "newest"));
        return 0;
    }
    if (!strcmp(what, "swap_list_error")) {   /* the swap waits when it cannot see what else waits */
        list_fails = 1;
        assert(commit("newest") && !strcmp(get(newest_save()), "newest") && !strcmp(get(save_root), "older"));
        boot();
        assert(!strcmp(get(save_root), "newest"));
        return 0;
    }
    if (!strcmp(what, "plain")) {
        boot();
        assert(!strcmp(get(save_root), "older"));
        assert(!commit("two") && !commit("newest") && !strcmp(get(save_root), "newest"));
        boot();
        assert(!strcmp(get(save_root), "newest"));
        return 0;
    }
    return 2;
}
"""


def _func(src: str, name: str) -> str:
    """The definition of a static function (its prototype is skipped)."""
    at = 0
    while True:
        at = src.index(f"{name}(", at)
        line = src.rfind("\n", 0, at) + 1
        if src[line:at].startswith("static ") and src[at:src.index("\n", at)].rstrip().endswith(("{", "}")):
            break
        at += 1
    i, depth = src.index("{", at), 0
    for k in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if not depth:
            return src[line:k + 1]
    raise AssertionError(name)


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = FS_HOST.read_text(encoding="utf-8")
    defines = "\n".join(l for l in src.splitlines() if l.startswith(("#define MOVE_TRIES", "#define SWAP_TRIES",
                                                                     "#define SAVE_BACKUPS", "#define LIST_TRIES")))
    names = ["listing_add", "listing_free", "list_dir", "join", "remove_tree", "exists", "move_dir", "name_cmp",
             "backup_names", "rotate_backup", "newest_save", "ready_number"]
    if "static int ready_clean(" in src:
        names.append("ready_clean")
    names += ["swap_in", "ready_scan", "save_recover"]
    defines += "".join("\n" + l for l in src.splitlines() if l.startswith(("static int has_new, has_old;", "static int ready_newer;")))
    at = src.index("    ready_seq++;\n")
    promote = src[at:src.index("    plat_xchg32(&save_dirty, 0);", at)]
    out = tmp_path_factory.mktemp("recovery")
    (out / "t.c").write_text("\n".join([HEAD, defines, *(_func(src, n) for n in names),
                                       TAIL.replace("@PROMOTE@", promote)]), encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-O1", "-g", "-w", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                    str(out / "t.c"), "-o", str(out / "t")], check=True)
    return out / "t"


def _run(exe: Path, top: Path, what: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(exe), str(top), what], capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("what", ["eio", "partial", "vanished"])
def test_an_unreadable_save_tx_stops_the_start_and_changes_nothing(harness: Path, tmp_path: Path, what: str) -> None:
    r = _run(harness, tmp_path, what)
    assert r.returncode == 70 and r.stdout == "FATAL changes=0\n", r.stdout + r.stderr
    r = _run(harness, tmp_path, "again")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("what", ["plain", "transient", "stuck_start", "stuck_commit", "swap_list_error", "no_pile", "blind_start",
                                  "blind_new", "blind_save", "remove_unreadable"])
def test_the_newest_commit_is_the_one_loaded(harness: Path, tmp_path: Path, what: str) -> None:
    r = _run(harness, tmp_path, what)
    assert r.returncode == 0, r.stdout + r.stderr


ACCOUNT = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { PLAT_FS_OK, PLAT_FS_NOT_FOUND, PLAT_FS_EXISTS, PLAT_FS_NOT_EMPTY, PLAT_FS_BUSY, PLAT_FS_ERROR };
typedef struct { uint64_t lo, hi; } Uid;
typedef struct PlatFile PlatFile;
static struct { const char *profile; } cfg = {"p"};
#define rt_config() (&cfg)
static Uid local, disk = {7, 9};
static int there, fails, read_fails, writes;
static void rt_fatal(const char *f, ...) { (void)f; printf("FATAL writes=%d\n", writes); exit(70); }
static void rt_log(const char *f, ...) { (void)f; }
static void need(int c, const char *m) { if (!c) rt_fatal("%s", m); }
static void make_dirs(const char *d) { (void)d; }
static void plat_sleep_ms(uint32_t ms) { (void)ms; if (fails > 0) fails--; if (read_fails > 0) read_fails--; }
static int64_t plat_file_size(const char *p) { (void)p; return there && fails <= 0 ? 16 : -1; }
static PlatFile *plat_fs_open(const char *p, int w, int *e) {
    (void)p; (void)w;
    *e = there ? PLAT_FS_ERROR : PLAT_FS_NOT_FOUND;
    return NULL;
}
static void plat_file_close(PlatFile *f) { (void)f; }
static int plat_random(void *b, uint64_t n) { memset(b, 5, n); return 1; }
static int plat_file_write_atomic(const char *p, const void *b, uint64_t n) { (void)p; (void)b; (void)n; return ++writes; }
static uint8_t *plat_file_read(const char *p, uint64_t *n) {
    (void)p;
    if (read_fails > 0) { *n = 0; return NULL; }
    uint8_t *b = malloc(16);
    memcpy(b, &disk, *n = 16);
    return b;
}
static int save_kept(const char *p) { (void)p; return 0; }
@LOAD_UID@
int main(int argc, char **argv) {
    there = atoi(argv[1]), fails = atoi(argv[2]), read_fails = argc > 3 ? atoi(argv[3]) : 0;
    load_uid();
    printf("lo=%d writes=%d\n", (int)(local.lo & 255), writes);
    return 0;
}
"""


def test_an_unreadable_account_does_not_become_a_new_one(tmp_path: Path) -> None:
    src = (FS_HOST.parent / "ov_system.c").read_text(encoding="utf-8")
    (tmp_path / "a.c").write_text(ACCOUNT.replace("@LOAD_UID@", _func(src, "load_uid")), encoding="utf-8")
    exe = tmp_path / "a"
    subprocess.run([CC, "-std=gnu11", "-w", "-fsanitize=address,undefined", str(tmp_path / "a.c"), "-o", str(exe)], check=True)
    out = [subprocess.run([str(exe), *args], capture_output=True, text=True).stdout
           for args in (("1", "0"), ("0", "0"), ("1", "3"), ("1", "1000"), ("1", "0", "3"), ("1", "0", "1000"))]
    assert out == ["lo=7 writes=0\n", "lo=5 writes=1\n", "lo=7 writes=0\n", "FATAL writes=0\n",
                   "lo=7 writes=0\n", "FATAL writes=0\n"]


KEPT = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
enum { PLAT_FS_OK, PLAT_FS_NOT_FOUND, PLAT_FS_EXISTS, PLAT_FS_NOT_EMPTY, PLAT_FS_BUSY, PLAT_FS_ERROR };
enum { PLAT_FS_MISSING = -1, PLAT_FS_FILE, PLAT_FS_DIR, PLAT_FS_LINK };
typedef struct { uint64_t lo, hi; } Uid;
typedef struct PlatFile PlatFile;
static struct { const char *profile; } cfg;
#define rt_config() (&cfg)
static Uid local;
static int writes, list_error;
static void rt_fatal(const char *f, ...) { (void)f; printf("FATAL writes=%d\n", writes); exit(70); }
static void rt_log(const char *f, ...) { (void)f; }
static void need(int c, const char *m) { if (!c) rt_fatal("%s", m); }
static void make_dirs(const char *d) { (void)d; }
static void plat_sleep_ms(uint32_t ms) { (void)ms; }
static int64_t plat_file_size(const char *p) { struct stat s; return stat(p, &s) ? -1 : (int64_t)s.st_size; }
static PlatFile *plat_fs_open(const char *p, int w, int *e) { (void)p; (void)w; *e = PLAT_FS_NOT_FOUND; return NULL; }
static void plat_file_close(PlatFile *f) { (void)f; }
static int plat_random(void *b, uint64_t n) { memset(b, 5, n); return 1; }
static int plat_file_write_atomic(const char *p, const void *b, uint64_t n) { (void)p; (void)b; (void)n; return ++writes; }
static uint8_t *plat_file_read(const char *p, uint64_t *n) {
    FILE *f = fopen(p, "rb");
    uint8_t *b = malloc(64);
    *n = fread(b, 1, 64, f);
    fclose(f);
    return b;
}
static int plat_fs_list(const char *dir, int (*cb)(const char *, int, uint64_t, void *), void *ctx) {
    if (list_error) return PLAT_FS_ERROR;
    DIR *d = opendir(dir);
    if (!d) return errno == ENOENT ? PLAT_FS_NOT_FOUND : PLAT_FS_ERROR;
    for (struct dirent *e; (e = readdir(d));) {
        char p[2300];
        struct stat s;
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        if (!cb(e->d_name, stat(p, &s) || !S_ISDIR(s.st_mode) ? PLAT_FS_FILE : PLAT_FS_DIR, 0, ctx)) break;
    }
    closedir(d);
    return PLAT_FS_OK;
}
@CODE@
int main(int argc, char **argv) {
    cfg.profile = argv[1], list_error = argc > 2;
    load_uid();
    printf("lo=%d writes=%d\n", (int)(local.lo & 255), writes);
    return 0;
}
"""


@pytest.fixture(scope="module")
def account(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = (FS_HOST.parent / "ov_system.c").read_text(encoding="utf-8")
    start = src.index("static int commit_dir(") if "static int commit_dir(" in src else src.index("// Holding account_lock.")
    code = src[start:src.index("// host.h: the save directory", start)]
    top = tmp_path_factory.mktemp("account")
    (top / "k.c").write_text(KEPT.replace("@CODE@", code), encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-w", "-fsanitize=address,undefined", str(top / "k.c"), "-o", str(top / "k")], check=True)
    return top / "k"


@pytest.mark.parametrize("uid", [None, b""], ids=["missing", "empty"])
@pytest.mark.parametrize("kept, stops", [
    ("save/0123/s.sav", True), ("save-tx/ready-0000000001/s.sav", True), ("save-tx/old/s.sav", True), ("save-tx/new/s.sav", True),
    ("save-tx/work/s.sav", False), ("save-backup/2026/s.sav", False), ("save/0123/", False), ("save/0123/empty/", False),
    ("save/0123/a/b/s.sav", True), ("save/notes.txt", False), ("save-tx/ready-notes/s.sav", False),
    ("save/" + "/".join(f"d{i}" for i in range(18)) + "/", True), (None, False)])
def test_a_lost_identity_does_not_hide_a_save(account: Path, tmp_path: Path, uid: bytes | None, kept: str | None, stops: bool) -> None:
    if uid is not None:
        (tmp_path / "account.uid").write_bytes(uid)
    if kept:
        path = tmp_path / kept
        (path if kept.endswith("/") else path.parent).mkdir(parents=True)
        if not kept.endswith("/"):
            path.write_text("x")
    out = subprocess.run([str(account), str(tmp_path)], capture_output=True, text=True).stdout
    assert out == ("FATAL writes=0\n" if stops else "lo=5 writes=1\n")


def test_a_present_identity_loads_and_an_unlistable_profile_stops(account: Path, tmp_path: Path) -> None:
    run = lambda *a: subprocess.run([str(account), str(tmp_path), *a], capture_output=True, text=True).stdout
    assert run("error") == "FATAL writes=0\n"
    (tmp_path / "account.uid").write_bytes(bytes([7] * 16))
    assert run("error") == "lo=7 writes=0\n"


LIST = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
enum { PLAT_FS_OK, PLAT_FS_NOT_FOUND, PLAT_FS_EXISTS, PLAT_FS_NOT_EMPTY, PLAT_FS_BUSY, PLAT_FS_ERROR };
enum { PLAT_FS_MISSING = -1, PLAT_FS_FILE, PLAT_FS_DIR, PLAT_FS_LINK };
#define PLAT_PATH_MAX 1024
#define ps5_opendir opendir
#define ps5_closedir closedir
static int fail_read, fail_stat, stat_errno = EIO;
static struct dirent *ps5_readdir(DIR *d) { return fail_read ? errno = EIO, NULL : readdir(d); }
static int test_stat(const char *p, struct stat *s) { return fail_stat ? errno = stat_errno, -1 : lstat(p, s); }
#define lstat test_stat
#define stat(p, s) test_stat(p, s)
static void normalize_path(const char *p, char *o, size_t n) { snprintf(o, n, "%s", p); }
static int map_fs_err(int e) { return e == ENOENT ? PLAT_FS_NOT_FOUND : e ? PLAT_FS_ERROR : PLAT_FS_OK; }
@FUNC@
static int count(const char *n, int k, uint64_t z, void *c) { (void)n, (void)k, (void)z; return ++*(int *)c; }
int main(int argc, char **argv) {
    (void)argc;
    int n = 0;
    assert(plat_fs_list(argv[1], count, &n) == PLAT_FS_OK && n == 1);
    fail_read = 1;
    assert(plat_fs_list(argv[1], count, &n) == PLAT_FS_ERROR);
    fail_read = 0, fail_stat = 1, stat_errno = EIO;
    assert(plat_fs_list(argv[1], count, &n) == PLAT_FS_ERROR && n == 1);
    stat_errno = ENOENT;
    assert(plat_fs_list(argv[1], count, &n) == PLAT_FS_ERROR && n == 1);
    return 0;
}
"""


def test_the_ps5_listing_reports_what_it_could_not_read(tmp_path: Path) -> None:
    src = (ROOT / "ps5" / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    at = src.index("int plat_fs_list(")
    (tmp_path / "l.c").write_text(LIST.replace("@FUNC@", src[at:src.index("\n}\n", at) + 3]), encoding="utf-8")
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "f").write_text("x")
    subprocess.run([CC, "-std=gnu11", "-w", str(tmp_path / "l.c"), "-o", str(tmp_path / "l")], check=True)
    subprocess.run([str(tmp_path / "l"), str(tmp_path / "dir")], check=True)


def test_a_newer_commit_seen_late_stops_the_start(harness: Path, tmp_path: Path) -> None:
    r = _run(harness, tmp_path, "skipped")
    assert r.returncode == 70 and r.stdout == "FATAL changes=0\n", r.stdout + r.stderr
    assert (tmp_path / "save-tx" / "ready-0000000002" / "s.sav").read_text() == "newest"
    assert (tmp_path / "save-tx" / "ready-0000000001" / "s.sav").read_text() == "middle"


OPEN = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
enum { PLAT_FS_OK, PLAT_FS_NOT_FOUND, PLAT_FS_EXISTS, PLAT_FS_NOT_EMPTY, PLAT_FS_BUSY, PLAT_FS_ERROR };
#define PLAT_PATH_MAX 1024
@STRUCT@
static void normalize_path(const char *p, char *o, size_t n) { snprintf(o, n, "%s", p); }
static int fail;
static int test_fstat(int fd, struct stat *s) { return fail ? errno = EIO, -1 : fstat(fd, s); }
#define fstat test_fstat
@FUNCS@
int main(int argc, char **argv) {
    (void)argc;
    int e = -1;
    assert(plat_fs_open(argv[1], 0, &e));
    assert(!plat_fs_open(argv[2], 0, &e) && e == PLAT_FS_NOT_FOUND);
    assert(!plat_fs_open(argv[3], 0, &e) && e == PLAT_FS_NOT_FOUND);
    fail = 1;
    assert(!plat_fs_open(argv[1], 0, &e) && e == PLAT_FS_ERROR);
    return 0;
}
"""


def test_a_file_that_opens_but_cannot_be_queried_is_not_missing(tmp_path: Path) -> None:
    src = (ROOT / "ps5" / "dkb_platform_ps5.c").read_text(encoding="utf-8")

    def cut(head: str, end: str) -> str:
        i = src.index(head)
        return src[i:src.index(end, i) + len(end)]

    text = OPEN.replace("@STRUCT@", "typedef struct PlatFile PlatFile;\n" + cut("struct PlatFile {", "\n};"))
    text = text.replace("@FUNCS@", cut("static int map_fs_err(int e) {", "\n}") + "\n" + cut("PlatFile *plat_fs_open(", "\n}"))
    (tmp_path / "o.c").write_text(text, encoding="utf-8")
    (tmp_path / "there").write_text("x", encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-w", str(tmp_path / "o.c"), "-o", str(tmp_path / "o")], check=True)
    subprocess.run([str(tmp_path / "o"), str(tmp_path / "there"), str(tmp_path / "absent"), str(tmp_path)], check=True)
