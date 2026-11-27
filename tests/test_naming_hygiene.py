from __future__ import annotations

import re
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

LEGACY_TOKENS: tuple[str, ...] = (
    "o" "ot",
    "l" "ongshot",
    "t" "otk",
    "hy" "rule",
    "PPSA" "99198",
    "PPSA" "99199",
)

LEGACY_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(tok) for tok in LEGACY_TOKENS) + r")\b",
    re.IGNORECASE,
)

FORBIDDEN_EXTENSIONS = (".xci", ".nsp", ".nup", ".keys")
FORBIDDEN_DIRS = ("romfs", "exefs")
FORBIDDEN_KEY_FILENAMES = ("prod.keys", "title.keys")
EXCLUDED_FILENAMES = ("eboot.bin",)
SKIP_DIR_PARTS = frozenset(
    {
        ".git",
        "third_party",
        "build",
        "out",
        ".pytest_cache",
        "__pycache__",
        ".venv",
    }
)


def _iter_repo_files(root: Path) -> list[Path]:
    """Return non-ignored, non-skipped files under *root*."""
    files: list[Path] = []
    if (root / ".git").exists():
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"],
            check=True,
            capture_output=True,
            text=True,
        )
        candidates = [root / line for line in res.stdout.splitlines() if line]
    else:
        candidates = list(root.rglob("*"))

    for path in candidates:
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_DIR_PARTS for part in rel.parts):
            continue
        files.append(path)

    return sorted(files)


def scan_repo_hygiene(root: Path) -> list[str]:
    """Scan *root* for forbidden game dumps, key files, and legacy tokens."""
    violations: list[str] = []

    for path in _iter_repo_files(root):
        rel = path.relative_to(root)
        rel_str = rel.as_posix()

        dir_parts = [part.lower() for part in rel.parts[:-1]]
        bad_dirs = [d for d in FORBIDDEN_DIRS if d in dir_parts]
        if bad_dirs:
            violations.append(f"forbidden directory {bad_dirs[0]}: {rel_str}")

        name_lower = rel.name.lower()
        if name_lower in EXCLUDED_FILENAMES:
            continue

        if path.suffix.lower() in FORBIDDEN_EXTENSIONS or name_lower in FORBIDDEN_KEY_FILENAMES:
            violations.append(f"forbidden file/extension: {rel_str}")
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        match = LEGACY_PATTERN.search(content)
        if match:
            violations.append(f"legacy token '{match.group(0)}' in {rel_str}")

    return violations


def test_detector_catches_forbidden_tokens_and_dumps(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.c").write_text(
        "// dkb-ps5-recomp PPSA99200\nint main(void) { return 0; }\n",
        encoding="utf-8",
    )
    (tmp_path / "eboot.bin").write_bytes(b"\x7fELF\x00\x00\x00\x00")

    assert scan_repo_hygiene(tmp_path) == []

    (tmp_path / "src" / "bad.c").write_text(
        f"// invalid ref: {LEGACY_TOKENS[0]}\n",
        encoding="utf-8",
    )
    (tmp_path / "romfs").mkdir()
    (tmp_path / "romfs" / "test.nsp").write_bytes(b"NSP")
    (tmp_path / "prod.keys").write_text("key = 00\n", encoding="utf-8")

    violations = scan_repo_hygiene(tmp_path)
    joined = "\n".join(violations)
    assert "src/bad.c" in joined
    assert "romfs/test.nsp" in joined
    assert "prod.keys" in joined


def test_repo_has_zero_hygiene_violations() -> None:
    violations = scan_repo_hygiene(PROJECT_ROOT)
    assert violations == [], f"Hygiene violations found: {violations}"


def test_readme_exists_with_title_id_and_license() -> None:
    readme = PROJECT_ROOT / "README.md"
    assert readme.is_file(), "README.md must exist at repository root"
    content = readme.read_text(encoding="utf-8")
    for required in ("dkb-ps5-recomp", "PPSA99200", "GPL-3.0-or-later", "Donkey Kong Bananza"):
        assert required in content, f"README.md missing required string: {required}"
