from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import audit_dkb_port  # noqa: E402


def test_audit_parses_required_optional_and_platform_apis(tmp_path: Path) -> None:
    upstream = tmp_path / "dkb-pc-recomp"
    (upstream / "runtime" / "platform").mkdir(parents=True)

    (upstream / "runtime" / "vk_device.c").write_text(
        """
        static const char *const k_required_ext[] = {
            VK_KHR_SWAPCHAIN_EXTENSION_NAME,
            VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME,
            VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME,
            VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME
        };
        """,
        encoding="utf-8",
    )
    (upstream / "runtime" / "platform" / "platform.h").write_text(
        """
        PlatThread *plat_thread_new(PlatThreadFn fn, void *arg, const char *name);
        int plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp);
        void plat_fiber_switch(PlatFiber *to);
        uint64_t plat_now_ns(void);
        void plat_mutex_lock(PlatMutex *m);
        int plat_mem_reserve(uint64_t addr, uint64_t n, int watch);
        _Noreturn void plat_exit(int code);
        int plat_file_exists(const char *path);
        int plat_mem_avail(uint64_t *avail, uint64_t *swap_free, uint64_t *total, int *has_swap);
        PlatChild *plat_child_start(const char *exe, const char *arg, uint32_t *err);
        """,
        encoding="utf-8",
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
            ]
        )
    )

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == []
    assert report["required_extensions"]["VK_KHR_swapchain"] is True
    assert report["required_extensions"]["VK_EXT_external_memory_host"] is True
    assert report["optional_extensions"]["VK_EXT_mesh_shader"] is True
    assert report["optional_extensions"]["VK_EXT_descriptor_buffer"] is False
    assert "plat_mem_avail" in report["platform_apis"]["telemetry_child"]
    assert "plat_mem_reserve" in report["platform_apis"]["virtual_mem"]

    md_out = tmp_path / "PORT_INVENTORY.md"
    json_out = tmp_path / "port_inventory.json"
    audit_dkb_port.write_inventory(report, md_out, json_out)
    assert "VK_KHR_swapchain" in md_out.read_text(encoding="utf-8")
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["required_ext_missing"] == []


def test_audit_flags_missing_required_extension(tmp_path: Path) -> None:
    upstream = tmp_path / "dkb-pc-recomp"
    (upstream / "runtime" / "platform").mkdir(parents=True)
    (upstream / "runtime" / "vk_device.c").write_text(
        "static const char *const k_required_ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME };",
        encoding="utf-8",
    )
    (upstream / "runtime" / "platform" / "platform.h").write_text("", encoding="utf-8")
    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(b"VK_KHR_swapchain\x00")

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == ["VK_EXT_external_memory_host"]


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
