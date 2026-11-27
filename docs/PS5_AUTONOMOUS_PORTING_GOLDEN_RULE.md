> 🌐 **Language / Idioma:** **English** | [Español](PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md)

# Golden Rule: Switch 1 & Switch 2 → PS5 Autonomous Porting Playbook

**Scope:** Standard engineering and real-console verification protocol for all native PlayStation 5 (Fat / Slim / Pro) static recompilation ports of Nintendo Switch 1 and Switch 2 titles.
**Status:** Proven in production on real PS5 hardware (`RADV NAVI21`, Vulkan 1.4, FW 13.40/13.59) achieving native 60 FPS 3D gameplay, 0 offline shader misses, and full visual/input autonomy.

---

## 1. Non-Negotiable Architecture & Legal Rules

1. **Upstream Immutability:** Never modify the upstream PC recompilation repo. All PS5 platform layers, shims, branding overrides, and build scripts live strictly in the PS5 port repository.
2. **Zero Copyrighted Assets in Git or Release Bundles:**
   - Never commit or bundle game dumps (`exefs`, `romfs`, `romfs.bin`), keys, pre-translated game shaders, or copyrighted cover/logo artwork (`icon0.png`, `pic0.png`, `pic1.png`) into Git or AppImage releases.
   - Generate clean procedural artwork by default, and expose optional user-supplied Cover/Logo pickers + framing controls (zoom, pan, logo scale/offset) in the Builder CLI & GUI.
3. **Never Touch Console Update-Block Settings:** Never ask the console owner to revert modified `NP Environment` or update blockers. Use local LAN tooling (`ftpsrv` + Orbit Play helper).
4. **Never Store Secrets in Git:** Keep FTP/Orbit Play tokens strictly outside repositories (e.g., `~/.orbit-play-token.json`, `chmod 600`) and never echo credentials into logs or Markdown files.
5. **Save-Safe Deployment Always:** `/data/<port>/saves/` is strictly read-only/protected during every automated FTP deploy. Never overwrite or purge user saves.

---

## 2. Core PS5 Platform & RADV Hardware Rules (Learned the Hard Way)

### 2.1 Virtual Memory & Lazy Demand-Commit (`dkb_mem_ps5.c`)
- **Use True Lazy 64 KiB DMEM Demand-Commit:** Eagerly backing every `plat_mem_commit()` burns 9+ GiB of PS5 DMEM on untouched guest zero pages and causes RADV OOM crashes. Reserve VA with `sceKernelReserveVirtualRange`, track logical 4 KiB subpage states in a sparse 2-level table, and allocate 64 KiB physical DMEM units on first fault.
- **CRITICAL — Race-Free Zeroing Before Publishing VA:**
  - **NEVER** call `sceKernelMapDirectMemory(&va, 64K, RW, MAP_FIXED, phys, 64K)` followed by `memset(va, 0, 64K)`! Under multi-threaded guest stage loading, another CPU core will write live pointers into `va` during the gap and `memset` will silently wipe them to `0x0` (causing random NULL dereferences / mutex crashes).
  - **ALWAYS** map `phys` to a private temporary kernel-chosen VA (`void *tmp = NULL`), `memset(tmp, 0, 64K)`, `sceKernelMunmap(tmp, 64K)`, and ONLY THEN map `phys` at the shared guest `unit_addr` with the exact computed hardware protection.
- **Fault Handler Ordering:** Run lazy demand-commit **before** write-watch / thaw hooks (`g_fault_hook`), and include a per-thread repeat-fault guard (`tl_repeat_count < 4`) to prevent infinite `SIGSEGV` loops.
- **Back Before Kernel / GPU DMA:** Call `mem_back_range(addr, len, require_rw)` before `pread()`/`pwrite()` syscalls and inside the Vulkan dispatch wrapper for `vkAllocateMemory` (`VkImportMemoryHostPointerInfoEXT`) and `vkGetMemoryHostPointerPropertiesEXT`.

### 2.2 Zero-Copy UMA (`DKB_SHADOW=0`) — Mandatory for 60 FPS
- PS5 RADV (`NAVI21`) is a unified memory architecture supporting `VK_EXT_external_memory_host` zero-copy host imports (`UMA_ZERO_COPY_OK`).
- Upstream runtimes often default `shadow_on = 1` on non-Windows/macOS platforms, duplicating ~2–3 GiB of DMEM and copying tens of GiB/s in CPU `memcpy` (crushing 3D gameplay from ~60 FPS down to ~9 FPS).
- **Golden Rule:** Explicitly default `DKB_SHADOW=0` (`setenv("DKB_SHADOW", "0", 0)`) in PS5 platform initialization once `mem_back_range()` guards host imports. Verify in logs: **zero `shadow storage` lines**, ~2–3 GiB extra free DMEM, and full 55–60 FPS in 3D scenes.

### 2.3 PS5 Sandbox & Crash Symbolization
- **Filesystem Sandbox (`lstat` → `stat`):** `lstat()` fails on some PS5 sandbox paths; always fall back to `stat()` in `plat_fs_kind()` and `plat_fs_list()`.
- **Separate Runtime vs Klog Logs:** Ensure `plat_stderr_path()` returns `0` so the runtime writes its full log (`/data/<port>/logs/<port>.log`), while `klog` tees to `/data/<port>/logs/<port>_ps5.log`. Install `SIGABRT` + `plat_exit()` signal-safe logging.
- **PS5 PIE Load Base:** PS5 loads signed FSELF `.text` at base **`0x400000`**; subtract `0x400000` from raw crash RIPs before running `llvm-addr2line` / `llvm-objdump` on `llvm-pie-vulkan.elf`.
- **FreeBSD Sockets:** Always set `sa.sin_len = (uint8_t)sizeof(sa)` on `struct sockaddr_in` before calling `connect()`.
- **DualSense Sleep Handling:** Only report `connected` slots from `SDL_GetGamepads()` (plus slot 0 while an injected test input is active) to prevent disconnect/reconnect log spam when a physical DualSense sleeps.

### 2.4 PS5 Native UI Branding (Zero Upstream Edits)
- Stage modified copies of upstream overlay UI files (`ui/menu.cpp`, `ui_text.c`) into `build/<mode>/ps5_ui/` during the runtime build script so the in-game overlay shows `<GAME> · PS5 RECOMP` and `PlayStation 5` descriptions without touching a single byte of the upstream repository.

---

## 3. The Autonomous PS5 Testing & Bring-Up Loop

Every Switch 1 / Switch 2 → PS5 port MUST ship with the following 5 lightweight, file-gated hooks (all zero-overhead no-ops unless their trigger file is present under `/data/<port>/`):

| Mechanism | Trigger File / Endpoint | Purpose |
|---|---|---|
| **1. FTP Deploy & Log Pull** | `ftpsrv` on `<PS5_IP>:2121` | Upload signed `eboot.bin`, `dkb.ini`, `sce_sys/` artwork, `romfs.bin`, `shader-cache.pack`; pull `logs/*.log` & `snap.png`. |
| **2. Clean Remote Shutdown** | `/data/<port>/exit.flag` | Watchdog thread checks every 100 ms; `unlink()`s flag and calls `_exit(0)`. Wait **5 seconds** for PS5 ShellUI to finish unregistering the title before relaunching (avoids `409 game_failed`). |
| **3. Autonomous Title Launch** | Orbit Play Helper `http://<PS5_IP>:34179` | Authenticated with persistent bearer token (`~/.orbit-play-token.json`, `0600`). Always follow the 4-step lease protocol below so it never hits `409 busy`. |
| **4. Live Button & Stick Injection** | `/data/<port>/cmd_input.txt` | Polled every 150 ms in `pad_poll()`, `unlink()`ed immediately. Supports `<BTN> <hold_ms>` (`CROSS`, `CIRCLE`, `SQUARE`, `TRIANGLE`, `UP`, `DOWN`, `LEFT`, `RIGHT`, `OPTIONS`, `CREATE`, `L1..R3`, or hex mask `0x100008`) and `STICK_L <x> <y> <hold_ms>` / `STICK_R <x> <y> <hold_ms>` (`-32767..32767`). |
| **5. Live Swapchain Screenshot** | `/data/<port>/snap.flag` | Watchdog calls `vk_present_capture(1)`, waits up to 500 ms for `vk_present_captured(&px, &w, &h, &fmt)`, converts BGRA→RGBA, writes `/data/<port>/logs/snap.png` via `rt_write_png()`, and calls `vk_present_capture(0)`. Pull via FTP and visually inspect every frame. |

### 3.1 Orbit Play Helper Launch Protocol (Zero `409 busy` / `409 game_failed` / Zero Re-Pairing After Reboot)
Always send headers `X-Orbit-Play-Client: 1` and `Authorization: Bearer <key>`, with empty body `b""` on POSTs (never `{}`):
- **Persistent Trust Key:** Use `tok["key"]` from `~/.orbit-play-token.json` (`0600`) as the Bearer credential (NOT the ephemeral session `token`). The trust `key` survives PS5 reboots without requiring a new 6-digit pairing code.
1. `GET /v1/session` → extract `proof` (retry 1s if `409 busy` while a previous lease TTL expires).
2. `POST /v1/session` with header `X-Orbit-Play-Review: <proof>` → `200 {"state": "active"}`.
3. `POST /v1/games/<TITLE_ID>/launch` with header `X-Orbit-Play-Review: <proof>` → `200 {"state": "started"}`.
4. **Immediately call `POST /v1/session/end`** with header `X-Orbit-Play-Review: <proof>` → `200 {"state": "released"}` so subsequent autonomous restarts acquire a new session in 0 ms!

### 3.2 Standard Autonomous Test Cycle & Sleep/Panic Rules
```text
1. Upload /data/<port>/exit.flag via FTP -> sleep 5s
2. Delete stale flags + upload new eboot.bin / dkb.ini via FTP (~100 MiB/s)
3. Launch <TITLE_ID> via Orbit Play Helper (GET session -> POST session -> POST launch -> POST session/end)
4. Wait for boot -> upload snap.flag -> pull snap.png & visually verify title/UI/fonts
5. If DualSense is asleep, send a benign wake pulse (e.g., `R3 50`) + sleep 0.7s so the 15s virtual-pad keepalive registers the controller before sending `CROSS`/`STICK_L`/`TRIANGLE`/`0x100008`
6. Upload snap.flag after each state transition -> inspect every PNG + logs/frametime/dmem_free/fmem_free
7. Post-Panic Rule: If the PS5 kernel-panics and reboots, ALWAYS pull `/data/<port>/logs/*.log` via FTP BEFORE relaunching the game so pre-panic logs are preserved for root-cause analysis.
```

---

## 4. Shader Cache Bring-Up Protocol (0 Offline Misses)

Because PS5 cannot spawn local translator subprocesses (`fork`/`exec`), follow this two-stage shader pipeline:

1. **Stage 1 — Offline Seed Pre-Translation (Host PC):**
   - Extract all NVN/NVN2 stages from the local game dump (`seed-nvn2.bin`).
   - Run the host prep tool strictly locked to the real PS5 `vk_caps` JSON (e.g., `f64=1, sbuf=0, sg=64,32,32,64, gather=8`).
   - Pack into `shader-cache.pack` + `shader-prepared.bin`, upload to `/data/<port>/shader-cache/`, and lock `xlate_id` in `dkb.ini`.
2. **Stage 2 — Live Remote Bring-Up Discovery (Dev Only) → 100% Offline Lock:**
   - Seed packs assume default `2D` texture bindings; UI fonts, 2D-array atlases, 3D/cube textures, and special vertex/color variants will miss at runtime on first play.
   - Gate `plat_child_start()` so if `/data/<port>/dkb_xlate` exists and starts with `tcp://<host>:<port>`, it streams missed `(json_request, .code)` frames over TCP (using an already-open LAN port; never weaken host firewalls) to a local PC `dkb_xlate --serve` bridge and writes the returned `.spv` + `.res.json` straight into `/data/<port>/shader-cache/`.
   - Autonomously play through boot → menus → title → gameplay → pause → port overlay → map so every runtime variant is translated live and persisted to disk.
   - **Offline Verification Gate:** Stop the PC translator server, **delete `/data/<port>/dkb_xlate` from PS5**, relaunch, play through the full flow, and assert:
     ```bash
     grep -c "translation failed\|translator unavailable" dkb.log  # MUST BE 0
     ```

---

## 5. Multi-Resolution & Pre-Commit Verification Gate

Before tagging or releasing any milestone:
1. **1080p (`1920x1080 @ 60Hz`) Live Console Proof:**
   - 0 offline shader misses, 0 crashes, visual inspection of title + menus + 3D gameplay + port overlay (`PS5 RECOMP` branding) + PlayStation prompts.
   - Record `mean fps`, `1% low`, and `dmem_free` (`floor_ok=1`).
2. **1440p (`2560x1440 @ 60Hz`) Live Console Proof:**
   - Verify `VK_KHR_display` selects native `2560x1440` mode, capture full `2560x1440` PNG, record FPS & `dmem_free`.
3. **Host Automated Suite & Legal Hygiene Gate:**
   - `pytest -q` — **100% PASS** (0 failures, 0 skipped regressions).
   - Naming & legal hygiene check — zero foreign/legacy tokens, zero copyrighted game assets/keys/covers tracked in `git status` or bundled in AppImage.
   - Upstream repo `git status` — **100% clean**.
   - `ps5-native-tool self --inspect` — `integrity: valid`, `0 unresolved U imports`.
   - Sync both remotes cleanly (`git push all main --tags`).

---

## 6. PS5 Home Screen Artwork (`shadowmount`), Per-User Saves & Builder AppImage Checklist

1. **PS5 Home Screen 4K Background (`shadowmount` Exact 4-File Layout):**
   - `shadowmount` mirrors `/data/homebrew/<TITLE_ID>/sce_sys/` → `/user/appmeta/<TITLE_ID>/`.
   - PS5 ShellUI displays the full-screen Home background **only** when `sce_sys/` contains `pic0.dds` and `pic1.dds` as **`3840x2160` `DX10` `DXGI_FORMAT_BC7_UNORM` (`dxgi_fmt=98`, `8,294,548` bytes exact)** alongside `icon0.png` (`512x512`) and `param.json` (do not ship conflicting `pic0.png`/`pic1.png` inside `appmeta`). Reuse `builder/bc7_dds.py` directly!
2. **Per-User PS5 Save Isolation:**
   - Call `sceUserServiceGetInitialUser(&uid)` at startup and route saves to `/data/<port>/saves/user_<uid_hex>/` so every PS5 user profile keeps independent saves.
3. **FMEM (`720 MiB`) Telemetry Discipline:**
   - Always log both `dmem_free` and `fmem_free` in the watchdog. Keep FMEM `>= 100 MiB` free during scene transitions and test mode-to-mode switches (e.g., side modes → main 3D world) at 1440p.
4. **Standardized Builder AppImage & Public Repo Hygiene:**
   - Reuse the `dkb-ps5-recomp/builder/` stack: Obsidian & Gold PyQt6 UI (bilingual ES/EN), unified **Folder OR File** input (`.nup`/`.nx`/`.xci`/`.nsp`/`.zip`/`.7z`/`.tar*`), built-in 4K `BC7_UNORM` cover composer (`builder/bc7_dds.py`), writable default output path in AppImage mode (never `/tmp/.mount_*`), save-safe FTP deploy, full **ES + EN** documentation (`README.md`, `CREDITS.md`, `LICENSE`, `docs/*.md` + `.en.md`/`.es.md`), and **zero hardcoded personal paths or copyrighted assets** (`git grep` + `pytest` gate before every push/release).
