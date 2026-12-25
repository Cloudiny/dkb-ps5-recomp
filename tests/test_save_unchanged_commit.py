"""A Commit of unchanged bytes writes nothing on the PS5, and no change to the save slips past one: the real fs_host.c functions."""
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_save_recovery_faults import CC, FS_HOST, HEAD

pytestmark = pytest.mark.skipif(not CC, reason="needs a host C compiler")

SHIM = r"""
#include <fcntl.h>
#include <pthread.h>
#define COPY_CHUNK (1u << 20)
#define FS_R_INVALID_ARGUMENT 1u
#undef assert
#define assert(c) do { if (!(c)) { fprintf(stderr, "line %d: %s\n", __LINE__, #c); _Exit(1); } } while (0)
typedef struct { int fd; } PlatFile;
typedef struct { uint64_t size, volume, file_id; } PlatFileId;
static int written, read_error;                   /* files made by a Commit; reads of save/ that fail */
static PlatFile *file(int fd) { PlatFile *f = fd < 0 ? NULL : malloc(sizeof *f); if (f) f->fd = fd; return f; }
static PlatFile *plat_fs_open(const char *p, int w, int *e) { (void)w; (void)e; return file(open(p, O_RDONLY)); }
static PlatFile *plat_fs_create(const char *p, int *e) { (void)e; written++; return file(open(p, O_CREAT | O_EXCL | O_RDWR, 0644)); }
static void plat_file_close(PlatFile *f) { close(f->fd); free(f); }
static int plat_file_id(PlatFile *f, PlatFileId *i) {
    struct stat s;
    if (fstat(f->fd, &s)) return 0;
    *i = (PlatFileId){(uint64_t)s.st_size, s.st_dev, s.st_ino};
    return 1;
}
static int64_t plat_file_pread(PlatFile *f, void *b, uint32_t n, uint64_t at) { return read_error ? -1 : pread(f->fd, b, n, (off_t)at); }
static int64_t plat_file_pwrite(PlatFile *f, const void *b, uint32_t n, uint64_t at) { return pwrite(f->fd, b, n, (off_t)at); }
static int plat_file_fsync(PlatFile *f) { return !fsync(f->fd); }
static int plat_fs_mkdir(const char *p) { return mkdir(p, 0755) ? PLAT_FS_ERROR : 0; }
static int plat_fs_link(const char *a, const char *b) { (void)a; (void)b; return PLAT_FS_ERROR; }   /* as on the PS5 */
static void plat_fs_sync_dir(const char *p) { (void)p; }
static uint64_t plat_now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static int32_t plat_xchg32(volatile int32_t *p, int32_t v) { return __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST); }
static int64_t plat_xchg64(volatile int64_t *p, int64_t v) { return __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST); }
static int plat_cas32(volatile int32_t *p, int32_t a, int32_t b) { __atomic_compare_exchange_n(p, &a, b, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST); return a; }
static void plat_inc32(volatile int32_t *p) { __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST); }
static void plat_dec32(volatile int32_t *p) { __atomic_sub_fetch(p, 1, __ATOMIC_SEQ_CST); }
typedef pthread_mutex_t PlatMutex;
typedef pthread_cond_t PlatCond;
#define plat_mutex_lock pthread_mutex_lock
#define plat_mutex_unlock pthread_mutex_unlock
#define plat_cond_wait pthread_cond_wait
#define plat_cond_broadcast pthread_cond_broadcast
static pthread_mutex_t tx_lock = PTHREAD_MUTEX_INITIALIZER, pend_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t pend_cv = PTHREAD_COND_INITIALIZER;
static volatile int32_t save_writers, save_dirty, commit_pending;
static volatile int64_t save_changed_ns;
static int32_t save_mut_active;
static int tx_step, tx_dead;
static const char *key;
static const char *cfg_get(const char *n) { return strcmp(n, "DKB_FS_SKIP_UNCHANGED_TREE") ? NULL : key; }
static void (*thread_main)(void *);
static void *thread_go(void *a) { thread_main(a); return NULL; }
static int plat_thread_spawn(void (*f)(void *), void *a, const char *n, int s) {
    (void)n; (void)s;
    pthread_t t;
    thread_main = f;
    return !pthread_create(&t, NULL, thread_go, a) && !pthread_detach(t);
}
"""

MAIN = r"""
static void put(const char *dir, const char *name, const char *text) {   /* the game's own write */
    char p[1300];
    snprintf(p, sizeof p, "%s/%s", dir, name);
    FILE *f = fopen(p, "w");
    assert(f && fputs(text, f) >= 0 && !fclose(f));
}
static int is(const char *dir, const char *name, const char *text) {
    char p[1300], b[64];
    snprintf(p, sizeof p, "%s/%s", dir, name);
    FILE *f = fopen(p, "r");
    if (!f) return !text;
    b[fread(b, 1, sizeof b - 1, f)] = 0;
    fclose(f);
    return text && !strcmp(b, text);
}
static void change(const char *name, const char *text) { save_mut_begin(); put(work_root, name, text); save_mut_end(); }
static int commit(void) {   /* the files it wrote */
    written = 0;
    assert(!save_commit());
    save_wait_commit();
    return written;
}
static volatile int inside;
static void *slow_write(void *a) {
    save_mut_begin();
    __atomic_store_n(&inside, 1, __ATOMIC_SEQ_CST);
    usleep(100000);
    put(work_root, "b.sav", a);
    save_mut_end();
    return NULL;
}
int main(int argc, char **argv) {
    const char *top = argv[1], *what = argv[2];
    key = argc > 3 ? argv[3] : NULL;
    snprintf(save_root, sizeof save_root, "%s/save", top);
    snprintf(tx_root, sizeof tx_root, "%s/save-tx", top);
    snprintf(backup_root, sizeof backup_root, "%s/save-backup", top);
    snprintf(new_root, sizeof new_root, "%s/new", tx_root);
    snprintf(old_root, sizeof old_root, "%s/old", tx_root);
    snprintf(work_root, sizeof work_root, "%s/work", tx_root);
    assert(!mkdir(save_root, 0755) && !mkdir(tx_root, 0755) && !mkdir(backup_root, 0755) && !mkdir(work_root, 0755));
    put(save_root, "a.sav", "one"), put(save_root, "b.sav", "two");
    put(work_root, "a.sav", "one"), put(work_root, "b.sav", "two");
    if (!strcmp(what, "same")) {
        change("b.sav", "two");
        printf("%d\n", commit());
        assert(is(save_root, "a.sav", "one") && is(save_root, "b.sav", "two") && !save_dirty);
    } else if (!strcmp(what, "changed")) {   /* same sizes, a new file, a deleted one: each is saved */
        change("b.sav", "TWO");
        assert(commit() == 2 && is(save_root, "b.sav", "TWO"));
        change("c.sav", "new");
        assert(commit() == 3 && is(save_root, "c.sav", "new"));
        char p[1300];
        snprintf(p, sizeof p, "%s/a.sav", work_root);
        save_mut_begin(), unlink(p), save_mut_end();
        assert(commit() == 2 && is(save_root, "a.sav", NULL));
        change("c.sav", "new");
        assert(commit() == 0);
    } else if (!strcmp(what, "unreadable")) {   /* what cannot be compared is not equal */
        assert(same_tree_bytes(work_root, save_root, NULL));
        read_error = 1;
        assert(!same_tree_bytes(work_root, save_root, NULL));
    } else if (!strcmp(what, "unlistable")) {
        /* plat_fs_list fails for tx_root only: compare it with a copy of itself */
        list_fails = 2;   /* both lists cut short in the same way */
        assert(!same_tree_bytes(tx_root, tx_root, NULL) && same_tree_bytes(tx_root, tx_root, NULL));
    } else if (!strcmp(what, "race")) {   /* a write under way when Commit is called is in that Commit */
        pthread_t t;
        assert(!pthread_create(&t, NULL, slow_write, (void *)"late"));
        while (!__atomic_load_n(&inside, __ATOMIC_SEQ_CST)) usleep(100);
        commit();
        assert(is(save_root, "b.sav", "late"));
        pthread_join(t, NULL);
    } else return 2;
    return 0;
}
"""

NAMES = ["listing_add", "listing_free", "list_dir", "join", "remove_tree", "exists", "move_dir", "name_cmp", "backup_names",
         "rotate_backup", "newest_save", "ready_number", "ready_clean", "swap_in", "copy_file", "same_file", "copy_tree",
         "listed_cmp", "same_inode", "same_tree_bytes", "skip_unchanged_tree", "same_tree", "save_commit_locked",
         "save_mut_begin", "save_mut_end", "save_wait_commit", "commit_run", "commit_main", "save_commit"]


def _func(src: str, name: str) -> str:
    """The definition of a static function, its signature on one line or more."""
    m = re.search(rf"^static [^;{{}}()]*\b{name}\([^;{{}}]*\) \{{.*?(?:\}}$|^\}}$)", src, re.M | re.S)
    assert m, name
    one_line = m.group(0).split("\n", 1)[0]
    return one_line if one_line.endswith("}") else src[m.start():src.index("\n}\n", m.start()) + 3]


@pytest.fixture(scope="module")
def harnesses(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    src = FS_HOST.read_text(encoding="utf-8")
    keep = ("#define MOVE_TRIES", "#define SWAP_TRIES", "#define SAVE_BACKUPS", "#define LIST_TRIES", "static int ready_newer;")
    lines = [l for l in src.splitlines() if l.startswith(keep)]
    out = tmp_path_factory.mktemp("unchanged")
    (out / "t.c").write_text("\n".join([HEAD, SHIM, *lines, *(_func(src, n) for n in NAMES), MAIN]), encoding="utf-8")
    for name, flags in (("ps5", ["-DDKB_PS5"]), ("other", [])):
        subprocess.run([CC, "-std=gnu11", "-O1", "-g", "-w", "-pthread", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", *flags, str(out / "t.c"), "-o", str(out / name)], check=True)
    return {"ps5": out / "ps5", "other": out / "other"}


def _run(exe: Path, *args: str) -> str:
    r = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("build,key,files", [("ps5", [], "0"), ("ps5", ["0"], "2"), ("other", [], "2"), ("other", ["1"], "0")])
def test_equal_bytes_are_not_written_again(harnesses, tmp_path: Path, build: str, key: list[str], files: str) -> None:
    assert _run(harnesses[build], str(tmp_path), "same", *key) == files


@pytest.mark.parametrize("what", ["changed", "unreadable", "unlistable", "race"])
def test_every_change_is_saved(harnesses, tmp_path: Path, what: str) -> None:
    _run(harnesses["ps5"], str(tmp_path), what)
