> 🌐 **Language / Idioma:** **English** | [Español](PHASE_1_PLATFORM_HEADLESS.md)

# Phase 1 — PS5 Platform Layer, Memory Manager & Headless `nnMain` Boot

- **Entry Criteria:** Phase 0 passing (`phase-0-verified`) with frozen `vk_caps` tuple and `plat_intr_stop` validated on live console.
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Formal Specification](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Prev: Phase 0](PHASE_0_TOOLCHAIN_SMOKE.en.md) · [Next: Phase 2](PHASE_2_SHADERS_RADV_FRAME.en.md)
- **Rollback Checkpoint:** `phase-1-verified`

---

## 1. Objective & Scope of Phase 1

Fully implement the OS and virtual memory abstraction layer (`ps5/dkb_platform_ps5.c` and `ps5/dkb_mem_ps5.c`) across all 9 API groups defined in `runtime/platform/platform.h` (559 lines), enabling linkage of the upstream CPU/kernel/FS core (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`) and headless `nnMain` boot on PS5 Fat/Slim prior to enabling full Vulkan rendering.

---

## 2. Architecture of `ps5/dkb_platform_ps5.c`

Implements `runtime/platform/platform.h` in full:

1. **Threads, Zen 2 Affinity & Stack Caps (lines 17–43, 82–98):**
   - `platform.h:25` declares `PLAT_STACK_DEFAULT (16u << 20)`. On PS5, where `scePthread` stacks consume Flexible Memory (`720 MiB` total), 25–30 threads would exhaust `~480 MiB` of FMEM before the first scene loads.
   - **Mandatory Rule:** `dkb_platform_ps5.c` caps host worker stacks at **`2 MiB`** and lifted guest thread stacks at **`4 MiB`**; any stack request exceeding `2 MiB` is allocated explicitly in Direct Memory via `scePthreadAttrSetstack`.
   - Implements `plat_thread_new`, `plat_thread_new_ex`, `plat_thread_spawn`, `plat_thread_join`, `plat_thread_join_ns`, `plat_thread_detach`, `plat_thread_affinity`, `plat_cpu_count`, `plat_cpu_usable`, `plat_thread_cpu_ns`, `plat_cpu_cores`, `plat_process_affinity`, `plat_thread_priority*`, `plat_yield`, and `plat_pause` (`_mm_pause()`).
2. **Asynchronous Preemption (`plat_intr_*`, lines 44–60):**
   - `plat_intr_self`, `plat_intr_free`, `plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp)`, `plat_intr_resume(PlatIntr *t, uint64_t to)`.
   - On PS5, the signal handler extracts `ucontext_t->uc_mcontext.mc_rip` and `mc_rsp` (rather than `gregs[REG_RIP]` in `linux.c:208`).
   - Safety toggle: if the console restricts cross-core signal delivery, `async_preempt = 0` in `/data/dkb-ps5/dkb.ini` cleanly disables asynchronous preemption.
3. **Cooperative Fibers (lines 73–81):**
   - `plat_fiber_self`, `plat_fiber_unself`, `plat_fiber_new`, `plat_fiber_switch`, `plat_fiber_free` reusing the x86_64 System V swap sequence (`plat_fiber_swap` from `runtime/platform/linux.c:281-300`, preserving `rbp`, `rbx`, `r12`–`r15`, `mxcsr`, `x87 cw`).
4. **Time, Synchronization & Atomics (lines 100–202):**
   - High-resolution clocks on `sceKernelClockGettime` (`plat_now_ns`, `plat_counter`, `plat_counter_hz`, `plat_timer_1ms`, `plat_sleep_ns`, `plat_wait_ns` with `PLAT_WAIT_LATE_NS = 60000u`, `plat_sleep_ms`).
   - `PlatMutex` (`PLAT_MUTEX_INIT`, non-recursive RW semantics), `PlatCond` (`PLAT_COND_INIT`), `PlatRMutex`, `PlatOnce`, `PlatEvent`, and `__atomic_*` atomics (`PLAT_SC = __ATOMIC_SEQ_CST`).
5. **Filesystem, Per-User Save Data, Locale & Child Processes (lines 299–559):**
   - Implements `plat_file_*`, multi-threaded positional reads `PlatFile` (`plat_file_open`, `plat_file_open_unbuffered`, `plat_file_pread`, `plat_file_map`), and save-data layer `plat_fs_*` for `fs_host.c` targeting `/data/dkb-ps5/saves/user_<uid_hex>/` (isolated per PS5 user via `sceUserServiceGetInitialUser()`).
   - Language/region via `sceSystemServiceParamGetInt` (`plat_ui_language`, `plat_user_locale`).
   - `plat_child_start()` returns `NULL` with `*err = ENOSYS` by default (PS5 lacks `posix_spawn`; dev-only TCP bridge activates strictly when `/data/dkb-ps5/dkb_xlate` starts with `tcp://`).
   - Clean stubs: `plat_clipboard_set` → `0`, `plat_open_folder` → `0`.

---

## 3. Architecture of `ps5/dkb_mem_ps5.c`

```mermaid
flowchart TD
    REQ["Memory request (malloc / plat_mem_reserve / plat_mem_commit)"] --> CHECK{"Size >= 64 KiB or guest reserve < 2^39?"}
    CHECK -->|"No (< 64 KiB)"| FMEM["Flexible Memory (720 MiB total, <= 450 MiB target)"]
    CHECK -->|"Yes (>= 64 KiB or guest VA)"| DMEM["Direct Memory (12,016 MiB total)"]
    DMEM --> PT["Sparse 2-level page table in 2 MiB blocks"]
    PT --> GRAN["Logical 4 KiB permissions -> permissive union on 16 KiB HW page (0x4000)"]
    DMEM --> FLOOR{"Free DMEM < 220 MiB?"}
    FLOOR -->|"Yes"| TRIM["plat_mem_avail() triggers vk_mem_pressure.c + plat_mem_trim()"]
    FLOOR -->|"No"| OK["Commit/mapping granted"]
```

### Strict Memory Subsystem Rules

1. **`--wrap` Redirection to Direct Memory:**
   - The linker wraps `malloc`, `calloc`, `realloc`, `free`, `posix_memalign`, and `aligned_alloc`.
   - Every allocation `>= 64 KiB` is served from a Direct Memory arena allocator (`12,016 MiB`), preserving the `720 MiB` FMEM pool for the OS, `libc`, `2–4 MiB` stacks, and small metadata.
2. **Sparse 2-Level Page Table (Eliminating the `128 MiB` Flat Array):**
   - `linux.c:863` allocates a flat `128 MiB` `pstate` array (`PS_LIMIT / 4096`), consuming ~18% of FMEM.
   - `dkb_mem_ps5.c` replaces `pstate` with a 2-level index in `2 MiB` blocks, allocating descriptors only for actively reserved regions below `2^39`.
3. **Hardware `16 KiB` (`0x4000`) vs Logical `4 KiB` (`0x1000`) Granularity:**
   - `sceKernelMprotect` and `sceKernelMapDirectMemory2` operate at `16 KiB` granularity, and PS5 lacks `userfaultfd` and `PAGEMAP_SCAN`.
   - `mem_freeze` regions in `memory.c` (`2 MiB`) are exact multiples of `16 KiB` and seal directly.
   - For sub-`16 KiB` `plat_mem_protect` calls, `dkb_mem_ps5.c` tracks logical state for each of the four `4 KiB` subpages and applies their most permissive union in hardware (never revoking access to a live neighboring subpage).
   - `plat_mem_access_hook()` returns `0` (`DKB_WB_LAZY=0`) and the 9 Windows-only hooks (`plat_mem_lazy*`, `plat_mem_probe_hooks`, `plat_mem_fault_ret_hook`) are no-ops.
   - `plat_mem_written()` uses `16 KiB` write-protect tracking with an immediate rollback switch to `UINT64_MAX` (safe untracked mode) if fault storms occur.
4. **Mandatory Safety Floor (`DKB_PS5_MEM_FLOOR_MB = 220`):**
   - `plat_mem_avail()` subtracts a fixed `220 MiB` reserve (`mem_avail_reserve_mb = 220`, `mem_commit_reserve_mb = 0`, `has_swap = 0`) to guarantee headroom for RADV command buffers and swapchain without PS5 kernel OOM.

---

## 4. Headless `nnMain` Boot (Base + Update + DLC)

Phase 1 links the lifted guest executable, HOS core (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`), and minimal graphics stubs so the main thread reaches `nnMain` and mounts game content without yet requiring the full RADV pipeline:

- **External Read-Only Layout under `/data/dkb-ps5/game/`:**
  - `base/` — user-supplied base content.
  - `updates/458752/` — update overlay mounted into the HOS virtual filesystem.
  - `dlc/040074a01bf13001/` — DLC package mounted under RomFS/AOC.
- **Persistence:** Verified read/write of HOS metadata and save slots under `/data/dkb-ps5/saves/`.
- **Legal Notice:** Zero files from `base/`, `updates/458752/`, or `dlc/040074a01bf13001/` exist in the `dkb-ps5-recomp` repository.

---

## 5. Exit Gate

Phase 1 passes only when verified on real PS5 Fat/Slim hardware:
- `nnMain` boots headlessly mounting `base + updates/458752 + dlc/040074a01bf13001` without virtual memory aborts or `16 KiB` protection faults.
- FMEM stays `<= 450 MiB / 720 MiB` with all kernel/FS threads active and stacks capped at `2 MiB` / `4 MiB`.
- Stress testing confirms `plat_mem_avail()` honors `DKB_PS5_MEM_FLOOR_MB = 220` and triggers `plat_mem_trim()` without OOM.
- Cooperative fibers (`plat_fiber_*`), RW mutexes, condvars, and HOS saves under `/data/dkb-ps5/saves/` persist across restarts.

---

## 6. Checkpoint & Rollback Protocol

- **Git Tag:** `phase-1-verified`
- **No-Code Mitigation Switches:**
  - Issues in `plat_intr_stop` under multi-threading → set `async_preempt = 0` in `/data/dkb-ps5/dkb.ini`.
  - Overhead in `16 KiB` write tracking → switch `plat_mem_written()` to `UINT64_MAX`.
- **Full Phase 2 → Phase 1 Rollback:** On any Vulkan/RADV regression in Phase 2, reverting to `phase-1-verified` keeps the entire `platform.h` layer, DMEM/FMEM allocator, and headless `nnMain` boot intact.

---

## 7. Empirical Compile & Link Results (`dkb458752` Headless)

Verified on Linux host (`x86_64` → `x86_64-sie-ps5 -march=znver2 -O2`) via `scripts/build_dkb_ps5.py --mode headless` against an external read-only `dkb458752` (`3.2.0`, `base` + `updates/458752` + `dlc/040074a01bf13001`) dump:

- **AArch64 → C Lifting (`dkb-pc-recomp/recomp/gen.py` + `patches-dkb458752.txt`):**
  - `main`: `143,142` lifted functions across `222` chunks (`501 MB` C source, `0` unsupported instructions).
  - `sdk`: `47,908` lifted functions across `50` chunks (`144 MB` C source, `0` unsupported instructions).
  - **Total:** `191,050` functions across `272` chunks (+ `main_table.c`, `sdk_table.c`, and `modules.c`).
- **Cross-Compilation (PS5 SDK `clang`, `-march=znver2 -O2 -DDKB_PS5=1 -D_setjmp=setjmp`):**
  - `275` `.o` objects compiled under `build/dkb458752/obj/` (`272` chunks + `2` tables + `modules.o`).
  - `build/libdkbrt_headless_ps5.a`: `3,691,796` bytes (`3.52 MiB`, `76` TUs compiled against `build/dkb458752/gen/layout.h` and `build/dkb458752/romfs_config.h`).
- **RomFS & DLC Indexes (`build/dkb458752/` and `out/PPSA99200-headless/`):**
  - `romfs-index.bin`: `6,696,727` bytes, `77,383` merged entries (`base`: `75,238` + `updates/458752`: `77,342`; virtual size `9,263,324,736` bytes; SHA-256 `d0168db07f32cf9a9e1ea39562ac17f05ac0606d685c233bfbe1a0a38c8413ec`).
  - `aoc-0/aoc-index.bin` (`dlc/040074a01bf13001`): `608,827` bytes, `7,270` entries.
- **ELF Link, FSELF Signing & Inspection (`ps5-native-tool`):**
  - `llvm-nm -D --undefined-only build/dkb458752/llvm-pie.elf`: `0` unresolved `U` symbols outside `third_party/ps5-sdk/kit/link/exported.txt`.
  - `out/PPSA99200-headless/eboot.bin`: `209,200,554` bytes (`199.51 MiB`), SHA-256 `6c246d2ecc73cf2ba0b07725652f560b3659004046fb235b328073624ad46a81`.
  - `ps5-native-tool self --inspect --file out/PPSA99200-headless/eboot.bin`: `container: signed, plaintext`, `segments: 12`, `authority: 0x3100000000000002`, `digest: 0a5560453f4e0a17c9f9d1833b2745216f0aa1816e0a0a52f9e411bfb1c7e5d8`, **`integrity: valid`**.
  - Complete staged bundle in `out/PPSA99200-headless/` (`eboot.bin`, `sce_module/libc.prx`, `sce_sys/param.json` with `PPSA99200` / `attribute3 = 0x140040` / `flexibleMemorySize = 754974720`, `sce_sys/icon0.png`, `romfs-index.bin`, `aoc-0/aoc-index.bin`).
- **Host Automated Test Suite (`pytest -v`):**
  - `57 passed` (`0` failed, `0` skipped) covering PS5 headers, SDK, `plat_*` (147 symbols), headless runtime, `build_dkb_ps5.py`, FSELF inspection, and naming hygiene (`0` violations).
