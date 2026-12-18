# Pre-Tonemap Linear HDR DLSS Specification (`IsHDR = 1`)

This document is the Phase 0 ground-truth specification for relocating DLSS from the post-tonemap LDR compute slot (`pass 0078`) to the pre-tonemap linear HDR injection point (`IsHDR = 1`) in `dkb-pc-recomp`, while keeping FSR 3, FSR 4, FSR 1, SMAA, CRT/window scalers, and frame-generation backends strictly isolated when inactive.

Every pass boundary, shader hash, NVN2 origin, attachment format, mip count, depth polarity, motion-vector convention, and UBO byte offset below was measured directly from Update `3.2.0` (`dkb458752`) frame `3100` dumps at `output_res = 2560x1440`, `upscaler = dlss`, `dlss_mode = quality` (`1707x960` internal scene resolution, 1.5x ratio), in both `hdr = 1, hdr_native = 1` (`build/dump/`) and `hdr = 0` (`build/dump_sdr/`).

> **Note on RenderDoc capture:** The workstation's installed RenderDoc (`v0.34`) predates `RENDERDOC_API_1_4_1` and Vulkan 1.4 (`rdoc: RENDERDOC_GetAPI(1.4.1) failed`). All GPU pass, shader SPIR-V, UBO float, image format, and pixel min/max measurements were extracted via `DKB_DUMP=3100 DKB_DUMP_UBO=1 DKB_DUMP_SPV=1` (`runtime/vk_dump.c`) and direct SPIR-V binary decoding.

---

## 1. Runtime Gate & Stage Model

- **Single Runtime Predicate:**
  - `pre_tonemap_active = (cfg.dlss_pre_tonemap != 0) && vk_dlss_wanted()` (where `active_upscaler == UPSCALER_DLSS`).
  - Controlled by `dlss_pre_tonemap = 0|1` (default `0`) and `dlss_pre_tonemap_dof = pre|post` (default `pre`).
  - When `pre_tonemap_active == false`: zero behavior change across `resolution.c`, `res_upscaler.h`, `vk_exec.c`, `vk_exec_draw.c`, `vk_texture.c`, `vk_dlss.c`, `vk_fsr3.c`, `vk_fsr4.c`, `vk_fsr.c`, `vk_smaa.c`, `vk_crt.c`.
- **Stage Transition State (Per Command Buffer):**
  - `STAGE_PRE_UPSCALE` (default at frame/recording start): Scene geometry, shadows, deferred/forward lighting, DoF (`pre` mode), half-res volumetrics, forward transparency (`pass 0056`). Targets stay at `W_in x H_in` (`1707x960`), mip LOD bias active.
  - `STAGE_POST_UPSCALE`: Entered immediately after pre-tonemap DLSS writes `pInOutput` (`W_out x H_out`, `2560x1440`). Covers bloom pyramid (`0057..0073`), tonemap/composite (`0074`), SMAA (`0075..0077`), and the bypass of `pass 0078`. Additive `DKB_LOD_BIAS` upscale mip LOD bias omitted (preserving the game's own `lod_bias`).
  - `STAGE_UI`: Entered after the `pass 0078` upscale output (`0x800b8ffe00`, natively `W_out x H_out`) is populated; covers UI (`0079..0080`), final PQ/sRGB output (`0081`), and host present (`vk_present.c`).

---

## 2. Verified Frame Graph (`Pass 0000..0081`, Frame `3100`, `1707x960 -> 2560x1440`)

### 2.1 Early Frame & Exposure Check (`Pass 0000..0032`)

| Passes | Purpose | Targets (`NVN addr` / `fmt` / `dims`) | Key Findings |
|---|---|---|---|
| `0000..0001` | Frame setup / cluster compute | SSBOs | Reads `0x8000000000` (`d32f 1707x960`) |
| `0002` | Dynamic reflection cubemap face | `0x23a625000` (`r11g11b10f`, `128x128`) | Uses `0x8000000000` `d32f` |
| `0003` | Cubemap irradiance / average (`fs f5fba8bbb3d6aff0`) | `t0`: `0x2f5b01180` (`r16f`, `1x1`) | Samples cube `0x3083fa000`. **Not bound by `0074` or any post-FX pass in `0004..0081`.** |
| `0004..0011` | Cubemap mip convolution (`fs 5ce177a366ae79fa` in `0011`) | `t0..t5`: `0x3083fa000` (`r11g11b10f`, `128x128` -> `1x1` mips 0..7) | Sampled as cubemap IBL (`30, 32, 54, 56`), not scene auto-exposure. |
| `0013..0014` | Shadow map cascades | `td`: `0x8001410600` (`d16`, `1824x1824` layers 0..1) | Unjittered (`depth != J.depth`). Note `0x8001410600` is later aliased for bloom. |
| `0018..0020` | G-buffer / main opaque 3D | `t0`: `0x80006b0200` (`r11g11b10f`, `1707x960`)<br>`t1`: `0x8000d60400` (`rgba8`, `1707x960`)<br>`td`: `0x8000000000` (`d32f`, `1707x960`) | Jittered (`ds.dt == 1`). `0019` compute reads `d32f`. |
| `0021..0022` | Full-res & half-res linear depth | `0021`: `0x800216c800` (`r16f`, `1707x960`)<br>`0022`: `0x80024cca00` (`r32f`, `853x480`) + `0x800267cc00` (`d32f`, `853x480`) | `0022` reads `1707x960 d32f`. |
| `0026..0029` | Half-res SSAO & bilateral blur | `0x800290d200` -> `0x800297d400` -> `0x800289d000` (`r8`, `853x480`) | `0028..0029` bind `0x18ae60100` (`c3`). |
| `0030, 0032` | Deferred/forward lighting & sky/opaque shading | `t0`: `0x80006b0200` (`r11g11b10f`, `1707x960`)<br>`t1`: `0x8000d60400` (`rgba8`, `1707x960`)<br>`t2`: `0x800216c800` (`r16f`, `1707x960`)<br>`td`: `0x8000000000` (`d32f`, `1707x960`) | Reads SSAO `0x800289d000`. |

### 2.2 DoF, Volumetrics & Final Linear HDR Pass (`Pass 0033..0056`)

| Passes | Stage / Role | Target(s) Written | Inputs Read | Shaders (`vs` / `fs`) & Origins | Notes |
|---|---|---|---|---|---|
| `0033` | DoF1 downsample (`1280x720`) | `t0`: `0x800289d000` (`r11g11b10f`, `1280x720`) | `slot 0`: `0x80006b0200` (`1707x960`) | `vs a36af800d7cc1a3c` / `fs 3444fa67f4a6dd2e` (`nvn2 ee5a17f4ce7a66da` / `afa38b930769e645`) | Normalized UV via `gl_FragCoord.w` (`support` N/A). |
| `0034` | DoF1 CoC & prefilter (`640x360`) | `t0`: `0x8002c5d200` (`r11g11b10f`, `640x360`, 5 mips)<br>`t1`: `0x8002db7c00` (`r11g11b10f`, `640x360`) | `slot 0`: `0x800289d000` (`1280x720`)<br>`slot 1`: `0x8000000000` (`1707x960 d32f`) | `vs a36af800d7cc1a3c` / `fs da0efb962dcfe799` (`nvn2 bd8bcccc0e4ddf9b`) | Reads **raw render-res `d32f`**. Outputs all `0` when bokeh DoF inactive. |
| `0035..0049` | DoF1 5-mip separable blur pyramid (`320x180`..`40x22`..`320x180`) | Mips 1..4 of `0x8002c5d200`; H-blur scratch `0x800289d000` | `0x8002c5d200` / `0x800289d000` | Down: `ec2dab2193e086e8`<br>H-blur: `vs 0040f3965b879100` / `fs 0ebebd848b5e2815`<br>V-blur: `vs 58e3fa0a90cb2506` / `fs 426cd97384243ddf`<br>Up: `fs 584e580ccf0a0906` | `vs` reads `vp_c3[7].x` (`0x070`) or `vp_c3[7].y` (`0x074`) = `1/mipW, 1/mipH`. Upsample reads `fp_c3[6].rgb`. |
| `0050` | Half-res depth downsample (`853x480`) | `td`: `0x800267cc00` (`d32f`, `853x480`) | `slot 0`: `0x8000000000` (`1707x960 d32f`) | `fs 7295c32622aab86d` | Reads **raw render-res `d32f`**. |
| `0051` | Quarter linear depth (`320x180`) | `t0`: `0x309b6d000` (`r16f`, `320x180`) | `slot 0`: `0x8000000000` (`1707x960 d32f`) | `vs b9d121da08ed40c3` / `fs 91c626421eb288df` | Reads `c3[15].zw, c3[16].x`. |
| `0052` | DoF2 downsample (`1280x720`) | `t0`: `0x800289d000` (`r11g11b10f`, `1280x720`) | `slot 0`: `0x80006b0200` (`1707x960`) | `vs 5e45273ce2e86839` / `fs 7af3daf755f4da51` | 4-tap box downsample reading `vp_c3[8].xy` (`0x18ae60100`: `0x080`). |
| `0053` | **DoF2 CoC blend onto scene (`1707x960`)** | `t0`: `0x80006b0200` (`r11g11b10f`, `1707x960`), `t1, t2, td` bound | `slot 0`: `0x8000000000` (`1707x960 d32f`)<br>`slot 1`: `0x800289d000` (`1280x720`) | `vs ccfb5b87100281fc` / `fs c82ab557854960c8` | Reads **raw render-res `d32f`**, computes `CoC` into `.a` with `SRC_ALPHA, ONE_MINUS_SRC_ALPHA`, `mask 0x7`. |
| `0054` | Half-res particles / fog (`853x480`, 28 draws) | `t0`: `0x800289d000` (`rgba16f`, `853x480`)<br>`td`: `0x800267cc00` (`d32f`, `853x480`) | `slot 4`: `0x8000000000` (`1707x960 d32f`) | `vs f3babfd8..`/`518f422d..`, `fs 40cc2a34..`/`157294a0..` | Reads **raw render-res `d32f`**. |
| `0055` | Half-res bilateral upsample (`1707x960`) | `t0`: `0x80006b0200` (`r11g11b10f`, `1707x960`) | `slot 0`: `0x800289d000` (`rgba16f 853x480`)<br>`slot 1`: `0x800216c800` (`r16f 1707x960`)<br>`slot 2`: `0x80024cca00` (`r32f 853x480`) | `vs 3ab8357b57ca080b` / `fs aa3437c7c4534fe4` | Composites half-res fog/particles onto `0x80006b0200`. |
| **`0056`** | **Final Forward Transparency (`1707x960`, 15 draws)** | **`t0`: `0x80006b0200` (`r11g11b10f`, `1707x960`)**<br>`t1`: `0x8000d60400` (`rgba8`), `t2`: `0x800216c800` (`r16f`)<br>`td`: `0x8000000000` (`d32f`, `1707x960`) | Material/IBL/3D fog | `vs b8b6b1af2eaa230d` / `fs 941fa735ae58c77f` | **LAST 3D SCENE PASS.** `0x80006b0200` now holds complete linear HDR scene (`0.00369..0.2656` cave values, `.a` absent in `r11g11b10f`). |

### 2.3 Pre-Tonemap DLSS Injection Boundary & Post-Tonemap Pipeline (`Pass 0057..0081` + Present)

> **PRE-TONEMAP DLSS HOOK:** Fires immediately BEFORE `Pass 0057` samples `0x80006b0200` (right after `Pass 0056` ends). Consumes `0x80006b0200` (`pInColor`, `1707x960 r11g11b10f`), `0x8000000000` (`pInDepth`, `1707x960 d32f`), `dlss_mv.comp` `R16G16_SFLOAT` (`pInMotionVectors`, `1707x960`), and writes `pInOutput` sidecar (`2560x1440 rgba16f`). Transitions command buffer into **`STAGE_POST_UPSCALE`**.

| Passes | Stage / Role | Target(s) (`NVN addr` / `fmt` / guest dims -> sidecar) | Inputs Read | Shaders (`vs` / `fs` / `cs`) & Origins | Notes & `.a` Usage |
|---|---|---|---|---|---|
| `0057` | Bloom downsample 0 | `t0`: `0x8001410600` (`r11g11b10f`, `1280x720` -> `1920x1080`) | `slot 0`: `0x80006b0200` (**redirect -> DLSS `pInOutput`**) | `vs a36af800..` / `fs 3444fa67f4a6dd2e` (`nvn2 afa38b930769e645`) | Reads RGB of linear HDR scene; normalized `gl_FragCoord`. |
| `0058` | Bloom threshold / prefilter | `t0`: `0x80017d0800` (`r11g11b10f`, `640x360` x 5 mips -> `960x540` x 5 mips)<br>`t1`: `0x800192b200` (`640x360` -> `960x540`) | `slot 0`: `0x8001410600` (sidecar) | `vs a36af800..` / `fs 06d25338a565f9a2` (`nvn2 2d57e17cf1c5ae9d`) | Reads `fp_c3[0..1]`; copies `.w * scale` (from `r11g11b10f`, so `.w == 1.0`). |
| `0059..0073` | Bloom pyramid blur & upsample | Mips 1..4 of `0x80017d0800` + scratch `0x8001410600` (`480x270`..`60x33`) | `0x80017d0800` / `0x8001410600` (sidecars) | Same shaders as `0035..0049`: `ec2dab21..`, `0040f396..`/`0ebebd84..`, `58e3fa0a..`/`426cd973..`, `584e580c..` | `vs` reads `vp_c3[7].x` (`0x070`) or `.y` (`0x074`) = `1/mipW, 1/mipH`. |
| `0074` | **Tonemap, Bloom/DoF Composite & 3D LUT** | `t0`: `0x800192b200` (`r11g11b10f`, `1707x960` -> `2560x1440`)<br>*(leftover `t1` `0x8000d60400`, `t2` `0x800216c800`, `td` `0x8000000000` remain bound with depth test/write 0)* | `slot 0`: `0x80006b0200` (**redirect -> DLSS `pInOutput`**)<br>`slot 1`: `0x80017d0800` (bloom sidecar)<br>`slot 2`: `0x8002c5d200` (DoF pyramid)<br>`slot 3`: `10089` (`8x8x8` LUT)<br>`slot 4`: `268` (`4x4`) | **HDR10:** `fs f57691dc0f0288e1` (`nvn2 fa8531841679c4de`, rewritten by `spirv_hdr_shoulder.c`)<br>**SDR (`hdr=0`):** `fs 84d3ef28b9252ca2` (`nvn2 adde152fb9967855`) | Copies `slot0.w` (`1.0` from `r11g11b10f`) to `out.w`. Leftover `t1/t2/td` must NOT clamp `pass_w/pass_h` to `1707x960`! |
| `0075` | SMAA Edge Detect | `t0`: `0x80006b0200` (**aliased `rgba8`** `1707x960` -> `2560x1440` sidecar)<br>`td`: `0x8003467e00` (`d32fs8`, `1707x960` -> `2560x1440` sidecar) | `slot 0`: `0x800192b200` (tonemapped sidecar) | `vs 3ac46764a5bff7a6` (`e4bb1d30abe07275`) / `fs 3e3e68229baff8d9` (`3c050d9686cf358a`) | Skipped if `DKB_SMAA_BYPASS=1`. `vs` reads `vp_c17[0].xy` (`0x000, 0x004`). |
| `0076` | SMAA Blend Weights | `t0`: `0x8002db7c00` (**aliased `rgba8`** `1707x960` -> `2560x1440` sidecar)<br>`td`: `0x8003467e00` (`d32fs8` sidecar) | `slot 0`: `0x80006b0200` (SMAA edge sidecar)<br>`slot 1`: `291` (`rg8 160x560`)<br>`slot 2`: `292` (`r8 64x16`) | `vs 412bf0e51567d518` (`75c12eb20e25ef3c`) / `fs 6654c77726052428` (`5ea510329f353dba`) | `vs` & `fs` read `c17[0].xyzw` (`0x000..0x00c`); `0.00625/0.003125/0.000892857` in `fs` are for static `160x560` AreaTex. |
| `0077` | SMAA Neighborhood Blend | `t0`: `0x8003b18000` (`r11g11b10f`, `1707x960` -> `2560x1440` sidecar) | `slot 0`: `0x800192b200` (tonemapped sidecar)<br>`slot 1`: `0x8002db7c00` (SMAA weights sidecar) | `vs 8c03d60f9c123a14` (`5db396704b774cff`) / `fs 23637fdbae775771` (`1daec4428216177b`) | Reads `.w` (`alpha_reads=1`) from `slot 1` (SMAA weights `rgba8`), NOT scene color. `smaa_bypass_draw` copies `0074` sidecar -> `0077` sidecar. |
| `0078` | Game spatial upscale dispatch (`caller 0x7000325fc4`, `prog 50`) | `img 1`: `0x800b8ffe00` (`r11g11b10f`, **`2560x1440` native**) | `slot 0`: `0x8003b18000` (sidecar at `2560x1440`) | `cs 1ee79e58cd4b3ccd` (legacy hook point for `dlss_upscale` / FSR 3 / FSR 4) | **Legacy DLSS bypassed.** Under `pre_tonemap_active`, copy/forward `sidecar(0x8003b18000)` -> `0x800b8ffe00` (`W_out x H_out`), call `vk_temporal_done` / `vk_fsr3fi_note_picture`, transition to **`STAGE_UI`**. |
| `0079` | UI / 3D overlay layer | `t0`: `0x800b8ffe00` (`r11g11b10f`, `2560x1440`) | `512x200` UI element | `vs 008ed1b3fe703331` / `fs 083f9a46e58b5d5e` | Already rendered at `W_out x H_out` (`2560x1440`). Unjittered. |
| `0080` | HUD / text / prompts (2 draws) | `t0`: `0x800b8ffe00` (`r11g11b10f`, `2560x1440`) | `455x86 r8`, `1024x8192 r8` glyph atlas | `vs 62e670b16fd193d4` / `fs ba7cfd3cb2b187d9`, `vs 99b1ce4beedc35e5` / `fs cbd87deef5834df9` | `pipe 0` binds `0x18ae60100` (`c3[1..4]` ortho + `c3[10]`), does NOT read `c3[8]`. |
| `0081` | Display Output Encode | **HDR10:** `0x1390ae000` (`rgb10a2`, `2560x1440`)<br>**SDR:** `0x1381ae000` (`rgba8srgb`, `2560x1440`) | `slot 0`: `0x800b8ffe00` (`r11g11b10f`, `2560x1440`) | **HDR10:** `vs 62e670b16fd193d4` / `fs c18eb0f3d4fe9b51` (`prog 4471`)<br>**SDR:** `vs 62e670b16fd193d4` / `fs 3444fa67f4a6dd2e` (`prog 4467`) | HDR10 PQ reads `c3[17..19]` (`0x110..0x138`) on `0x18ae60100`, untouched by scene scale. |
| Present | `vk_present.c` + `vk_hdr.c` / `vk_fsr.c` / `vk_smaa.c` / `vk_crt.c` / FrameGen | Host swapchain (`A2B10G10R10` HDR10 or `B8G8R8A8` SDR) | `0x1390ae000` or `0x1381ae000` | `hdr_encode.frag`, `hdr_ui.frag`, `dlssg_depth.comp`, `fg_hudless.comp`, `fsr3_fi_*` | Operates on final output image (`W_out x H_out`) & HUDless copy captured at `0078 -> 0079` boundary. |

### 2.4 Linear HDR Scene Alpha (`.a`) Analysis

- Scene color target `0x80006b0200` has format `NVN_FORMAT_R11F_G11F_B10F` (`VK_FORMAT_B10G11R11_UFLOAT_PACK32`). It has **no alpha channel** (GPU texture reads always yield `.a = 1.0`).
- `Pass 0053` (`fs c82ab557854960c8`) writes CoC into output `.a` purely for hardware alpha blending (`SRC_ALPHA / ONE_MINUS_SRC_ALPHA`, `mask 0x7`), leaving stored scene `.a` absent.
- `Pass 0074` (`fs f57691dc0f0288e1`) forwards `slot0.w` (`1.0`) to `0x800192b200` (`r11g11b10f`, also no alpha).
- `Pass 0077` (`alpha_reads = 1`) reads `.w` from SMAA blending weights (`0x8002db7c00 rgba8`), not from scene color.
- **Conclusion:** No downstream pass reads linear HDR `.a`. DLSS `pInOutput` (`VK_FORMAT_R16G16B16A16_SFLOAT`) requires **no** separate compute pass to upscale or preserve scene alpha.

---

## 3. Depth Polarity, Motion Vectors, Jitter & Auto-Exposure

1. **Depth Buffer Format & Polarity:**
   - Primary scene depth: `0x8000000000`, `NVN 0x34` = `VK_FORMAT_D32_SFLOAT`, `1707x960` (render resolution), 1 mip, 1 layer.
   - **Standard Forward-Z (`DepthInverted = 0`):** Clear value is `1.0` (`pass 0018` max `1.0`), scene range `0.839348..0.968151` (`far = 1.0`, `near -> 0.0`). Projection matrix in `c8` (`[0, 0, -1.0002, -2.0002; 0, 0, -1, 0]`) corresponds to near `1.0`, far `10000.0`.
   - Passes reading raw render-res `0x8000000000`: `0021` (full linear depth), `0022` (half depth), `0023/0031` (compute), `0034` (DoF1 CoC), `0050` (half `d32f`), `0051` (quarter linear depth), `0053` (DoF2 CoC), `0054` (half-res fog/particles). **Zero passes after `0056` read scene depth.**
2. **Motion Vectors & Jitter (`runtime/vk_dlss.c`, `runtime/shaders/dlss_mv.comp`, `runtime/dkb_camera.c`):**
   - `vk_dlss.c` applies 1-indexed Halton(2,3) jitter in `[-0.5, +0.5]` with `phases = clamp(ceil(8 * (W_out / W_in)^2), 16, 72)` via viewport offset (`vk_dlss_jitter` in `vk_exec_draw.c` when `ex->depth.image && ex->pipe.ds.dt`).
   - `dlss_mv.comp` reconstructs unjittered world/prev clip positions (`vec2(p) + 0.5 - pc.dim.zw`) and outputs **unjittered** motion vectors (`prev - cur`) in **render-resolution pixel units**: `F_MV_LOW_RES = 1`, `MVJittered = 0`, `InMVScaleX = 1.0f`, `InMVScaleY = 1.0f`, `InReset` driven by cut/camera-jump detection (`vk_temporal_inputs`).
   - `reactive_mask.comp` compares `color` (`0x80006b0200` / post image) vs history using `motion` and `(jitter, prev_jitter)`. Only runs for FSR 3.1 when `pre_tonemap_active == false`.
3. **Auto-Exposure Status:**
   - **No pre-tonemap 1x1 scene exposure texture exists.** (`Pass 0003` `0x2f5b01180 r16f 1x1` is cubemap IBL average luminance, unbound downstream; `Pass 0074` receives scalar exposure/curve constants in `ubo c3`.)
   - **Action:** Set `NVSDK_NGX_DLSS_Feature_Flags_IsHDR | NVSDK_NGX_DLSS_Feature_Flags_MVLowRes | NVSDK_NGX_DLSS_Feature_Flags_AutoExposure` (and leave `InPreExposure = 1.0f`, `InExposureScale = 1.0f` unless overridden).
4. **NVN Pool Aliasing Hazard (Critical Finding):**
   - `0x80006b0200` is written as `r11g11b10f 1707x960` (`0018..0056`) and then **reused** as `rgba8 1707x960` (`0075` SMAA edge)!
   - `0x800192b200` is used as `r11g11b10f 640x360` (`0058 t1`) and `r11g11b10f 1707x960` (`0074 t0`).
   - `0x8001410600` is used as `d16 1824x1824` (`0013..0014`), `r11g11b10f 1280x720` (`0057 t0`), and `r11g11b10f 320/160/80/40` (bloom H-blur scratch).
   - `0x8002db7c00` is used as `r11g11b10f 640x360` (`0034 t1`) and `rgba8 1707x960` (`0076 t0`).
   - **Rule:** Sidecar RTs MUST be keyed by `(guest VkTexImage * / TexKey: addr + format + W_in + H_in + levels + layers)`, never by guest memory address alone and never allocated inside NVN pools.

---

## 4. UBO & SPIR-V Patch Map

Binary scan of all 104 frame-3100 shaders shows **zero** hardcoded `(W, H, 1/W, 1/H)` `OpConstant`s in any game post-3D shader (`6654c77726052428`'s `0.00625, 0.003125, 0.000892857` are for the static `160x560` SMAA `AreaTex`). All resolution-dependent texel sizes flow through two mechanisms:

1. **`support_buffer` (Descriptor Binding `0`, `gfx_c0.c` `gfx_support_fill`) & `c17` (`vk_exec_draw.c:2337`):**
   - `support_buffer`: Byte `+144` (`[8].xy` = `2/W, 2/H`), Byte `+160` (`[9]`/`[10]` = `W, H`), derived from `support_in(ex, in)` (`ex->vp[0][2..3]` / `ex->pass_w, ex->pass_h`). Scaling viewport and `pass_w/pass_h` automatically updates `support_buffer`.
   - `c17` (NVN2 root bank 24, SMAA passes `0075, 0076, 0077`): Shaders `3ac46764a5bff7a6` (`0075 vs`), `412bf0e51567d518` (`0076 vs`), `6654c77726052428` (`0076 fs`), `8c03d60f9c123a14` (`0077 vs`), `23637fdbae775771` (`0077 fs`) read **`c17[0].xyzw`** (bytes `0x000..0x00c`) = `(1/W, 1/H, W, H)`. In `ubo_info()`, update `blk.f[0..5]` and `blk.u[22..23]` to `(W_out, H_out)` whenever `pre_tonemap_active && ex->stage == STAGE_POST_UPSCALE`, overriding any stale `ex->push[k][0][0..3]` render-res constants.
2. **Bloom H/V Separable Blur UBO (`c3` at `0x198dd4700..0x198dd4e00`, `size 0x100`):**
   - `vs 0040f3965b879100` (H-blur, passes `0060, 0063, 0066, 0069`) reads **`vp_c3[7].x`** (byte **`0x070`**) = `1 / mipW` (`0.003125 = 1/320`, etc.).
   - `vs 58e3fa0a90cb2506` (V-blur, passes `0061, 0064, 0067, 0070`) reads **`vp_c3[7].y`** (byte **`0x074`**) = `1 / mipH` (`0.005556 = 1/180`, etc.).
   - **Shadow-UBO Rule (Phase 5):** In `STAGE_POST_UPSCALE` under `pre_tonemap_active`, ring-buffer a `0x100`-byte shadow copy of `vp_c3` when bound to H/V blur shaders (`0040f3965b879100` / `58e3fa0a90cb2506` or their NVN2 origins `133371e274b8aaf9` / `7aa27135944f3c02`) and scale `c3[7].x` by `(W_in / W_out)` and `c3[7].y` by `(H_in / H_out)` (or keep visual angular blur spread height-anchored against `H_out` so bloom radius does not shrink at `W_out x H_out`).
3. **Shared UBO `0x18ae60100` (`size 0x10000`):**
   - Bound in `STAGE_PRE_UPSCALE` (`0028, 0029, 0051, 0052, 0053`, where `0052 vs` reads `c3[8].xy` at `0x080..0x084`) AND in `STAGE_UI` (`0080, 0081`, where `0080 vs` reads `c3[1..4, 10]` and `0081 fs` reads `c3[17..19]` at `0x110..0x138`).
   - Because `0x18ae60100` is NEVER modified in-place by shadow UBOs, `0080/0081` stay completely isolated and clean.

---

## 5. DoF Split Plan (`dlss_pre_tonemap_dof`) & Subsystem Interactions

- **`dlss_pre_tonemap_dof = pre` (default, Milestone 1):**
  - Passes `0033..0053` (DoF1 bokeh pyramid `0x8002c5d200` + DoF2 distant blur `0x80006b0200`) execute normally in `STAGE_PRE_UPSCALE` using native `W_in x H_in` depth `0x8000000000`.
  - Pre-tonemap DLSS runs immediately after `0056`, upscaling `0x80006b0200` (`W_in -> W_out`).
  - `0074` reads `0x8002c5d200` (`640x360` DoF bokeh pyramid, normalized UVs) and composites cleanly onto `2560x1440`.
- **`dlss_pre_tonemap_dof = post` (Milestone 2, Phase 6):**
  - Suppresses DoF2 (`0052..0053`) from modifying `0x80006b0200` before DLSS (and defers/runs output-res CoC + foreground-preserving blur over DLSS `pInOutput`, plus depth-aware upscaled DoF1 if active) in `STAGE_POST_UPSCALE`, using `W_out` CoC derived from `0x8000000000` depth. (Note: foreground transparency passes `0054..0056` render over `0053` in stock order; Milestone 2 must track transparency depth/order carefully.)
- **Frame Generation & HDR/UI Composition:**
  - `dlssg_depth.comp`, `fsr3_fi_*`, and `fg_hudless.comp` capture the completed output image right after `0078` (before `0079..0080` HUD) — by forwarding `sidecar(0x8003b18000)` -> `0x800b8ffe00` at `0078`, both `vk_fsr3fi_note_picture` and `fg_hudless.comp` continue receiving a complete tonemapped + anti-aliased `W_out x H_out` HUDless buffer, and `dlssg_depth.comp` continues receiving `0x8000000000` (`1707x960 d32f`).
  - `spirv_hdr_shoulder.c` rewrites `f57691dc0f0288e1` regardless of output resolution (operates only on color curve math in `0074`).
  - `hdr_encode.frag` / `hdr_ui.frag` (`vk_hdr.c`) only run for post-swapchain non-native HDR / menu UI overlays and remain isolated in `STAGE_UI`.
- **Ultrawide (`21:9` / `3440x1440`, `dkb_wide.c`):**
  - `dkb_wide_scene` derives `W_in x H_in` as `W_out / ratio x H_out / ratio` with the `21:9` aspect already applied, and `dkb_wide` UI projection divisors scale HUD only in `0079..0080` (`STAGE_UI`). Post-tonemap sidecars scaled by `(W_out / W_in, H_out / H_in)` keep exact `21:9` aspect without double-scaling.
