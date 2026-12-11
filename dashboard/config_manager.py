from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:  # pragma: no cover
        tomllib = None  # type: ignore

from .models import (
    ConfigBackupInfo,
    ConfigFileContent,
    ConfigFileRef,
    ConfigFormat,
    ConfigSaveResult,
    UnitCreateRequest,
)

COMMON_CONFIG_NAMES = [
    ".env",
    "local.env",
    "config.yaml",
    "config.yml",
    "config.json",
    "config.toml",
    "settings.yaml",
    "settings.yml",
    "settings.json",
    "settings.toml",
]

ENV_LINE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*=.*$")
UNIT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,120}$")


def validate_unit_name(raw_unit: str) -> str:
    """Validate and normalize a systemd --user service unit name."""
    name = raw_unit.strip()
    if not name:
        raise ValueError("Unit name cannot be empty")
    if "/" in name or "\\" in name or ".." in name:
        raise ValueError("Unit name must not contain path separators")
    if not name.endswith(".service"):
        if "." in name:
            raise ValueError("Only .service units can be generated here")
        name = f"{name}.service"
    stem = name[: -len(".service")]
    if not UNIT_NAME_RE.match(stem):
        raise ValueError(
            "Unit name may only contain letters, digits, '.', '_', '-', '@' and must start with alphanumeric"
        )
    return name


def expand_systemd_path(raw: str) -> str:
    """Expand common systemd --user specifiers (%h, %t, ~)."""
    home = str(Path.home())
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid() if hasattr(os, 'getuid') else 1000}")
    val = raw.strip().strip('"').strip("'")
    val = val.replace("%h", home).replace("%t", runtime)
    return os.path.expanduser(val)


def render_systemd_unit(
    req: UnitCreateRequest,
    resolved_env_file: Optional[str] = None,
    resolved_log_file: Optional[str] = None,
    log_directive: str = "append",
) -> str:
    """Render a clean systemd --user .service unit matching meetbot/install.sh conventions."""
    desc = req.description.strip() or f"{req.name.strip()} — локальный сервис"
    wd = req.working_dir.strip()
    exec_start = req.exec_start.strip()

    lines: List[str] = [
        "[Unit]",
        f"Description={desc}",
        "",
        "[Service]",
        f"WorkingDirectory={wd}",
    ]

    if resolved_env_file:
        lines.append(f"EnvironmentFile=-{resolved_env_file}")

    for k, v in req.environment.items():
        key = k.strip()
        if not key:
            continue
        safe_val = v.replace("\\", "\\\\").replace('"', '\\"')
        if " " in safe_val or "\t" in safe_val:
            lines.append(f'Environment="{key}={safe_val}"')
        else:
            lines.append(f"Environment={key}={safe_val}")

    lines.append(f"ExecStart={exec_start}")
    if resolved_log_file:
        lines.append(f"StandardOutput={log_directive}:{resolved_log_file}")
        lines.append(f"StandardError={log_directive}:{resolved_log_file}")
    lines.append(f"Restart={req.restart_policy}")
    if req.restart_policy != "no":
        lines.append(f"RestartSec={req.restart_sec}")
    if req.no_new_privileges:
        lines.append("NoNewPrivileges=true")
    if req.umask.strip():
        lines.append(f"UMask={req.umask.strip()}")

    lines.extend([
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ])
    return "\n".join(lines)


def detect_format(path: str) -> ConfigFormat:
    lower = path.lower()
    if lower.endswith(".service") or lower.endswith(".timer") or lower.endswith(".socket"):
        return "systemd"
    if lower.endswith(".env") or os.path.basename(lower) == ".env":
        return "env"
    if lower.endswith(".json"):
        return "json"
    if lower.endswith(".yaml") or lower.endswith(".yml"):
        return "yaml"
    if lower.endswith(".toml"):
        return "toml"
    return "text"


def _logical_unit_lines(text: str) -> List[str]:
    """Join systemd backslash-continued lines cleanly."""
    out: List[str] = []
    buf = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not buf and (not stripped or stripped.startswith("#") or stripped.startswith(";")):
            continue
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
        else:
            out.append((buf + raw).strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def parse_unit_file(unit_path: str) -> Dict[str, object]:
    """Parse key directives from a systemd unit file without failing on repeated keys."""
    result: Dict[str, object] = {
        "description": "",
        "working_dir": None,
        "exec_start": None,
        "env_files": [],
        "port": None,
        "log_file": None,
    }
    p = Path(unit_path)
    if not p.is_file():
        return result

    env_files: List[str] = []
    env_port: Optional[int] = None
    try:
        raw_text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return result

    for line in _logical_unit_lines(raw_text):
        if line.startswith("Description=") and not result["description"]:
            result["description"] = line.split("=", 1)[1].strip()
        elif line.startswith("WorkingDirectory="):
            raw_wd = line.split("=", 1)[1].strip()
            if raw_wd.startswith("-"):
                raw_wd = raw_wd[1:].strip()
            result["working_dir"] = expand_systemd_path(raw_wd)
        elif line.startswith("ExecStart="):
            val = line.split("=", 1)[1].strip()
            if val:
                cleaned = val.lstrip("-@+!:")
                result["exec_start"] = cleaned
                m = re.search(r"(?:--port|-p)(?:\s+|=)(\d{2,5})\b", cleaned)
                if not m:
                    m = re.search(r"(?:127\.0\.0\.1|0\.0\.0\.0|localhost):(\d{2,5})\b", cleaned)
                if m:
                    port_val = int(m.group(1))
                    if 1 <= port_val <= 65535:
                        result["port"] = port_val
        elif line.startswith("EnvironmentFile="):
            val = line.split("=", 1)[1].strip()
            if val.startswith("-"):
                val = val[1:].strip()
            expanded = expand_systemd_path(val)
            if expanded:
                env_files.append(expanded)
        elif line.startswith("Environment="):
            val = line.split("=", 1)[1].strip().strip('"')
            m_env = re.search(r"\b(?:[A-Z0-9_]*PORT)=(\d{2,5})\b", val)
            if m_env:
                cand = int(m_env.group(1))
                if 1 <= cand <= 65535:
                    env_port = cand
        elif line.startswith("StandardOutput=") or line.startswith("StandardError="):
            val = line.split("=", 1)[1].strip()
            for prefix in ("append:", "file:", "truncate:"):
                if val.startswith(prefix):
                    expanded = expand_systemd_path(val[len(prefix) :])
                    if expanded and not result["log_file"]:
                        result["log_file"] = expanded
                    break

    if result["port"] is None and env_port is not None:
        result["port"] = env_port

    result["env_files"] = env_files
    return result


def validate_config_syntax(fmt: ConfigFormat, content: str) -> Tuple[bool, Optional[str]]:
    """Validate config file syntax. Returns (is_valid, error_message)."""
    if fmt == "json":
        try:
            json.loads(content)
            return True, None
        except json.JSONDecodeError as exc:
            return False, f"JSON syntax error at line {exc.lineno}, col {exc.colno}: {exc.msg}"

    if fmt == "yaml":
        try:
            yaml.safe_load(content)
            return True, None
        except yaml.YAMLError as exc:
            return False, f"YAML syntax error: {exc}"

    if fmt == "toml":
        if tomllib is None:
            return True, None
        try:
            tomllib.loads(content)
            return True, None
        except Exception as exc:
            return False, f"TOML syntax error: {exc}"

    if fmt == "env":
        for idx, raw in enumerate(content.splitlines(), start=1):
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[len("export "):].strip()
            if not ENV_LINE_RE.match(stripped):
                return False, f"Invalid env entry on line {idx}: expected KEY=VALUE"
        return True, None

    if fmt == "systemd":
        has_section = False
        for idx, raw in enumerate(content.splitlines(), start=1):
            stripped = raw.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith(";"):
                continue
            if stripped.startswith("[") and stripped.endswith("]"):
                has_section = True
                continue
            if "=" not in stripped:
                return False, f"Invalid systemd directive on line {idx}: missing '='"
        if not has_section:
            return False, "Systemd unit must contain at least one section like [Unit] or [Service]"
        return True, None

    return True, None


class ConfigManager:
    """Manages safe discovery, reading, validation, writing, and backup/restore of service configs."""

    def __init__(self, backup_root: Path) -> None:
        self.backup_root = backup_root
        self.backup_root.mkdir(parents=True, exist_ok=True)

    def discover_configs(
        self,
        unit_path: Optional[str],
        working_dir: Optional[str],
        extra_paths: List[str],
    ) -> List[ConfigFileRef]:
        seen: set[str] = set()
        refs: List[ConfigFileRef] = []

        def add_path(raw_path: str, label: Optional[str] = None, readonly_hint: bool = False) -> None:
            expanded = os.path.abspath(expand_systemd_path(raw_path))
            if expanded in seen:
                return
            seen.add(expanded)
            p = Path(expanded)
            exists = p.exists() and p.is_file()
            writable = os.access(expanded, os.W_OK) if exists else os.access(str(p.parent), os.W_OK)
            size_bytes = p.stat().st_size if exists else 0
            modified_at = (
                dt.datetime.fromtimestamp(p.stat().st_mtime, tz=dt.timezone.utc).isoformat()
                if exists
                else None
            )
            refs.append(
                ConfigFileRef(
                    path=expanded,
                    label=label or p.name,
                    format=detect_format(expanded),
                    exists=exists,
                    writable=writable,
                    readonly_hint=readonly_hint,
                    size_bytes=size_bytes,
                    modified_at=modified_at,
                )
            )

        if unit_path:
            parsed = parse_unit_file(unit_path)
            for env_file in parsed.get("env_files", []):  # type: ignore[union-attr]
                ef = str(env_file)
                is_install_env = os.path.basename(ef) == "install.env"
                add_path(ef, label=os.path.basename(ef), readonly_hint=is_install_env)
            add_path(unit_path, label=os.path.basename(unit_path))

        if working_dir and os.path.isdir(working_dir):
            for name in COMMON_CONFIG_NAMES:
                candidate = os.path.join(working_dir, name)
                if os.path.isfile(candidate):
                    add_path(candidate, label=name)

        for extra in extra_paths:
            if extra.strip():
                add_path(extra.strip())

        return refs

    def _backup_dir_for(self, service_id: str, file_path: str) -> Path:
        file_hash = hashlib.sha1(file_path.encode("utf-8")).hexdigest()[:10]
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(file_path))
        d = self.backup_root / service_id / f"{safe_name}_{file_hash}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_backups(self, service_id: str, file_path: str) -> List[ConfigBackupInfo]:
        bdir = self._backup_dir_for(service_id, file_path)
        items: List[ConfigBackupInfo] = []
        for entry in sorted(bdir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if entry.is_file():
                st = entry.stat()
                items.append(
                    ConfigBackupInfo(
                        name=entry.name,
                        created_at=dt.datetime.fromtimestamp(st.st_mtime, tz=dt.timezone.utc).isoformat(),
                        size_bytes=st.st_size,
                    )
                )
        return items[:25]

    def read_config(self, service_id: str, allowed_refs: List[ConfigFileRef], requested_path: str) -> ConfigFileContent:
        target = self._resolve_allowed(allowed_refs, requested_path)
        p = Path(target.path)
        content = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        return ConfigFileContent(
            path=target.path,
            label=target.label,
            format=target.format,
            content=content,
            exists=p.is_file(),
            writable=target.writable,
            readonly_hint=target.readonly_hint,
            backups=self.list_backups(service_id, target.path),
        )

    def write_config(
        self,
        service_id: str,
        allowed_refs: List[ConfigFileRef],
        requested_path: str,
        content: str,
        validate_syntax: bool = True,
    ) -> ConfigSaveResult:
        target = self._resolve_allowed(allowed_refs, requested_path)
        if validate_syntax:
            ok, err = validate_config_syntax(target.format, content)
            if not ok:
                return ConfigSaveResult(
                    ok=False,
                    path=target.path,
                    message=err or "Syntax validation failed",
                )

        p = Path(target.path)
        backup_name: Optional[str] = None
        if p.is_file():
            bdir = self._backup_dir_for(service_id, target.path)
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            backup_name = f"{stamp}.bak"
            shutil.copy2(p, bdir / backup_name)

        p.parent.mkdir(parents=True, exist_ok=True)
        existing_mode = p.stat().st_mode if p.is_file() else None
        p.write_text(content, encoding="utf-8")
        if existing_mode is not None:
            try:
                os.chmod(p, existing_mode)
            except OSError:
                pass
        elif target.format == "env":
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass

        return ConfigSaveResult(
            ok=True,
            path=target.path,
            backup_name=backup_name,
            message="Configuration saved with automatic backup" if backup_name else "Configuration created",
        )

    def restore_backup(
        self,
        service_id: str,
        allowed_refs: List[ConfigFileRef],
        requested_path: str,
        backup_name: str,
    ) -> ConfigSaveResult:
        target = self._resolve_allowed(allowed_refs, requested_path)
        if "/" in backup_name or "\\" in backup_name or ".." in backup_name:
            raise ValueError("Invalid backup name")

        bdir = self._backup_dir_for(service_id, target.path)
        backup_file = bdir / backup_name
        if not backup_file.is_file():
            raise FileNotFoundError(f"Backup '{backup_name}' not found")

        restored_content = backup_file.read_text(encoding="utf-8", errors="replace")
        return self.write_config(
            service_id=service_id,
            allowed_refs=allowed_refs,
            requested_path=target.path,
            content=restored_content,
            validate_syntax=False,
        )

    @staticmethod
    def _resolve_allowed(allowed_refs: List[ConfigFileRef], requested_path: str) -> ConfigFileRef:
        norm = os.path.abspath(os.path.expanduser(requested_path))
        for ref in allowed_refs:
            if os.path.abspath(ref.path) == norm:
                return ref
        raise PermissionError(f"Path '{requested_path}' is not in this service's allowed config list")
