from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import audit_dkb_port  # noqa: E402


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_mock_upstream(root: Path, required_exts: str, platform_h: str) -> Path:
    (root / "runtime" / "platform").mkdir(parents=True, exist_ok=True)
    (root / "runtime" / "vk_device.c").write_text(required_exts, encoding="utf-8")
    (root / "runtime" / "platform" / "platform.h").write_text(platform_h, encoding="utf-8")
    return root


def test_audit_parses_required_optional_and_platform_apis(tmp_path: Path) -> None:
    upstream = _make_mock_upstream(
        tmp_path / "dkb-pc-recomp",
        """
        static const char *const k_required_ext[] = {
            VK_KHR_SWAPCHAIN_EXTENSION_NAME,
            VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME,
            VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME,
            VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME
        };
        """,
        """
        PlatThread *plat_thread_new(PlatThreadFn fn, void *arg, const char *name);
        int plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp);
        void plat_fiber_switch(PlatFiber *to);
        uint64_t plat_now_ns(void);
        void plat_mutex_lock(PlatMutex *m);
        int plat_mem_reserve(uint64_t addr, uint64_t n, int watch);
        _Noreturn void plat_exit(int code);
        int plat_file_exists(const char *path);
        int plat_dir_exists(const char *path);
        int plat_mem_avail(uint64_t *avail, uint64_t *swap_free, uint64_t *total, int *has_swap);
        void plat_cpu_load(PlatLoad *l, float *total_pct, float *proc_pct, float *temp_c);
        PlatChild *plat_child_start(const char *exe, const char *arg, uint32_t *err);
        """,
    )

    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(
        b"\x00".join(
            [
                b"vk_icdGetInstanceProcAddr",
                b"VK_KHR_swapchain",
                b"VK_KHR_push_descriptor",
                b"VK_EXT_depth_clip_control",
                b"VK_EXT_external_memory_host",
                b"VK_KHR_display",
                b"VK_EXT_mesh_shader",
                b"VK_AMD_buffer_marker",
                b"VK_EXT_descriptor_buffer_fake_prefix",
            ]
        )
        + b"\x00"
    )

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == []
    assert report["required_extensions"]["VK_KHR_swapchain"] is True
    assert report["required_extensions"]["VK_EXT_external_memory_host"] is True
    assert report["optional_extensions"]["VK_EXT_mesh_shader"] is True
    assert report["optional_extensions"]["VK_EXT_descriptor_buffer"] is False
    assert "plat_mem_avail" in report["platform_apis"]["telemetry_child"]
    assert "plat_cpu_load" in report["platform_apis"]["telemetry_child"]
    assert "plat_cpu_load" not in report["platform_apis"]["threads"]
    assert "plat_dir_exists" in report["platform_apis"]["files_fs"]
    assert "other" not in report["platform_apis"]
    assert "plat_mem_reserve" in report["platform_apis"]["virtual_mem"]

    md_out = tmp_path / "PORT_INVENTORY.md"
    json_out = tmp_path / "port_inventory.json"
    audit_dkb_port.write_inventory(report, md_out, json_out)
    assert "VK_KHR_swapchain" in md_out.read_text(encoding="utf-8")
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["required_ext_missing"] == []


def test_audit_flags_missing_required_extension(tmp_path: Path) -> None:
    upstream = _make_mock_upstream(
        tmp_path / "dkb-pc-recomp",
        "static const char *const k_required_ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME };",
        "",
    )
    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(b"VK_KHR_swapchain\x00VK_EXT_external_memory_host_extra\x00")

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == ["VK_EXT_external_memory_host"]


def test_check_icd_symbol_with_mock_llvm_nm(tmp_path: Path) -> None:
    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(b"MOCK_ARCHIVE\x00")

    nm_present = tmp_path / "llvm-nm-present"
    _write_executable(
        nm_present,
        "#!/usr/bin/env sh\necho '0000000000000000 T vk_icdGetInstanceProcAddr'\n",
    )
    nm_absent = tmp_path / "llvm-nm-absent"
    _write_executable(
        nm_absent,
        "#!/usr/bin/env sh\necho '0000000000000000 T vk_icdGetInstanceProcAddr_other'\n",
    )

    assert audit_dkb_port.check_icd_symbol(radeon_a, nm_present) is True
    assert audit_dkb_port.check_icd_symbol(radeon_a, nm_absent) is False

    upstream = _make_mock_upstream(
        tmp_path / "dkb-pc-recomp",
        "static const char *const k_required_ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME };",
        "",
    )
    radeon_a.write_bytes(b"VK_KHR_swapchain\x00")
    assert audit_dkb_port.audit_upstream(upstream, radeon_a, nm_present)["has_vk_icdGetInstanceProcAddr"] is True
    assert audit_dkb_port.audit_upstream(upstream, radeon_a, nm_absent)["has_vk_icdGetInstanceProcAddr"] is False


def test_main_cli_exit_codes_and_env_upstream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream = _make_mock_upstream(
        tmp_path / "env-upstream",
        "static const char *const k_required_ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME };",
        "void plat_cpu_load(PlatLoad *l, float *total_pct, float *proc_pct, float *temp_c);",
    )
    monkeypatch.setenv("DKB_UPSTREAM_SRC", str(upstream))
    assert audit_dkb_port.resolve_upstream_root(None) == upstream.resolve()

    nm_present = tmp_path / "llvm-nm"
    _write_executable(
        nm_present,
        "#!/usr/bin/env sh\necho '0000000000000000 T vk_icdGetInstanceProcAddr'\n",
    )

    radeon_ok = tmp_path / "ok.a"
    radeon_ok.write_bytes(b"VK_KHR_swapchain\x00VK_EXT_external_memory_host\x00")
    md_ok = tmp_path / "ok.md"
    json_ok = tmp_path / "ok.json"
    rc_ok = audit_dkb_port.main(
        [
            "--radeon-a",
            str(radeon_ok),
            "--llvm-nm",
            str(nm_present),
            "--md-out",
            str(md_ok),
            "--json-out",
            str(json_ok),
        ]
    )
    assert rc_ok == 0
    data_ok = json.loads(json_ok.read_text(encoding="utf-8"))
    assert data_ok["required_ext_missing"] == []
    assert data_ok["has_vk_icdGetInstanceProcAddr"] is True
    assert "plat_cpu_load" in data_ok["platform_apis"]["telemetry_child"]

    radeon_missing = tmp_path / "missing.a"
    radeon_missing.write_bytes(b"VK_KHR_swapchain\x00")
    rc_fail = audit_dkb_port.main(
        [
            "--radeon-a",
            str(radeon_missing),
            "--llvm-nm",
            str(nm_present),
            "--md-out",
            str(tmp_path / "fail.md"),
            "--json-out",
            str(tmp_path / "fail.json"),
        ]
    )
    assert rc_fail == 1


def test_real_upstream_audit_if_present() -> None:
    upstream = audit_dkb_port.resolve_upstream_root(None)
    if not upstream.is_dir():
        pytest.skip(f"Upstream repo not available at {upstream}")
    vk_dev = (upstream / "runtime" / "vk_device.c").read_text(encoding="utf-8")
    req = audit_dkb_port.parse_required_vk_extensions(vk_dev)
    assert req == [
        "VK_KHR_swapchain",
        "VK_KHR_push_descriptor",
        "VK_EXT_depth_clip_control",
        "VK_EXT_external_memory_host",
    ]
    plat_h = (upstream / "runtime" / "platform" / "platform.h").read_text(encoding="utf-8")
    groups = audit_dkb_port.catalog_platform_apis(plat_h)
    assert sum(len(v) for v in groups.values()) >= 80
    assert "plat_cpu_load" in groups["telemetry_child"]
    assert "plat_dir_exists" in groups["files_fs"]
    assert "other" not in groups
