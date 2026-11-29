#!/usr/bin/env python3
"""One-command local setup for roco-arena.

Creates ``.venv`` if needed, installs the package (editable + dev extras),
builds/verifies ``data/roco.db``, and prints the next command. Cross-platform:
works on macOS, Linux and Windows.

Usage:
    python3 scripts/bootstrap.py
    python3 scripts/bootstrap.py --test
    python3 scripts/bootstrap.py --skip-install
    python3 scripts/bootstrap.py --force-venv
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def venv_dir() -> Path:
    return ROOT / ".venv"


def venv_python() -> Path:
    if sys.platform == "win32":
        return venv_dir() / "Scripts" / "python.exe"
    return venv_dir() / "bin" / "python"


def run(cmd: list[str], *, cwd: Path = ROOT) -> None:
    print("+ " + " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=str(cwd))


def python_version(py: Path) -> tuple[int, int]:
    out = subprocess.check_output(
        [str(py), "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
        text=True,
    ).strip()
    major, minor = out.split(".")[:2]
    return int(major), int(minor)


def main() -> int:
    ap = argparse.ArgumentParser(description="roco-arena one-command setup")
    ap.add_argument("--skip-install", action="store_true", help="reuse the existing venv/deps")
    ap.add_argument("--test", action="store_true", help="run pytest after setup")
    ap.add_argument("--force-venv", action="store_true", help="delete and recreate .venv")
    args = ap.parse_args()

    uv = shutil.which("uv")
    if sys.version_info < (3, 12) and not uv:
        raise SystemExit(
            "需要 Python 3.12+，或先安装 uv：\n"
            "  macOS:   brew install uv\n"
            "  Windows: winget install astral-sh.uv\n"
            "  Linux:   curl -LsSf https://astral.sh/uv/install.sh | sh\n"
            "安装后重新运行: python3 scripts/bootstrap.py"
        )

    if args.force_venv and venv_dir().exists():
        shutil.rmtree(venv_dir())

    py = venv_python()
    if not py.exists():
        if uv:
            run([uv, "venv", "--python", "3.12", str(venv_dir())])
        else:
            base = shutil.which("python3.12") or sys.executable
            run([base, "-m", "venv", str(venv_dir())])
        py = venv_python()

    if not py.exists():
        raise SystemExit(f"虚拟环境创建失败: {py}")

    version = python_version(py)
    if version < (3, 12):
        raise SystemExit(
            f"现有 .venv 是 Python {version[0]}.{version[1]}，项目要求 3.12+；"
            "运行 python3 scripts/bootstrap.py --force-venv 重建"
        )

    if not args.skip_install:
        if uv:
            run([uv, "pip", "install", "--python", str(py), "-e", ".[dev]"])
        else:
            run([str(py), "-m", "pip", "install", "-e", ".[dev]"])

    run([str(py), "-m", "roco_arena", "setup"])

    if args.test:
        run([str(py), "-m", "pytest", "-q"])

    print("\n完成。启动本地 Web：")
    print(f"  {py} -m roco_arena serve --port 8765")
    print("然后打开 http://127.0.0.1:8765/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
