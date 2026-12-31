# dkb-ps5-recomp — Rule 12b Loose Files staging & Fast Update tests.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from pathlib import Path
from unittest import mock

from builder import cli


def test_loose_build_stages_self_contained_title_dir(tmp_path: Path, monkeypatch) -> None:
    """Rule 12b: full loose build stages shader-cache/ & prompts inside title_dir/ even with external dirs."""
    out_root = tmp_path / "out"
    title_dir = out_root / "PPSA99200-vulkan"
    ext_shaders = out_root / "shader_cache"
    ext_prompts = out_root / "ext_prompts"
    game_dir = tmp_path / "dump"
    (game_dir / "exefs").mkdir(parents=True)
    (game_dir / "romfs").mkdir(parents=True)

    commands: list[list[str]] = []

    def fake_run_logged(cmd: list[str], *, cwd: Path, env: dict, log_cb=None) -> None:
        commands.append(list(cmd))
        script = Path(cmd[1]).name
        if script == "build_dkb_ps5.py":
            title_dir.mkdir(parents=True, exist_ok=True)
            (title_dir / "eboot.bin").write_bytes(b"FSELF")
            (title_dir / "game" / "romfs").mkdir(parents=True, exist_ok=True)
            (title_dir / "game" / "romfs" / "romfs.bin").write_bytes(b"ROMFS")
            (title_dir / "game" / "romfs" / "index.json").write_text("{}", encoding="utf-8")
            (title_dir / "game" / "exefs").mkdir(parents=True, exist_ok=True)
            (title_dir / "game" / "exefs" / "main").write_bytes(b"MAIN")
        elif script == "prepare_ps5_shaders.py":
            out_idx = cmd.index("--out-dir") + 1
            sc_out = Path(cmd[out_idx])
            sc_out.mkdir(parents=True, exist_ok=True)
            (sc_out / "shader-cache.pack").write_bytes(b"TKSPACK1")
            (sc_out / "dkb_xlate.id").write_text("a" * 64 + "\n", encoding="ascii")
            (sc_out / "nvn2-origins.bin").write_bytes(b"ORIG")
            (sc_out / "shader-prepared.bin").write_bytes(b"TOTKSPRP")
        elif script == "gen_ps5_dkb_ini.py":
            out_idx = cmd.index("--out") + 1
            Path(cmd[out_idx]).write_text("[paths]\n", encoding="utf-8")
        elif script == "gen_ps_prompts.py":
            out_idx = cmd.index("--out-dir") + 1
            p_out = Path(cmd[out_idx])
            p_out.mkdir(parents=True, exist_ok=True)
            (p_out / "manifest.tsv").write_text("a\tb\n", encoding="utf-8")

    monkeypatch.setattr(cli, "_run_logged", fake_run_logged)
    monkeypatch.setattr(cli, "generate_dkb_artwork", lambda dst, options=None: dst.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(cli, "generate_ps5_home_dds", lambda dst, options=None: None)
    monkeypatch.delenv("DKB_WORK_ROOT", raising=False)
    monkeypatch.delenv("PORT_WORK_ROOT", raising=False)

    eboot = cli.run_build_pipeline(
        game_dir=game_dir,
        title_dir=title_dir,
        shaders_dir=ext_shaders,
        prompts_dir=ext_prompts,
        prompts_layout="western",
        include_shaders=True,
        include_prompts=True,
        eboot_only=False,
    )

    assert eboot == title_dir / "eboot.bin"
    # Shaders mirrored into hyphenated title_dir/shader-cache/
    assert (title_dir / "shader-cache" / "shader-cache.pack").read_bytes() == b"TKSPACK1"
    assert (title_dir / "shader-cache" / "dkb_xlate.id").read_text(encoding="ascii").strip() == "a" * 64
    assert (title_dir / "shader-cache" / "nvn2-origins.bin").read_bytes() == b"ORIG"
    assert (title_dir / "shader-cache" / "shader-prepared.bin").read_bytes() == b"TOTKSPRP"
    # Prompts mirrored into title_dir/romfs-patches-ps/
    assert (title_dir / "romfs-patches-ps" / "manifest.tsv").is_file()
    # --pack-romfs was passed
    build_cmd = commands[0]
    assert "--pack-romfs" in build_cmd
    # No leaked extracted-dumps directory in out_root
    assert not (out_root / "extracted-dumps").exists()


def test_eboot_only_fast_update_skips_romfs_shaders_and_prompts(tmp_path: Path, monkeypatch) -> None:
    """Fast Update (eboot_only=True) passes --no-pack-romfs and skips shader prep & prompts."""
    out_root = tmp_path / "out"
    title_dir = out_root / "PPSA99200-vulkan"
    game_dir = tmp_path / "dump"
    (game_dir / "exefs").mkdir(parents=True)

    scripts_run: list[str] = []
    build_cmds: list[list[str]] = []

    def fake_run_logged(cmd: list[str], *, cwd: Path, env: dict, log_cb=None) -> None:
        script = Path(cmd[1]).name
        scripts_run.append(script)
        if script == "build_dkb_ps5.py":
            build_cmds.append(list(cmd))
            title_dir.mkdir(parents=True, exist_ok=True)
            (title_dir / "eboot.bin").write_bytes(b"FSELF")
        elif script == "gen_ps5_dkb_ini.py":
            out_idx = cmd.index("--out") + 1
            Path(cmd[out_idx]).write_text("[paths]\n", encoding="utf-8")

    monkeypatch.setattr(cli, "_run_logged", fake_run_logged)
    monkeypatch.setattr(cli, "generate_dkb_artwork", lambda dst, options=None: dst.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(cli, "generate_ps5_home_dds", lambda dst, options=None: None)

    eboot = cli.run_build_pipeline(
        game_dir=game_dir,
        title_dir=title_dir,
        include_shaders=True,
        include_prompts=True,
        eboot_only=True,
    )

    assert eboot == title_dir / "eboot.bin"
    assert "--no-pack-romfs" in build_cmds[0]
    assert "prepare_ps5_shaders.py" not in scripts_run
    assert "gen_ps_prompts.py" not in scripts_run
    assert not (title_dir / "shader-cache").exists()
