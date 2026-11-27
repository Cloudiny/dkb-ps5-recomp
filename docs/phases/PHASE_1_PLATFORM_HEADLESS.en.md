> 🌐 **Language / Idioma:** **English** | [Español](PHASE_1_PLATFORM_HEADLESS.md)

# Phase 1 — PS5 Platform Layer, DMEM Memory Manager & Headless `nnMain` Boot

- **Checkpoint Tag:** `phase-1-verified`
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Prev: Phase 0](PHASE_0_TOOLCHAIN_SMOKE.en.md) · [Next: Phase 2](PHASE_2_SHADERS_RADV_FRAME.en.md)

## Summary & Verified Outcomes

Phase 1 implemented the native PS5 platform adapter (`ps5/dkb_platform_ps5.c`) and sparse 2-level 512 GiB guest virtual memory manager (`ps5/dkb_mem_ps5.c`), lifting and cross-compiling the upstream Horizon OS runtime and game executable into a signed headless PS5 FSELF:

- **Sparse 512 GiB Guest Page Table:** 2-level L1/L2 directory backed by 64 KiB physical PS5 Direct Memory (`DMEM`) units with 16 KiB hardware protection and SIGSEGV/SIGBUS demand-commit handler.
- **Per-User PS5 Save Isolation:** Queries `sceUserServiceGetInitialUser()` at startup and isolates saves per PS5 profile under `/data/dkb-ps5/saves/user_<uid_hex>/`.
- **Headless Runtime & FSELF:** Built `build/libdkbrt_headless_ps5.a` and signed `out/PPSA99200-headless/eboot.bin` (`integrity: valid`, `0` unresolved `U` imports).

For the full Spanish specification and verification metrics, see [PHASE_1_PLATFORM_HEADLESS.md](PHASE_1_PLATFORM_HEADLESS.md).
