# Phase 1: PS5 Platform, Memory & Headless `nnMain` Implementation Plan

**Goal:** Implement the complete PS5 `platform.h` OS/memory abstraction (`ps5/dkb_platform_ps5.c`, `ps5/dkb_mem_ps5.c`), cross-compile the non-Vulkan core runtime of `dkb-pc-recomp` into `build/libdkbrt_headless_ps5.a`, and lift, cross-compile, link, and sign a headless `nnMain` FSELF (`out/PPSA99200/eboot.bin`) for `dkb458752` (base + update `458752` + DLC `040074a01bf13001`).

**Architecture:**
Phase 1 bridges `dkb-pc-recomp/runtime/` (Layer 1, unmodified upstream) to PS5 Fat/Slim hardware (`x86_64-sie-ps5`, `attribute3 = 0x140040`) through isolated headers (`build/ps5-headers/` + `ps5/include/{SDL3,vpx}/`), a native PS5 platform/memory layer (`12,016 MiB` DMEM, `720 MiB` FMEM `<= 450 MiB`, `2 MiB`/`4 MiB` stack caps, `16 KiB` hardware pages, `2 MiB` sparse 2-level page table, `DKB_PS5_MEM_FLOOR_MB = 220`), and minimal headless stubs (`gfx_null.c` + `ps5/dkb_headless_stubs.c`) so the lifted `main` + `sdk` modules link into a valid signed `eboot.bin` without Phase 2/3 Vulkan WSI, DualSense, or media backends.

```mermaid
flowchart TD
    EXT["External Dump (Read-Only): base + updates/458752 + dlc/040074a01bf13001"] --> GEN["recomp/gen.py -> build/dkb458752/generated (main + sdk)"]
    EXT --> IDX["romfs-index.bin + aoc-0/aoc-index.bin + romfs_config.h"]
    HDR["Task 1: build/ps5-headers/ + ps5/include/{SDL3,vpx}/"] --> RT["Task 3: build/libdkbrt_headless_ps5.a"]
    PLAT["Task 2: dkb_platform_ps5.c + dkb_mem_ps5.c (147 plat_* APIs)"] --> RT
    STUB["dkb_headless_stubs.c + gfx_null.c + nvn2_lower.cpp"] --> RT
    GEN --> LINK["Task 4: ld.lld + ps5-dkb.ld + exported.txt check"]
    IDX --> LINK
    RT --> LINK
    LINK --> FSELF["out/PPSA99200/eboot.bin (ps5-native-tool self --sign, integrity: valid)"]
```

**Tech Stack:** `clang 23.1.5` (`-target x86_64-sie-ps5 -march=znver2`), `ld.lld`, `llvm-ar`, `llvm-nm`, `ps5-native-tool`, `ninja`, Python 3.12+ / `pytest`, `third_party/ps5-sdk/`, `../dkb-pc-recomp` (`v0.5.2` @ `06a12b7`).

**Spec:**
- `/home/saul/Projects/dkb-ps5-recomp/docs/superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md`
- `/home/saul/Projects/dkb-ps5-recomp/docs/phases/PHASE_1_PLATFORM_HEADLESS.md`
- `/home/saul/Projects/dkb-ps5-recomp/docs/ps5_vk_caps.json` (`UMA_ZERO_COPY_OK`, `shadow_on = 0`, `align = 16384`)

**Tier:** Tier 2 Coupled

## Global Constraints

1. **Branch & Rollback:** Execute all commits on branch `feat/phase-1-platform-headless` branched from `phase-0-verified`. Tag `phase-1-verified` only after Task 4 verification passes.
2. **Hard Naming Hygiene:** Zero word-boundary occurrences of legacy non-DKB tokens banned by `tests/test_naming_hygiene.py`. Run `pytest tests/test_naming_hygiene.py -v` at every task gate.
3. **Zero Host `/usr/include` Exposure:** Never pass `-I/usr/include` or `-isystem /usr/include` to `x86_64-sie-ps5` clang invocations. Stage only explicit headers under `build/ps5-headers/` and `ps5/include/`.
4. **Zero Copyrighted Assets in Git:** External dump `/mnt/Games/Juegos/Switch 2/DonkeyKongBananza/` is read-only; all derived outputs (`build/dkb458752/`, `out/`) stay strictly inside `.gitignore`d directories.
5. **Memory & Stack Discipline:** Enforce `DKB_PS5_HOST_STACK_B = 2 MiB`, `DKB_PS5_GUEST_STACK_B = 4 MiB`, `DKB_PS5_MEM_FLOOR_MB = 220`, `has_swap = 0`, `16 KiB` hardware page alignment, and `--wrap` routing `>= 64 KiB` allocations to DMEM.
6. **Zero Placeholders:** Every script, C/C++ unit, linker rule, and pytest assertion is concrete and runnable.

---

### Task 1: Isolated Third-Party & PS5 Shim Headers

**Files:**
- Create: `scripts/setup_ps5_headers.py`
- Create: `ps5/include/SDL3/SDL.h`
- Create: `ps5/include/SDL3/SDL_vulkan.h`
- Create: `ps5/include/SDL3/SDL_clipboard.h`
- Create: `ps5/include/vpx/vpx_decoder.h`
- Create: `ps5/include/vpx/vp8dx.h`
- Create: `tests/test_ps5_headers.py`

**Interfaces:**
- **Consumes:** Host headers `/usr/include/vulkan`, `/usr/include/vk_video`, `/usr/include/opus`, `/usr/include/zstd.h`, and `vk_mem_alloc.h` (`/usr/include/vma/vk_mem_alloc.h` or `../dkb-pc-recomp/toolchain/vma/vk_mem_alloc.h`); upstream `#include` contracts from `../dkb-pc-recomp/runtime/{audio_mixer.c,input.c,gfx_window_sdl.c,input_sdl.c,ui/menu_sdl.cpp,platform/linux.c,ov_movie.c,ov_codec.c,ov_zstd.c,resolution.c}`.
- **Produces:** Isolated `build/ps5-headers/` directory (containing only `vulkan`, `vk_video`, `opus`, `zstd.h`, `vma/vk_mem_alloc.h`) and clean `GPL-3.0-or-later` PS5 shim headers under `ps5/include/SDL3/` and `ps5/include/vpx/`.

- [ ] **Step 1: Write failing header isolation & ABI compile test (`tests/test_ps5_headers.py`)**
  Verify `setup_ps5_headers.stage_headers(out_dir)` creates ONLY `{vulkan, vk_video, opus, zstd.h, vma/vk_mem_alloc.h}` (rejecting `/usr/include/stdio.h` or other host headers), and compile a probe `.c` + `.cpp` (`-std=c++20`) using `third_party/ps5-sdk/tools/bin/clang -target x86_64-sie-ps5` with `-isystem build/ps5-headers -isystem ps5/include` that exercises:
  - `VK_NO_PROTOTYPES` + `<vulkan/vulkan.h>`, `<vma/vk_mem_alloc.h>`, `<opus/opus.h>`, `<zstd.h>` (`ZSTD_STATIC_LINKING_ONLY`)
  - `<SDL3/SDL.h>`, `<SDL3/SDL_vulkan.h>`, `<SDL3/SDL_clipboard.h>`: `SDL_INIT_AUDIO`, `SDL_INIT_GAMEPAD`, `SDL_INIT_VIDEO`, `SDL_AudioSpec`, `SDL_AUDIO_F32`, `SDL_AudioStream`, `SDL_Gamepad`, `SDL_GamepadButton` (`SOUTH`..`TOUCHPAD`), `SDL_GamepadAxis`, `SDL_GamepadSensorType`, `SDL_JoystickID`, `SDL_GUID`, `SDL_Event`, `SDL_Scancode`, `SDL_Window`, `SDL_SetClipboardText`, `SDL_Vulkan_GetInstanceExtensions`, `SDL_Vulkan_CreateSurface`
  - `<vpx/vpx_decoder.h>`, `<vpx/vp8dx.h>`: `vpx_codec_ctx_t`, `vpx_codec_iface_t`, `vpx_codec_dec_cfg_t`, `vpx_codec_iter_t`, `vpx_image_t`, `VPX_CODEC_OK`, `VPX_PLANE_Y/U/V`, `vpx_codec_vp9_dx`, `vpx_codec_dec_init`, `vpx_codec_decode`, `vpx_codec_get_frame`, `vpx_codec_destroy`, `vpx_codec_error_detail`.
- [ ] **Step 2: Run test to verify RED**
  ```bash
  pytest tests/test_ps5_headers.py -v
  ```
  Expected: `FAIL` (`ModuleNotFoundError: No module named 'setup_ps5_headers'`).
- [ ] **Step 3: Implement `scripts/setup_ps5_headers.py` and PS5 shim headers (`ps5/include/SDL3/*.h`, `ps5/include/vpx/*.h`)**
  - `scripts/setup_ps5_headers.py`: stages symlinks/copies for `vulkan`, `vk_video`, `opus`, `zstd.h`, and `vma/vk_mem_alloc.h` into `build/ps5-headers/` after verifying each exists; never links `/usr/include` root.
  - `ps5/include/SDL3/{SDL.h,SDL_vulkan.h,SDL_clipboard.h}` and `ps5/include/vpx/{vpx_decoder.h,vp8dx.h}`: clean `SPDX-License-Identifier: GPL-3.0-or-later` declarations matching every type, enum, macro, and prototype consumed by `dkb-pc-recomp/runtime/`.
- [ ] **Step 4: Run tests and naming hygiene to verify GREEN**
  ```bash
  python3 scripts/setup_ps5_headers.py --out build/ps5-headers
  pytest tests/test_ps5_headers.py tests/test_naming_hygiene.py -v
  ```
  Expected: All assertions `PASS` (cross-compiled `.c` + `.cpp` probes succeed with `-Wall -Wextra -Werror` and zero `/usr/include` flags).
- [ ] **Step 5: Atomic commit**
  ```bash
  git add scripts/setup_ps5_headers.py ps5/include/SDL3 ps5/include/vpx tests/test_ps5_headers.py
  git commit -m "build(ps5): stage isolated third-party headers and SDL3/vpx shims"
  ```

---

### Task 2: Complete PS5 Platform & Memory Layer (`147` `plat_*` APIs)

**Files:**
- Modify: `ps5/dkb_plat_ps5.h` (extend with async preempt toggle, `2 MiB`/`4 MiB` stack helpers, profile path helper, DMEM `--wrap` stats)
- Modify: `ps5/dkb_mem_ps5.c` (preserve Phase 0 `dkb_mem_query_arena` / `dkb_mem_avail_floor_ok`; add full virtual memory & DMEM/FMEM `--wrap` allocator)
- Create: `ps5/dkb_platform_ps5.c`
- Create: `tests/test_dkb_platform_ps5.py`

**Interfaces:**
- **Consumes:** `../dkb-pc-recomp/runtime/platform/platform.h`, `third_party/ps5-sdk/kit/sdk/target/include/ps5platform/{kernel,memory,klog}.h`, `<x86/ucontext.h>`, `<pthread.h>`, `libSceUserService`, `libSceSystemService`, `third_party/ps5-sdk/kit/link/exported.txt`.
- **Produces:** All 147 non-common/non-inline `plat_*` implementations required alongside `../dkb-pc-recomp/runtime/platform/common.c`:
  - **Memory (`ps5/dkb_mem_ps5.c`):**
    - DMEM arena (`12,016 MiB`) + `--wrap={malloc,calloc,realloc,free,posix_memalign,aligned_alloc,memalign,malloc_usable_size,reallocf,reallocarray}` routing allocations `>= 64 KiB` to DMEM (`sceKernelAllocateDirectMemory` / `sceKernelMapDirectMemory`) and `< 64 KiB` to FMEM (`__real_*` / `libps5platform.a` small-block allocator) keeping FMEM `<= 450 MiB / 720 MiB`.
    - 2-level sparse page table over `RT_ADDRESS_LIMIT` (`1ULL << 39`, `262,144` `2 MiB` L1 slots -> `512` `4 KiB` subpages each, eliminating the `128 MiB` flat `pstate` mapping).
    - `16 KiB` (`PS5_KERNEL_PAGE_SIZE = 0x4000`) hardware granularity for `plat_mem_reserve`, `plat_mem_reserve_in`, `plat_mem_alloc`, `plat_mem_commit`, `plat_mem_decommit`, `plat_mem_protect` (permissive union of the 4 `4 KiB` subpages in each `16 KiB` block via `sceKernelMprotect`), `plat_mem_state`, `plat_mem_written` (`16 KiB` write-protect or safe `UINT64_MAX` untracked toggle), `plat_mem_prewrite`, `plat_mem_seal` (`0`), `plat_mem_access_hook() = 0`, `plat_mem_fault_hook` (`SIGSEGV` demand-commit & `mc_err` write-fault handler), 9 Windows-only `plat_mem_lazy*`/`plat_mem_probe_hooks`/`plat_mem_fault_ret_hook` no-ops, `plat_aligned_alloc`/`free`, `plat_mem_read`/`readable`, `plat_crash_hook`/`dump`.
    - `plat_mem_avail()` calling `ps5_memory_query()`, subtracting `DKB_PS5_MEM_FLOOR_MB = 220`, and reporting `has_swap = 0`; `plat_mem_trim()` trimming idle DMEM arena spans.
  - **Threads, Fibers, Intr, Time, Locks, FS, Process (`ps5/dkb_platform_ps5.c`):**
    - `plat_thread_*` capping host stacks at `2 MiB` (`DKB_PS5_HOST_STACK_B`) and guest stacks at `4 MiB` (`DKB_PS5_GUEST_STACK_B`) via `scePthreadAttrSetstacksize` (with DMEM-backed `scePthreadAttrSetstack` if an explicit stack exceeds cap), Zen 2 affinity (`scePthreadSetaffinity`, `scePthreadGetaffinity`, `plat_cpu_count() = 8`, `plat_cpu_usable()`, `plat_cpu_cores()`).
    - `plat_fiber_*` using `plat_fiber_swap` System V AMD64 asm + `16 KiB` guard-paged fiber stacks (and `<ucontext.h>` fallback hook).
    - `plat_intr_*` reading/writing `ucontext_t->uc_mcontext.mc_rip` / `mc_rsp` with `async_preempt = 0` safe toggle (`dkb_ps5_set_async_preempt`).
    - Clocks via `sceKernelClockGettime` / `clock_gettime`, RW `PlatMutex` / `PlatCond` over `pthread_rwlock_*` / `pthread_cond_*` / `scePthread*` (zero-initialized lazy init via atomic CAS), `plat_child_start` cleanly returning `NULL` with `*err = ENOENT` (offline shaders), `libSceUserService` (`sceUserServiceInitialize`, `sceUserServiceGetInitialUser`) resolving `/data/dkb-ps5/saves/user_<uid>/`, `sceSystemServiceParamGetInt` for `plat_ui_language`/`plat_user_locale`, and `klog` (`sceKernelDebugOutText`) + `/data/dkb-ps5/logs/dkb.log` tee.

- [ ] **Step 1: Write failing symbol-coverage & cross-compile/link test (`tests/test_dkb_platform_ps5.py`)**
  - Parse `../dkb-pc-recomp/runtime/platform/platform.h` to extract every non-inline, non-`common.c` `plat_*` declaration (verifying the exact 147 symbols).
  - Compile `ps5/dkb_platform_ps5.c`, `ps5/dkb_mem_ps5.c`, and `../dkb-pc-recomp/runtime/platform/common.c` with `clang -target x86_64-sie-ps5 -march=znver2 -I ../dkb-pc-recomp/runtime -I ps5 -isystem build/ps5-headers -isystem ps5/include -Werror`.
  - Run `llvm-nm --defined-only -g` on the compiled objects and assert `missing_plat == set()`, `dkb_mem_query_arena` and `dkb_mem_avail_floor_ok` remain defined, and a test ELF links cleanly with `ld.lld` against `kit/link/exported.txt` (zero unexported `U` imports, zero duplicate `--wrap` symbol errors against `libps5platform.a`).
- [ ] **Step 2: Run test to verify RED**
  ```bash
  pytest tests/test_dkb_platform_ps5.py -v
  ```
  Expected: `FAIL` (`ps5/dkb_platform_ps5.c` missing / unimplemented `plat_*` symbols).
- [ ] **Step 3: Implement `ps5/dkb_plat_ps5.h`, `ps5/dkb_mem_ps5.c`, and `ps5/dkb_platform_ps5.c`**
  Implement all 147 `plat_*` APIs cleanly under `SPDX-License-Identifier: GPL-3.0-or-later`, honoring `kit.json` `--wrap`/`--defsym` rules and FreeBSD/PS5 `ucontext_t` (`mc_rip`, `mc_rsp`, `mc_err`) + `16 KiB` page alignment.
- [ ] **Step 4: Run tests and naming hygiene to verify GREEN**
  ```bash
  pytest tests/test_dkb_platform_ps5.py tests/test_naming_hygiene.py -v
  ```
  Expected: `PASS` (`0` compiler warnings, `147/147` non-common/non-inline `plat_*` symbols + `common.c` symbols present via `llvm-nm`, clean `ld.lld` link check against `exported.txt`).
- [ ] **Step 5: Atomic commit**
  ```bash
  git add ps5/dkb_plat_ps5.h ps5/dkb_mem_ps5.c ps5/dkb_platform_ps5.c tests/test_dkb_platform_ps5.py
  git commit -m "feat(ps5): implement complete platform.h OS and DMEM/FMEM memory layer"
  ```

---

### Task 3: Cross-Compile Headless Core Runtime (`build/libdkbrt_headless_ps5.a`)

**Files:**
- Create: `scripts/build_runtime_ps5.py`
- Create: `ps5/dkb_headless_stubs.c`
- Create: `tests/test_runtime_headless.py`

**Interfaces:**
- **Consumes:** `../dkb-pc-recomp/runtime/*.c` (excluding Windows `*_win.*`, `win32.c`, `dkb.rc`, `darwin.c`, `linux.c`, `renhdrum_recomp_bridge.c`, SDL window/input `*_sdl.*`, Vulkan `vk_*.c`, and `INSTALL_SIDE` `{romfs.c, patches.c, ov_zstd.c}` which compile per-install in Task 4), `../dkb-pc-recomp/runtime/nvn2_lower.cpp` (`-std=c++20`, `-I ../dkb-pc-recomp/runtime/third_party/eglantine`), `../dkb-pc-recomp/runtime/platform/common.c`, `ps5/dkb_platform_ps5.c`, `ps5/dkb_mem_ps5.c`, `ps5/dkb_headless_stubs.c`.
- **Produces:** `build/libdkbrt_headless_ps5.a` + `build/libdkbrt_headless_ps5.symbols.txt` (full `llvm-nm` symbol catalog), where `ps5/dkb_headless_stubs.c` provides clean Phase 1 headless implementations for:
  - `gfx_vulkan_backend` (minimal stub `GfxBackend` so `gfx_null.c:34` links; `DKB_GPU=null` selects `gfx_null_backend`)
  - `wsys_*` (`gfx_wsys.h`), `gfx_window_vk_*` (`vk.h`), `gfx_window_{dpi,monitor_size,apply_settings,toggle_fullscreen,request_close,present_mode,refresh_hz}`
  - `ikb_*` (`input_wsys.h`), `input_{key_char,flight_key,cursor_suspend,cursor_released}`
  - `menu_*` (`ui/menu.h`), `vk_boot_splash*` / `splash_*` / `vk_driver_env_apply` / `vk_backend_selftest`
  - `SDL_*` audio/gamepad/event/clipboard symbols and `vpx_codec_*` symbols (clean no-op/error stubs until Phase 2/3 backends replace them).

- [ ] **Step 1: Write failing runtime archive build & symbol catalog test (`tests/test_runtime_headless.py`)**
  - Invoke `scripts/build_runtime_ps5.py --out build` (or import `build_runtime_archive()`).
  - Assert `build/libdkbrt_headless_ps5.a` exists and is non-empty.
  - Run `llvm-nm --defined-only -g build/libdkbrt_headless_ps5.a` and verify required core runtime symbols are defined (`main`, `rt_boot`, `mem_init`, `kern_init`, `fs_init`, `nvn2_lower`, `nvn2_origin`, `gfx_null_backend`, `gfx_backend`, `hostfn_override`, `plat_thread_new`, `plat_mem_reserve`) and zero undefined `plat_*` symbols remain (`U plat_*`).
- [ ] **Step 2: Run test to verify RED**
  ```bash
  pytest tests/test_runtime_headless.py -v
  ```
  Expected: `FAIL` (`scripts/build_runtime_ps5.py` not found).
- [ ] **Step 3: Implement `ps5/dkb_headless_stubs.c` and `scripts/build_runtime_ps5.py`**
  - `scripts/build_runtime_ps5.py`: cross-compiles all non-Vulkan `../dkb-pc-recomp/runtime/` core C sources (`-O2 -fno-strict-aliasing -target x86_64-sie-ps5 -march=znver2 -femulated-tls -fno-plt -fno-stack-protector -fdenormal-fp-math=ieee -ffp-contract=off`), `nvn2_lower.cpp` (`-std=c++20 -I ../dkb-pc-recomp/runtime/third_party/eglantine`), `platform/common.c`, `ps5/dkb_platform_ps5.c`, `ps5/dkb_mem_ps5.c`, and `ps5/dkb_headless_stubs.c` via `ninja`, archives into `build/libdkbrt_headless_ps5.a` with `llvm-ar rcs`, and writes `build/libdkbrt_headless_ps5.symbols.txt`.
  - Keep `#ifdef __PS5__` or `-D__PS5__` cleanly scoped; never pass `/usr/include`.
- [ ] **Step 4: Run tests and naming hygiene to verify GREEN**
  ```bash
  python3 scripts/build_runtime_ps5.py
  pytest tests/test_runtime_headless.py tests/test_naming_hygiene.py -v
  ```
  Expected: `PASS` (`0` compile errors, `build/libdkbrt_headless_ps5.a` archived and symbol-verified).
- [ ] **Step 5: Atomic commit**
  ```bash
  git add scripts/build_runtime_ps5.py ps5/dkb_headless_stubs.c tests/test_runtime_headless.py
  git commit -m "build(ps5): cross-compile non-Vulkan core runtime into libdkbrt_headless_ps5.a"
  ```

---

### Task 4: Lift & Cross-Compile Real DKB (`dkb458752`) + RomFS/DLC Indexer + Headless `nnMain` FSELF

**Files:**
- Modify: `ps5/ps5-dkb.ld` (preserve `dkb_ovr` and `dkb_obs` sections with `KEEP` + `__start_dkb_ovr`/`__stop_dkb_ovr` and `__start_dkb_obs`/`__stop_dkb_obs` so `HOST_OVERRIDE`/`HOST_OBSERVER` tables survive `--gc-sections`)
- Create: `scripts/build_dkb_ps5.py`
- Create: `tests/test_dkb_headless_link.py`
- Modify: `docs/phases/PHASE_1_PLATFORM_HEADLESS.md` (append empirical Phase 1 build, symbol, RomFS/AOC index, and FSELF verification results)

**Interfaces:**
- **Consumes:**
  - Read-only external dump `/mnt/Games/Juegos/Switch 2/DonkeyKongBananza/` (`base/`, `updates/458752/`, `dlc/040074a01bf13001/`)
  - `../dkb-pc-recomp/tools/data/expected-dkb458752.json` (`title_id: "040074A01BF12000"`, `display_version: "3.2.0"`, `exefs_sha256` for `main`, `sdk`, `rtld`, `main.npdm`)
  - `../dkb-pc-recomp/recomp/gen.py` and `../dkb-pc-recomp/tools/romfs_index.py`
  - `build/libdkbrt_headless_ps5.a`, `../dkb-pc-recomp/runtime/{romfs.c,patches.c,ov_zstd.c}`, `ps5/ps5-dkb.ld`, `third_party/ps5-sdk/kit/link/exported.txt`, `third_party/ps5-sdk/tools/bin/{clang,ld.lld,llvm-nm,ps5-native-tool}`
- **Produces:**
  - Gitignored `build/dkb458752/` (`exefs/`, `generated/`, `modules.c`, `romfs-index.bin`, `romfs_config.h`, `aoc-0/aoc-index.bin`, `build.ninja`, `llvm-pie.elf`, `eboot.elf.new`, `dkb.map`)
  - Signed headless FSELF `out/PPSA99200/eboot.bin` (`ps5-native-tool self --inspect` → `integrity: valid`) + `out/PPSA99200/{sce_module/libc.prx,sce_sys/param.json,sce_sys/icon0.png,romfs-index.bin,aoc-0/aoc-index.bin}`.

- [ ] **Step 1: Write failing end-to-end headless DKB build & FSELF verification test (`tests/test_dkb_headless_link.py`)**
  - Test helper functions cleanly (unit tests for `modules.c` generation, `expected-dkb458752.json` SHA-256 validation, RomFS/DLC index generation, `exported.txt` dynamic-import check) AND verify the full `build_dkb_ps5.py` artifact gate when external dump exists:
    - `build/dkb458752/generated/{layout.json,layout.h,main/main_table.c,sdk/sdk_table.c}` exist and `main` + `sdk` function counts match ~180k functions.
    - `build/dkb458752/romfs-index.bin`, `build/dkb458752/romfs_config.h`, and `build/dkb458752/aoc-0/aoc-index.bin` exist with valid headers.
    - `llvm-nm -D --undefined-only build/dkb458752/llvm-pie.elf` has zero unexported `U` symbols outside `third_party/ps5-sdk/kit/link/exported.txt`.
    - `ps5-native-tool self --inspect --file out/PPSA99200/eboot.bin` reports `valid` (no `invalid`).
- [ ] **Step 2: Run test to verify RED**
  ```bash
  pytest tests/test_dkb_headless_link.py -v
  ```
  Expected: `FAIL` (`ModuleNotFoundError: No module named 'build_dkb_ps5'`).
- [ ] **Step 3: Update `ps5/ps5-dkb.ld` and implement `scripts/build_dkb_ps5.py`**
  - In `ps5/ps5-dkb.ld`: preserve `dkb_ovr` and `dkb_obs` sections (`KEEP(*(dkb_ovr))`, `KEEP(*(dkb_obs))`) with `__start_dkb_ovr`/`__stop_dkb_ovr` and `__start_dkb_obs`/`__stop_dkb_obs` so `--gc-sections` retains `HOST_OVERRIDE` entries inside `libdkbrt_headless_ps5.a`.
  - In `scripts/build_dkb_ps5.py`:
    1. Read `/mnt/Games/Juegos/Switch 2/DonkeyKongBananza/` (`base/`, `updates/458752/`, `dlc/040074a01bf13001/`) strictly read-only; stage/verify `exefs/` SHA-256 against `expected-dkb458752.json`; generate `romfs-index.bin` + `romfs_config.h` (base + update `458752` overlay manifest) and `aoc-0/aoc-index.bin` (DLC `040074a01bf13001`) into `build/dkb458752/`.
    2. Invoke `../dkb-pc-recomp/recomp/gen.py --exefs build/dkb458752/exefs --out build/dkb458752/generated --modules main,sdk`.
    3. Emit `build/dkb458752/modules.c` (default console paths `/data/dkb-ps5/game/exefs`, `/data/dkb-ps5/game/romfs`, `/data/dkb-ps5/saves`, `rt_game_version = 0`, `rt_game_target = "dkb458752"`, `rt_game_display = "3.2.0"`) and `build/dkb458752/build.ninja`.
    4. Cross-compile all lifted `main` + `sdk` chunks (`-target x86_64-sie-ps5 -march=znver2 -O2 -fno-strict-aliasing -Wno-return-type -Wno-unused-label -fvisibility=hidden -femulated-tls -fno-plt -fno-stack-protector -fdenormal-fp-math=ieee -ffp-contract=off`) plus `romfs.c`, `patches.c`, `ov_zstd.c`, `modules.c` via `ninja`.
    5. Link `build/dkb458752/llvm-pie.elf` with `kit/obj/app_crt.o`, lifted objects, `INSTALL_SIDE` + `modules.o`, `--whole-archive build/libdkbrt_headless_ps5.a --no-whole-archive`, `ps5/ps5-dkb.ld`, `kit.json` link flags (`--wrap=...`, `--defsym=...`), `libc++.a`, `libps5platform.a`, SDK `.so`s; resolve weak unexported symbols; assert zero unresolved `U` imports against `exported.txt`.
    6. Run `ps5-native-tool link` → `ps5-native-tool self --sign --magic 0x1D3D154F` → `out/PPSA99200/eboot.bin` and verify with `ps5-native-tool self --inspect`.
- [ ] **Step 4: Run full build, tests, and naming hygiene to verify GREEN**
  ```bash
  python3 scripts/build_dkb_ps5.py --game-dir "/mnt/Games/Juegos/Switch 2/DonkeyKongBananza"
  pytest tests/test_ps5_headers.py tests/test_dkb_platform_ps5.py tests/test_runtime_headless.py tests/test_dkb_headless_link.py tests/test_naming_hygiene.py -v
  ```
  Expected: `PASS` across all 5 test suites, `out/PPSA99200/eboot.bin` signed and `integrity: valid`.
- [ ] **Step 5: Update `docs/phases/PHASE_1_PLATFORM_HEADLESS.md` and commit**
  Document empirical Phase 1 results (lifted `main`/`sdk` function counts, `libdkbrt_headless_ps5.a` symbol count, `romfs-index.bin` + `aoc-0/aoc-index.bin` entry counts, `eboot.bin` size and `self --inspect` output, plus note hardware PS5 boot test pending console deploy).
  ```bash
  git add ps5/ps5-dkb.ld scripts/build_dkb_ps5.py tests/test_dkb_headless_link.py docs/phases/PHASE_1_PLATFORM_HEADLESS.md
  git commit -m "feat(ps5): lift dkb458752 and link signed headless nnMain FSELF"
  ```

---

## Verification Commands Summary

| Task | Verification Command | Gate Criteria |
|---|---|---|
| Task 1 | `python3 scripts/setup_ps5_headers.py --out build/ps5-headers && pytest tests/test_ps5_headers.py tests/test_naming_hygiene.py -v` | Only 5 allowed third-party entries in `build/ps5-headers/`, C + C++20 PS5 probe compiles with zero `/usr/include` exposure, zero hygiene violations |
| Task 2 | `pytest tests/test_dkb_platform_ps5.py tests/test_naming_hygiene.py -v` | 147/147 non-common/non-inline `plat_*` symbols defined via `llvm-nm`, clean PS5 ELF link against `exported.txt` and `libps5platform.a` |
| Task 3 | `python3 scripts/build_runtime_ps5.py && pytest tests/test_runtime_headless.py tests/test_naming_hygiene.py -v` | `build/libdkbrt_headless_ps5.a` builds with 0 errors, `nvn2_lower.cpp` + `gfx_null.c` + `platform/common.c` + PS5 platform symbols archived |
| Task 4 | `python3 scripts/build_dkb_ps5.py --game-dir "/mnt/Games/Juegos/Switch 2/DonkeyKongBananza" && pytest tests/ -v` | ~180k `main` + `sdk` functions lifted & cross-compiled (`-O2`), RomFS + DLC indexed, 0 unexported `U` imports, `out/PPSA99200/eboot.bin` `integrity: valid` |
