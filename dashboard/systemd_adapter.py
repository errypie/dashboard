from __future__ import annotations

import abc
import asyncio
import datetime as dt
import json
import os
import platform
import shutil
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Dict, List, Literal, Optional, Tuple

import httpx
import psutil

from .config_manager import parse_unit_file, validate_unit_name
from .models import ActionResult, DiscoveredUnit, HealthStatus, HostTelemetry, LogEntry, ServiceAction


PRIORITY_TO_LEVEL: Dict[str, Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]] = {
    "0": "CRITICAL",
    "1": "CRITICAL",
    "2": "CRITICAL",
    "3": "ERROR",
    "4": "WARNING",
    "5": "INFO",
    "6": "INFO",
    "7": "DEBUG",
}

MAX_REASONABLE_MEM_BYTES = 1 << 50  # Guards against systemd UINT64_MAX sentinel ([not set])


@dataclass
class UnitRuntime:
    unit: str
    active_state: str = "unknown"
    sub_state: str = "unknown"
    enabled: bool = False
    pid: Optional[int] = None
    uptime_seconds: Optional[int] = None
    cpu_percent: float = 0.0
    memory_mb: float = 0.0
    restart_count: int = 0
    last_error: Optional[str] = None
    description: str = ""
    working_dir: Optional[str] = None
    unit_path: Optional[str] = None
    exec_start: Optional[str] = None
    port: Optional[int] = None
    log_file: Optional[str] = None
    env_files: List[str] = field(default_factory=list)


def get_systemd_user_unit_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "systemd" / "user"


def is_systemd_user_available() -> bool:
    if platform.system() != "Linux":
        return False
    if not shutil.which("systemctl"):
        return False
    return True


async def probe_health(port: Optional[int], health_url: Optional[str]) -> Tuple[HealthStatus, Optional[float]]:
    start = time.perf_counter()
    if health_url:
        try:
            async with httpx.AsyncClient(timeout=1.5, follow_redirects=True) as client:
                resp = await client.get(health_url)
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            if 200 <= resp.status_code < 400:
                return "healthy", latency
            if resp.status_code < 500:
                return "degraded", latency
            return "down", latency
        except Exception:
            return "down", None

    if port:
        try:
            fut = asyncio.open_connection("127.0.0.1", port)
            reader, writer = await asyncio.wait_for(fut, timeout=0.6)
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            _ = reader
            return "healthy", latency
        except Exception:
            return "down", None

    return "unknown", None


class ServiceBackend(abc.ABC):
    mode: Literal["systemd", "mock"]

    @abc.abstractmethod
    def unit_dir(self) -> Path:
        raise NotImplementedError

    def write_unit_file(self, unit: str, content: str, overwrite: bool = False) -> Path:
        norm = validate_unit_name(unit)
        udir = self.unit_dir()
        udir.mkdir(parents=True, exist_ok=True)
        target = udir / norm
        if target.exists() and not overwrite:
            raise FileExistsError(f"Unit file already exists: {target}")
        target.write_text(content, encoding="utf-8")
        return target

    @abc.abstractmethod
    async def discover_units(self, registered_units: set[str]) -> List[DiscoveredUnit]:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_runtime(self, unit: str) -> UnitRuntime:
        raise NotImplementedError

    @abc.abstractmethod
    async def control_unit(self, unit: str, action: ServiceAction) -> ActionResult:
        raise NotImplementedError

    @abc.abstractmethod
    async def daemon_reload(self) -> ActionResult:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_logs(
        self,
        unit: str,
        lines: int = 150,
        level: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[LogEntry]:
        raise NotImplementedError

    @abc.abstractmethod
    def stream_logs(self, unit: str, lines: int = 80) -> AsyncIterator[LogEntry]:
        raise NotImplementedError

    async def check_journalctl(self, unit: str) -> Tuple[bool, Optional[str]]:
        _ = unit
        return False, "mock mode"

    async def check_health(
        self,
        unit: str,
        active_state: str,
        port: Optional[int],
        health_url: Optional[str],
    ) -> Tuple[HealthStatus, Optional[float]]:
        _ = unit
        if active_state != "active":
            return ("down" if (port or health_url) else "unknown"), None
        return await probe_health(port, health_url)

    def collect_host_telemetry(
        self,
        cpu_history: List[float],
        mem_history: List[float],
        services_counts: Tuple[int, int, int, int],
    ) -> HostTelemetry:
        cpu = round(float(psutil.cpu_percent(interval=None)), 1)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        boot_ts = psutil.boot_time()
        uptime = max(0, int(time.time() - boot_ts))
        try:
            load = [round(x, 2) for x in os.getloadavg()]
        except OSError:
            load = []
        total, active, failed, inactive = services_counts
        return HostTelemetry(
            mode=self.mode,
            hostname=socket.gethostname(),
            platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
            python_version=platform.python_version(),
            systemd_unit_dir=str(self.unit_dir()),
            cpu_percent=cpu,
            memory_percent=round(float(vm.percent), 1),
            memory_used_gb=round(vm.used / (1024**3), 2),
            memory_total_gb=round(vm.total / (1024**3), 2),
            disk_percent=round(float(disk.percent), 1),
            disk_used_gb=round(disk.used / (1024**3), 1),
            disk_total_gb=round(disk.total / (1024**3), 1),
            uptime_seconds=uptime,
            load_avg=load,
            cpu_history=list(cpu_history),
            mem_history=list(mem_history),
            services_total=total,
            services_active=active,
            services_failed=failed,
            services_inactive=inactive,
        )


class RealSystemdBackend(ServiceBackend):
    """Controls real Linux systemd --user units via systemctl and journalctl."""

    mode: Literal["systemd", "mock"] = "systemd"

    def __init__(self) -> None:
        self._unit_dir = get_systemd_user_unit_dir()
        self._env = os.environ.copy()
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        runtime_dir = self._env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")
        self._env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime_dir}/bus")
        # Cache psutil.Process instances by PID so cpu_percent(interval=None) measures real delta!
        self._proc_cache: Dict[int, psutil.Process] = {}

    def unit_dir(self) -> Path:
        return self._unit_dir

    def _measure_process(self, pid: int) -> Tuple[float, float, Optional[int]]:
        """Measure CPU%, total RSS (MB, including direct children), and uptime seconds."""
        try:
            proc = self._proc_cache.get(pid)
            if proc is None or not proc.is_running():
                proc = psutil.Process(pid)
                # Prime CPU counter on first sight
                proc.cpu_percent(interval=None)
                self._proc_cache[pid] = proc
            cpu = float(proc.cpu_percent(interval=None))
            rss_bytes = proc.memory_info().rss
            for child in proc.children(recursive=True):
                try:
                    c_cached = self._proc_cache.get(child.pid)
                    if c_cached is None:
                        child.cpu_percent(interval=None)
                        self._proc_cache[child.pid] = child
                        c_cached = child
                    cpu += float(c_cached.cpu_percent(interval=None))
                    rss_bytes += c_cached.memory_info().rss
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    self._proc_cache.pop(child.pid, None)
            uptime = max(0, int(time.time() - proc.create_time()))
            # Trim stale PIDs occasionally
            if len(self._proc_cache) > 128:
                dead = [p for p, pr in self._proc_cache.items() if not pr.is_running()]
                for p in dead:
                    self._proc_cache.pop(p, None)
            return round(cpu, 1), round(rss_bytes / (1024 * 1024), 1), uptime
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            self._proc_cache.pop(pid, None)
            return 0.0, 0.0, None

    async def _run(self, args: List[str], timeout: float = 15.0) -> Tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=self._env,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return 124, "Command timed out"
        return proc.returncode or 0, out.decode("utf-8", errors="replace").strip()

    async def discover_units(self, registered_units: set[str]) -> List[DiscoveredUnit]:
        units: List[DiscoveredUnit] = []
        udir = self._unit_dir
        if not udir.is_dir():
            return units

        for path in sorted(udir.glob("*.service")):
            if not path.is_file():
                continue
            unit_name = path.name
            parsed = parse_unit_file(str(path))
            rc, state_out = await self._run(["systemctl", "--user", "is-active", unit_name], timeout=5)
            active_state = state_out.splitlines()[0].strip() if state_out else ("active" if rc == 0 else "inactive")
            units.append(
                DiscoveredUnit(
                    unit=unit_name,
                    suggested_id=unit_name.removesuffix(".service"),
                    description=str(parsed.get("description") or ""),
                    unit_path=str(path),
                    working_dir=parsed.get("working_dir"),  # type: ignore[arg-type]
                    port=parsed.get("port"),  # type: ignore[arg-type]
                    env_files=[str(x) for x in parsed.get("env_files", [])],  # type: ignore[union-attr]
                    active_state=active_state,
                    already_registered=unit_name in registered_units,
                )
            )
        return units

    async def get_runtime(self, unit: str) -> UnitRuntime:
        props = [
            "ActiveState",
            "SubState",
            "UnitFileState",
            "MainPID",
            "ActiveEnterTimestamp",
            "MemoryCurrent",
            "NRestarts",
            "FragmentPath",
            "Description",
            "WorkingDirectory",
            "Result",
        ]
        cmd = ["systemctl", "--user", "show", unit, "--no-pager"]
        for prop in props:
            cmd.append(f"--property={prop}")

        rc, out = await self._run(cmd, timeout=8)
        data: Dict[str, str] = {}
        if rc == 0:
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    data[k.strip()] = v.strip()

        active_state = data.get("ActiveState", "unknown")
        sub_state = data.get("SubState", "unknown")
        enabled = data.get("UnitFileState", "") in ("enabled", "enabled-runtime", "static")
        pid_raw = data.get("MainPID", "0")
        pid = int(pid_raw) if pid_raw.isdigit() and int(pid_raw) > 0 else None

        mem_mb = 0.0
        mem_raw = data.get("MemoryCurrent", "")
        if mem_raw.isdigit():
            mem_bytes = int(mem_raw)
            if 0 < mem_bytes < MAX_REASONABLE_MEM_BYTES:
                mem_mb = round(mem_bytes / (1024 * 1024), 1)

        cpu_percent = 0.0
        uptime_seconds: Optional[int] = None
        if pid:
            p_cpu, p_mem, p_uptime = self._measure_process(pid)
            cpu_percent = p_cpu
            if mem_mb == 0.0:
                mem_mb = p_mem
            uptime_seconds = p_uptime

        restarts_raw = data.get("NRestarts", "0")
        restarts = int(restarts_raw) if restarts_raw.isdigit() else 0

        unit_path = data.get("FragmentPath") or None
        if not unit_path:
            candidate = self._unit_dir / unit
            if candidate.is_file():
                unit_path = str(candidate)

        parsed = parse_unit_file(unit_path) if unit_path else {}
        result_val = data.get("Result", "")
        last_error = f"Result={result_val}" if active_state == "failed" and result_val and result_val != "success" else None

        return UnitRuntime(
            unit=unit,
            active_state=active_state,
            sub_state=sub_state,
            enabled=enabled,
            pid=pid,
            uptime_seconds=uptime_seconds,
            cpu_percent=cpu_percent,
            memory_mb=mem_mb,
            restart_count=restarts,
            last_error=last_error,
            description=data.get("Description") or str(parsed.get("description") or ""),
            working_dir=data.get("WorkingDirectory") or parsed.get("working_dir"),  # type: ignore[arg-type]
            unit_path=unit_path,
            exec_start=parsed.get("exec_start"),  # type: ignore[arg-type]
            port=parsed.get("port"),  # type: ignore[arg-type]
            log_file=parsed.get("log_file"),  # type: ignore[arg-type]
            env_files=[str(x) for x in parsed.get("env_files", [])],  # type: ignore[union-attr]
        )

    async def control_unit(self, unit: str, action: ServiceAction) -> ActionResult:
        rc, out = await self._run(["systemctl", "--user", action, unit], timeout=25)
        ok = rc == 0
        return ActionResult(
            ok=ok,
            action=action,
            unit=unit,
            message=f"{action} succeeded for {unit}" if ok else f"{action} failed for {unit} (exit {rc})",
            output=out,
        )

    async def daemon_reload(self) -> ActionResult:
        rc, out = await self._run(["systemctl", "--user", "daemon-reload"], timeout=15)
        return ActionResult(
            ok=rc == 0,
            action="daemon-reload",
            unit="systemd-user",
            message="systemd --user daemon reloaded" if rc == 0 else f"daemon-reload failed (exit {rc})",
            output=out,
        )

    @staticmethod
    def _parse_journal_json(line: str, fallback_unit: str) -> Optional[LogEntry]:
        line = line.strip()
        if not line:
            return None
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return LogEntry(
                timestamp=dt.datetime.now(dt.timezone.utc).isoformat(),
                level="INFO",
                unit=fallback_unit,
                message=line,
            )
        msg = obj.get("MESSAGE", "")
        if isinstance(msg, list):
            try:
                msg = bytes(msg).decode("utf-8", errors="replace")
            except Exception:
                msg = str(msg)
        ts_us = obj.get("__REALTIME_TIMESTAMP")
        if ts_us and str(ts_us).isdigit():
            ts = dt.datetime.fromtimestamp(int(ts_us) / 1_000_000, tz=dt.timezone.utc).isoformat()
        else:
            ts = dt.datetime.now(dt.timezone.utc).isoformat()
        prio = str(obj.get("PRIORITY", "6"))
        level = PRIORITY_TO_LEVEL.get(prio, "INFO")
        pid_raw = obj.get("_PID")
        pid = int(pid_raw) if pid_raw and str(pid_raw).isdigit() else None
        return LogEntry(
            timestamp=ts,
            level=level,
            unit=str(obj.get("_SYSTEMD_USER_UNIT") or fallback_unit),
            message=str(msg),
            pid=pid,
        )

    async def check_journalctl(self, unit: str) -> Tuple[bool, Optional[str]]:
        if not shutil.which("journalctl"):
            return False, "journalctl binary not found"
        rc, out = await self._run(
            ["journalctl", "--user", "-u", unit, "-n", "1", "--no-pager"],
            timeout=5,
        )
        lower = out.lower()
        if rc != 0:
            return False, out or f"journalctl exited with code {rc}"
        if "no journal files were found" in lower or "permission denied" in lower or "not seeing messages" in lower:
            return False, out
        return True, None

    async def get_logs(
        self,
        unit: str,
        lines: int = 150,
        level: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[LogEntry]:
        if not shutil.which("journalctl"):
            return []
        rc, out = await self._run(
            ["journalctl", "--user", "-u", unit, "-n", str(max(1, min(lines, 2000))), "--output=json", "--no-pager"],
            timeout=15,
        )
        if rc != 0:
            return []
        entries: List[LogEntry] = []
        level_upper = level.upper() if level and level.upper() != "ALL" else None
        needle = search.lower().strip() if search else None
        for raw in out.splitlines():
            entry = self._parse_journal_json(raw, unit)
            if not entry:
                continue
            if level_upper:
                if level_upper == "ERROR":
                    if entry.level not in ("ERROR", "CRITICAL"):
                        continue
                elif entry.level != level_upper:
                    continue
            if needle and needle not in entry.message.lower():
                continue
            entries.append(entry)
        return entries

    async def stream_logs(self, unit: str, lines: int = 80) -> AsyncIterator[LogEntry]:
        if not shutil.which("journalctl"):
            return
        proc = await asyncio.create_subprocess_exec(
            "journalctl",
            "--user",
            "-u",
            unit,
            "-f",
            "-n",
            str(max(1, min(lines, 500))),
            "--output=json",
            "--no-pager",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=self._env,
        )
        try:
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                entry = self._parse_journal_json(raw.decode("utf-8", errors="replace"), unit)
                if entry:
                    yield entry
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()
