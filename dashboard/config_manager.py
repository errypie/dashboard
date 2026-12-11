from __future__ import annotations

import configparser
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


def parse_unit_file(unit_path: str) -> Dict[str, object]:
    """Parse key directives from a systemd unit file without failing on repeated keys."""
    result: Dict[str, object] = {
        "description": "",
        "working_dir": None,
        "exec_start": None,
        "env_files": [],
        "port": None,
    }
    p = Path(unit_path)
    if not p.is_file():
        return result

    env_files: List[str] = []
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return result

    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("Description=") and not result["description"]:
            result["description"] = line.split("=", 1)[1].strip()
        elif line.startswith("WorkingDirectory="):
            result["working_dir"] = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("ExecStart="):
            val = line.split("=", 1)[1].strip()
            if val:
                result["exec_start"] = val
                m = re.search(r"(?:--port|-p)\s+(\d{2,5})\b", val)
                if not m:
                    m = re.search(r":(\d{4,5})\b", val)
                if m:
                    result["port"] = int(m.group(1))
        elif line.startswith("EnvironmentFile="):
            val = line.split("=", 1)[1].strip()
            if val.startswith("-"):
                val = val[1:].strip()
            val = val.strip('"')
            if val:
                env_files.append(val)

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
        # Systemd units allow repeated keys (e.g. EnvironmentFile=, Environment=),
        # so validate section headers and key=value structure cleanly.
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

    # Fallback check with configparser not needed for plain text
    _ = configparser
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
            expanded = os.path.abspath(os.path.expanduser(raw_path))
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
        # Preserve permissions if file exists, otherwise keep restricted 0600 for env files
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
