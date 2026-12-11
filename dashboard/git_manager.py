from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import List, Optional, Tuple

from .models import GitStatus, GitUpdateResult


async def _run_cmd(cmd: List[str], cwd: str, timeout: float = 120.0) -> Tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return 124, f"Command timed out after {timeout}s: {' '.join(cmd)}"
    return proc.returncode or 0, stdout.decode("utf-8", errors="replace").strip()


async def get_git_status(working_dir: Optional[str]) -> GitStatus:
    if not working_dir or not os.path.isdir(working_dir):
        return GitStatus(available=False)

    git_dir = os.path.join(working_dir, ".git")
    if not os.path.exists(git_dir):
        return GitStatus(available=False)

    rc, branch = await _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], working_dir, timeout=5)
    if rc != 0:
        return GitStatus(available=False)

    _, commit = await _run_cmd(["git", "rev-parse", "--short", "HEAD"], working_dir, timeout=5)
    _, commit_msg = await _run_cmd(["git", "log", "-1", "--pretty=%s"], working_dir, timeout=5)
    _, commit_date = await _run_cmd(["git", "log", "-1", "--pretty=%cI"], working_dir, timeout=5)
    _, porcelain = await _run_cmd(["git", "status", "--porcelain"], working_dir, timeout=5)
    _, remote_url = await _run_cmd(["git", "remote", "get-url", "origin"], working_dir, timeout=5)

    changed_lines = [line for line in porcelain.splitlines() if line.strip()]
    ahead = 0
    behind = 0
    rc_ab, ab_out = await _run_cmd(
        ["git", "rev-list", "--left-right", "--count", "@{upstream}...HEAD"],
        working_dir,
        timeout=5,
    )
    if rc_ab == 0 and "\t" in ab_out:
        parts = ab_out.split("\t")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            behind = int(parts[0])
            ahead = int(parts[1])

    return GitStatus(
        available=True,
        repo_path=working_dir,
        branch=branch or None,
        commit=commit or None,
        commit_message=commit_msg or None,
        commit_date=commit_date or None,
        dirty=len(changed_lines) > 0,
        changed_files=len(changed_lines),
        ahead=ahead,
        behind=behind,
        remote_url=remote_url if remote_url and not remote_url.startswith("fatal:") else None,
    )


async def run_git_update(
    working_dir: Optional[str],
    install_deps: bool = False,
) -> GitUpdateResult:
    if not working_dir or not os.path.isdir(working_dir):
        return GitUpdateResult(ok=False, output="Working directory is not configured or missing.")

    if not os.path.exists(os.path.join(working_dir, ".git")):
        return GitUpdateResult(ok=False, output=f"No .git repository found in {working_dir}")

    steps: List[str] = []
    chunks: List[str] = []

    steps.append("git pull --ff-only")
    rc, out = await _run_cmd(["git", "pull", "--ff-only"], working_dir, timeout=120)
    chunks.append(f"$ git pull --ff-only\n{out}")
    if rc != 0:
        status = await get_git_status(working_dir)
        return GitUpdateResult(ok=False, steps=steps, output="\n\n".join(chunks), git=status)

    if install_deps:
        root = Path(working_dir)
        req_file = root / "requirements.txt"
        venv_py = root / ".venv" / "bin" / "python"
        backend_pyproject = root / "backend" / "pyproject.toml"
        backend_venv_py = root / "backend" / ".venv" / "bin" / "python"

        if req_file.is_file() and venv_py.is_file():
            steps.append("pip install -r requirements.txt")
            rc_pip, out_pip = await _run_cmd(
                [str(venv_py), "-m", "pip", "install", "--quiet", "--no-cache-dir", "-r", str(req_file)],
                working_dir,
                timeout=240,
            )
            chunks.append(f"$ {venv_py} -m pip install -r requirements.txt\n{out_pip or 'OK'}")
            if rc_pip != 0:
                status = await get_git_status(working_dir)
                return GitUpdateResult(ok=False, steps=steps, output="\n\n".join(chunks), git=status)
        elif backend_pyproject.is_file() and backend_venv_py.is_file():
            steps.append("pip install -e backend")
            rc_pip, out_pip = await _run_cmd(
                [str(backend_venv_py), "-m", "pip", "install", "--quiet", "--no-cache-dir", "-e", str(root / "backend")],
                working_dir,
                timeout=240,
            )
            chunks.append(f"$ {backend_venv_py} -m pip install -e backend\n{out_pip or 'OK'}")
            if rc_pip != 0:
                status = await get_git_status(working_dir)
                return GitUpdateResult(ok=False, steps=steps, output="\n\n".join(chunks), git=status)

            web_dist = root / "web" / "dist" / "index.html"
            web_pkg = root / "web" / "package.json"
            if not web_dist.is_file() and web_pkg.is_file() and shutil.which("npm"):
                steps.append("npm ci && npm run build (web)")
                rc_ci, out_ci = await _run_cmd(["npm", "ci", "--no-audit", "--no-fund"], str(root / "web"), timeout=240)
                if rc_ci == 0:
                    rc_b, out_b = await _run_cmd(["npm", "run", "build"], str(root / "web"), timeout=240)
                    chunks.append(f"$ (cd web && npm ci && npm run build)\n{out_b or 'OK'}")
                    if rc_b != 0:
                        status = await get_git_status(working_dir)
                        return GitUpdateResult(ok=False, steps=steps, output="\n\n".join(chunks), git=status)
                else:
                    chunks.append(f"$ (cd web && npm ci)\n{out_ci}")
                    status = await get_git_status(working_dir)
                    return GitUpdateResult(ok=False, steps=steps, output="\n\n".join(chunks), git=status)
        else:
            chunks.append("Skipped dependency install: no .venv + requirements.txt or backend/pyproject.toml found.")

    status = await get_git_status(working_dir)
    return GitUpdateResult(ok=True, steps=steps, output="\n\n".join(chunks), git=status)
