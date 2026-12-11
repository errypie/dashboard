from __future__ import annotations

import asyncio
import datetime as dt
import random
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Deque, Dict, List, Literal, Optional, Tuple

from .config_manager import parse_unit_file, validate_unit_name
from .models import (
    ActionResult,
    DiscoveredUnit,
    GitStatus,
    GitUpdateResult,
    HealthStatus,
    LogEntry,
    ServiceAction,
    ServiceRecord,
)
from .systemd_adapter import ServiceBackend, UnitRuntime


@dataclass
class _MockUnitState:
    unit: str
    description: str
    active_state: str
    sub_state: str
    enabled: bool
    pid: Optional[int]
    started_at: Optional[float]
    base_cpu: float
    base_mem_mb: float
    port: Optional[int]
    working_dir: Path
    unit_path: Path
    restart_count: int = 0
    last_error: Optional[str] = None
    logs: Deque[LogEntry] = field(default_factory=lambda: deque(maxlen=500))
    git_branch: str = "main"
    git_commit: str = "a1b2c3d"
    git_message: str = "feat: initial service setup"
    git_dirty: bool = False
    git_behind: int = 0
    remote_url: str = ""
    log_templates: List[Tuple[Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], str]] = field(
        default_factory=list
    )


class MockSystemdBackend(ServiceBackend):
    """Realistic local mock systemd --user backend for macOS dev and UI preview."""

    mode: Literal["systemd", "mock"] = "mock"

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        self._unit_dir = root_dir / "systemd-user"
        self._unit_dir.mkdir(parents=True, exist_ok=True)
        self._units: Dict[str, _MockUnitState] = {}
        self._subscribers: Dict[str, List[asyncio.Queue[LogEntry]]] = {}
        self._next_pid = 41200
        self._seed_workspace()

    def unit_dir(self) -> Path:
        return self._unit_dir

    def write_unit_file(self, unit: str, content: str, overwrite: bool = False) -> Path:
        norm = validate_unit_name(unit)
        target = super().write_unit_file(norm, content, overwrite=overwrite)
        parsed = parse_unit_file(str(target))
        wd = Path(str(parsed.get("working_dir") or (self.root_dir / "apps" / norm.removesuffix(".service"))))
        if norm in self._units:
            st = self._units[norm]
            st.description = str(parsed.get("description") or st.description)
            st.working_dir = wd
            st.port = parsed.get("port") or st.port  # type: ignore[assignment]
            st.unit_path = target
            self._emit_log(st, "INFO", f"[systemd] Updated unit file {target}")
        else:
            st = _MockUnitState(
                unit=norm,
                description=str(parsed.get("description") or f"{norm} user service"),
                active_state="inactive",
                sub_state="dead",
                enabled=False,
                pid=None,
                started_at=None,
                base_cpu=1.4,
                base_mem_mb=72.0,
                port=parsed.get("port"),  # type: ignore[arg-type]
                working_dir=wd,
                unit_path=target,
                log_templates=[
                    ("INFO", f"{norm} service heartbeat OK"),
                    ("DEBUG", f"{norm} worker loop idle"),
                ],
            )
            self._emit_log(st, "INFO", f"[systemd] Generated unit file {target}")
            self._units[norm] = st
        return target

    def default_registry_records(self) -> List[ServiceRecord]:
        return [
            ServiceRecord(
                id="meetbot",
                name="MEETBOT",
                unit="meetbot.service",
                description="Ассистент встреч Exchange + GigaCode (systemd --user)",
                category="assistant",
                port=8780,
                web_url="http://127.0.0.1:8780",
                health_url="http://127.0.0.1:8780/health",
                working_dir=str(self.root_dir / "apps" / "meetbot"),
                tags=["systemd", "python", "exchange", "gigacode"],
                pinned=True,
            ),
            ServiceRecord(
                id="gigaserve",
                name="GIGASERVE",
                unit="gigaserve.service",
                description="Локальный LLM-шлюз и OpenAI-совместимый прокси (systemd --user)",
                category="ai-gateway",
                port=8090,
                web_url="http://127.0.0.1:8090",
                health_url="http://127.0.0.1:8090/v1/models",
                working_dir=str(self.root_dir / "apps" / "gigaserve"),
                tags=["systemd", "llm", "proxy"],
                pinned=True,
            ),
            ServiceRecord(
                id="mail-tools",
                name="MAIL-TOOLS",
                unit="mail-tools.service",
                description="Автоматизация почты, фильтры и дайджесты (systemd --user)",
                category="automation",
                port=8785,
                web_url="http://127.0.0.1:8785",
                health_url="http://127.0.0.1:8785/health",
                working_dir=str(self.root_dir / "apps" / "mail-tools"),
                tags=["systemd", "mail", "imap"],
                pinned=True,
            ),
            ServiceRecord(
                id="truetrack",
                name="TRUETRACK",
                unit="truetrack.service",
                description="Аналитика релизов СберТрека и Jira (systemd --user)",
                category="analytics",
                port=5050,
                web_url="http://127.0.0.1:5050",
                health_url="http://127.0.0.1:5050/api/status",
                working_dir=str(self.root_dir / "apps" / "truetrack"),
                tags=["systemd", "sbertrack", "jira", "react"],
                pinned=True,
            ),
            ServiceRecord(
                id="report-writer",
                name="REPORT-WRITER",
                unit="report-writer.service",
                description="Редактор отчётов о тестировании на проникновение (systemd --user)",
                category="reporting",
                port=8786,
                web_url="http://127.0.0.1:8786",
                working_dir=str(self.root_dir / "apps" / "report-writer"),
                tags=["systemd", "pentest", "flask"],
                pinned=True,
            ),
        ]

    def _seed_workspace(self) -> None:
        now = time.time()
        apps_root = self.root_dir / "apps"
        cfg_root = self.root_dir / "configs"
        apps_root.mkdir(parents=True, exist_ok=True)
        cfg_root.mkdir(parents=True, exist_ok=True)

        specs = [
            {
                "id": "meetbot",
                "unit": "meetbot.service",
                "desc": "meetbot — ассистент встреч",
                "active": "active",
                "sub": "running",
                "enabled": True,
                "pid": 41208,
                "uptime": 52410,
                "cpu": 3.8,
                "mem": 148.4,
                "port": 8780,
                "env_dir": cfg_root / "meetbot-config",
                "local_env": (
                    "# Свои переменные окружения для meetbot: ИМЯ=\"значение\"\n"
                    "MEETBOT_SYNC_INTERVAL=\"60\"\n"
                    "MEETBOT_WORK_START=\"09:30\"\n"
                    "MEETBOT_WORK_END=\"18:30\"\n"
                    "MEETBOT_LOG_LEVEL=\"INFO\"\n"
                ),
                "extra_file": (
                    "config.yaml",
                    "calendar:\n  provider: exchange\n  poll_seconds: 60\n  auto_decline_conflicts: false\n"
                    "llm:\n  provider: gigacode\n  model: GigaChat-Max\n  temperature: 0.2\n",
                ),
                "git": ("main", "7fb01ee", "feat(worker): retry Kerberos ticket refresh on 401", False, 1),
                "remote": "https://github.com/errypie/meetbot.git",
                "logs": [
                    ("INFO", "meetbot HTTP server listening on http://127.0.0.1:8780"),
                    ("INFO", "Kerberos KCM ticket valid (remaining 06h 42m)"),
                    ("INFO", "Exchange calendar delta sync completed: 14 events, 2 new invites"),
                    ("DEBUG", "GigaCode assistant prompt cache hit (tokens=1420)"),
                    ("INFO", "Worker heartbeat OK — queue depth 0"),
                    ("WARNING", "Slow EWS response detected (1180ms), keeping persistent session"),
                ],
            },
            {
                "id": "gigaserve",
                "unit": "gigaserve.service",
                "desc": "gigaserve — локальный LLM proxy & router",
                "active": "active",
                "sub": "running",
                "enabled": True,
                "pid": 41315,
                "uptime": 134900,
                "cpu": 11.4,
                "mem": 312.6,
                "port": 8090,
                "env_dir": cfg_root / "gigaserve-config",
                "local_env": (
                    "# Конфигурация gigaserve\n"
                    "GIGASERVE_HOST=\"127.0.0.1\"\n"
                    "GIGASERVE_PORT=\"8090\"\n"
                    "GIGASERVE_MAX_CONCURRENCY=\"8\"\n"
                    "GIGASERVE_TIMEOUT_SEC=\"90\"\n"
                ),
                "extra_file": (
                    "config.json",
                    '{\n  "default_model": "GigaChat-2-Max",\n  "streaming": true,\n  "rate_limit_rpm": 120,\n  "retry_attempts": 3\n}\n',
                ),
                "git": ("main", "c94e21a", "perf: pool upstream TLS keep-alive connections", False, 0),
                "remote": "https://github.com/errypie/gigaserve.git",
                "logs": [
                    ("INFO", "Uvicorn running on http://127.0.0.1:8090 (Press CTRL+C to quit)"),
                    ("INFO", "POST /v1/chat/completions model=GigaChat-2-Max 200 OK (642ms)"),
                    ("INFO", "Upstream token refreshed automatically (TTL=1800s)"),
                    ("DEBUG", "Connection pool active=2 idle=6"),
                    ("INFO", "POST /v1/chat/completions stream=true tokens=482 (1.3s)"),
                ],
            },
            {
                "id": "mail-tools",
                "unit": "mail-tools.service",
                "desc": "mail-tools — почтовый воркер и дайджесты",
                "active": "active",
                "sub": "running",
                "enabled": True,
                "pid": 41492,
                "uptime": 19820,
                "cpu": 1.6,
                "mem": 94.2,
                "port": 8785,
                "env_dir": cfg_root / "config",
                "local_env": (
                    "# Конфигурация mail-tools ($ROOT/config/local.env)\n"
                    "MAIL_POLL_SECONDS=\"120\"\n"
                    "MAIL_DIGEST_HOUR=\"09:00\"\n"
                    "MAIL_ARCHIVE_DAYS=\"30\"\n"
                ),
                "extra_file": (
                    "config.yaml",
                    "mailboxes:\n  - name: INBOX\n    rules_enabled: true\n  - name: Alerts\n    digest: hourly\n"
                    "notifications:\n  desktop: false\n  summary_limit: 25\n",
                ),
                "git": ("main", "51d8ab0", "fix(parser): handle multipart/related inline CID images", True, 2),
                "remote": "https://github.com/errypie/mail-tools.git",
                "logs": [
                    ("INFO", "mail-tools scheduler initialized (poll=120s)"),
                    ("INFO", "Fetched 7 unread messages from INBOX, applied 3 triage rules"),
                    ("WARNING", "Message #8492 missing Date header — falling back to Received timestamp"),
                    ("INFO", "Digest cache written to data/digest_today.json"),
                ],
            },
            {
                "id": "truetrack",
                "unit": "truetrack.service",
                "desc": "truetrack — аналитика Jira / SberTrack",
                "active": "inactive",
                "sub": "dead",
                "enabled": False,
                "pid": None,
                "uptime": None,
                "cpu": 0.0,
                "mem": 0.0,
                "port": 5050,
                "env_dir": cfg_root / "truetrack-config",
                "local_env": (
                    "# Окружение truetrack\n"
                    "TRUETRACK_HOME=\"~/.truetrack\"\n"
                ),
                "extra_file": (
                    "settings.json",
                    '{\n  "jira_base_url": "https://jira.internal.local",\n  "sync_window_days": 14,\n  "auto_compare": true\n}\n',
                ),
                "git": ("main", "7af251a", "feat(release): add release readiness breakdown screen", False, 0),
                "remote": "https://github.com/errypie/truetrack.git",
                "logs": [
                    ("INFO", "truetrack service stopped cleanly (SIGTERM)"),
                ],
            },
            {
                "id": "report-writer",
                "unit": "report-writer.service",
                "desc": "report-writer — генератор отчётов",
                "active": "failed",
                "sub": "failed",
                "enabled": True,
                "pid": None,
                "uptime": None,
                "cpu": 0.0,
                "mem": 0.0,
                "port": 8786,
                "env_dir": cfg_root / "report-writer-config",
                "local_env": (
                    "# Конфигурация report-writer\n"
                    "REPORTS_DEBUG=\"0\"\n"
                ),
                "extra_file": (
                    "config.toml",
                    '[report]\nformat = "docx"\ninclude_charts = true\n\n[llm]\nmodel = "GigaChat-2-Max"\ntimeout_sec = 60\n',
                ),
                "git": ("main", "3e904cc", "chore: bump template engine to v2.1", False, 1),
                "remote": "https://github.com/errypie/report-writer.git",
                "logs": [
                    ("INFO", "Starting report-writer v0.4.2 on port 8795"),
                    ("WARNING", "Template directory ./templates/weekly missing custom logo.png"),
                    ("ERROR", "ConnectionRefusedError: unable to reach upstream storage socket"),
                    ("CRITICAL", "Main process exited, code=exited, status=1/FAILURE"),
                ],
            },
        ]

        extra_unit_path = self._unit_dir / "giga-proxy.service"
        if not extra_unit_path.exists():
            extra_app = apps_root / "giga-proxy"
            extra_app.mkdir(parents=True, exist_ok=True)
            extra_env = cfg_root / "giga-proxy-config"
            extra_env.mkdir(parents=True, exist_ok=True)
            (extra_env / "local.env").write_text('PROXY_PORT="8099"\nLOG_LEVEL="INFO"\n', encoding="utf-8")
            extra_unit_path.write_text(
                f"[Unit]\nDescription=giga-proxy — легковесный HTTP/HTTPS прокси\n\n"
                f"[Service]\nWorkingDirectory={extra_app}\n"
                f"EnvironmentFile=-{extra_env}/local.env\n"
                f'ExecStart="{extra_app}/.venv/bin/python" -m giga_proxy --port 8099\n'
                f"Restart=on-failure\n\n[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )

        for spec in specs:
            app_dir = apps_root / spec["id"]
            app_dir.mkdir(parents=True, exist_ok=True)
            env_dir: Path = spec["env_dir"]
            env_dir.mkdir(parents=True, exist_ok=True)

            install_env = env_dir / "install.env"
            if not install_env.exists():
                install_env.write_text(
                    "# Создаётся install.sh и перезаписывается при каждом запуске. Свои значения пишите в local.env.\n"
                    'NO_PROXY="127.0.0.1,localhost"\n'
                    'no_proxy="127.0.0.1,localhost"\n',
                    encoding="utf-8",
                )

            local_env = env_dir / "local.env"
            if not local_env.exists():
                local_env.write_text(spec["local_env"], encoding="utf-8")

            extra_name, extra_body = spec["extra_file"]
            extra_path = app_dir / extra_name
            if not extra_path.exists():
                extra_path.write_text(extra_body, encoding="utf-8")

            unit_path = self._unit_dir / spec["unit"]
            if not unit_path.exists():
                unit_path.write_text(
                    f"[Unit]\n"
                    f"Description={spec['desc']}\n\n"
                    f"[Service]\n"
                    f"WorkingDirectory={app_dir}\n"
                    f"EnvironmentFile={install_env}\n"
                    f"EnvironmentFile=-{local_env}\n"
                    f"Environment=PYTHONUNBUFFERED=1\n"
                    f'ExecStart="{app_dir}/.venv/bin/python" -m {spec["id"].replace("-", "_")} --port {spec["port"]}\n'
                    f"Restart=on-failure\n"
                    f"RestartSec=5\n"
                    f"NoNewPrivileges=true\n"
                    f"UMask=0077\n\n"
                    f"[Install]\n"
                    f"WantedBy=default.target\n",
                    encoding="utf-8",
                )

            state = _MockUnitState(
                unit=spec["unit"],
                description=spec["desc"],
                active_state=spec["active"],
                sub_state=spec["sub"],
                enabled=spec["enabled"],
                pid=spec["pid"],
                started_at=(now - spec["uptime"]) if spec["uptime"] else None,
                base_cpu=spec["cpu"],
                base_mem_mb=spec["mem"],
                port=spec["port"],
                working_dir=app_dir,
                unit_path=unit_path,
                restart_count=2 if spec["active"] == "failed" else 0,
                last_error="Main process exited, status=1/FAILURE" if spec["active"] == "failed" else None,
                git_branch=spec["git"][0],
                git_commit=spec["git"][1],
                git_message=spec["git"][2],
                git_dirty=spec["git"][3],
                git_behind=spec["git"][4],
                remote_url=spec["remote"],
                log_templates=spec["logs"],
            )
            base_ts = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=12)
            for idx, (lvl, msg) in enumerate(spec["logs"]):
                ts = (base_ts + dt.timedelta(seconds=idx * 45)).isoformat()
                state.logs.append(
                    LogEntry(timestamp=ts, level=lvl, unit=spec["unit"], message=msg, pid=spec["pid"])
                )
            self._units[spec["unit"]] = state

    def _ensure_unit(self, unit: str) -> _MockUnitState:
        if unit in self._units:
            return self._units[unit]
        unit_path = self._unit_dir / unit
        parsed = parse_unit_file(str(unit_path)) if unit_path.is_file() else {}
        wd = Path(str(parsed.get("working_dir") or (self.root_dir / "apps" / unit.removesuffix(".service"))))
        wd.mkdir(parents=True, exist_ok=True)
        if not unit_path.exists():
            unit_path.write_text(
                f"[Unit]\nDescription={unit} custom user unit\n\n"
                f"[Service]\nWorkingDirectory={wd}\nExecStart=/usr/bin/python3 -m http.server\nRestart=on-failure\n\n"
                f"[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
        state = _MockUnitState(
            unit=unit,
            description=str(parsed.get("description") or f"{unit} user service"),
            active_state="inactive",
            sub_state="dead",
            enabled=False,
            pid=None,
            started_at=None,
            base_cpu=1.2,
            base_mem_mb=64.0,
            port=parsed.get("port"),  # type: ignore[arg-type]
            working_dir=wd,
            unit_path=unit_path,
            log_templates=[("INFO", f"{unit} worker heartbeat OK")],
        )
        self._units[unit] = state
        return state

    def _emit_log(
        self,
        state: _MockUnitState,
        level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        message: str,
    ) -> None:
        entry = LogEntry(
            timestamp=dt.datetime.now(dt.timezone.utc).isoformat(),
            level=level,
            unit=state.unit,
            message=message,
            pid=state.pid,
        )
        state.logs.append(entry)
        # If this unit has StandardOutput=append:/... or file:/... configured, also write to that log file!
        parsed = parse_unit_file(str(state.unit_path))
        log_file = parsed.get("log_file")
        if log_file:
            try:
                lp = Path(str(log_file))
                lp.parent.mkdir(parents=True, exist_ok=True)
                with lp.open("a", encoding="utf-8") as f:
                    f.write(f"{entry.timestamp} [{entry.level}] {entry.message}\n")
            except OSError:
                pass
        for q in list(self._subscribers.get(state.unit, [])):
            try:
                q.put_nowait(entry)
            except asyncio.QueueFull:
                pass

    async def discover_units(self, registered_units: set[str]) -> List[DiscoveredUnit]:
        result: List[DiscoveredUnit] = []
        for path in sorted(self._unit_dir.glob("*.service")):
            unit_name = path.name
            parsed = parse_unit_file(str(path))
            st = self._units.get(unit_name)
            result.append(
                DiscoveredUnit(
                    unit=unit_name,
                    suggested_id=unit_name.removesuffix(".service"),
                    description=str(parsed.get("description") or ""),
                    unit_path=str(path),
                    working_dir=parsed.get("working_dir"),  # type: ignore[arg-type]
                    port=parsed.get("port"),  # type: ignore[arg-type]
                    env_files=[str(x) for x in parsed.get("env_files", [])],  # type: ignore[union-attr]
                    active_state=st.active_state if st else "inactive",
                    already_registered=unit_name in registered_units,
                )
            )
        return result

    async def get_runtime(self, unit: str) -> UnitRuntime:
        st = self._ensure_unit(unit)
        parsed = parse_unit_file(str(st.unit_path))
        if st.active_state == "active":
            cpu = round(max(0.1, st.base_cpu + random.uniform(-0.8, 1.4)), 1)
            mem = round(max(12.0, st.base_mem_mb + random.uniform(-3.0, 4.5)), 1)
            uptime = max(1, int(time.time() - st.started_at)) if st.started_at else 1
        else:
            cpu = 0.0
            mem = 0.0
            uptime = None

        return UnitRuntime(
            unit=st.unit,
            active_state=st.active_state,
            sub_state=st.sub_state,
            enabled=st.enabled,
            pid=st.pid,
            uptime_seconds=uptime,
            cpu_percent=cpu,
            memory_mb=mem,
            restart_count=st.restart_count,
            last_error=st.last_error,
            description=str(parsed.get("description") or st.description),
            working_dir=str(parsed.get("working_dir") or st.working_dir),
            unit_path=str(st.unit_path),
            exec_start=parsed.get("exec_start"),  # type: ignore[arg-type]
            port=parsed.get("port") or st.port,  # type: ignore[arg-type]
            log_file=parsed.get("log_file"),  # type: ignore[arg-type]
            env_files=[str(x) for x in parsed.get("env_files", [])],  # type: ignore[union-attr]
        )

    async def check_health(
        self,
        unit: str,
        active_state: str,
        port: Optional[int],
        health_url: Optional[str],
    ) -> Tuple[HealthStatus, Optional[float]]:
        _ = (unit, port, health_url)
        if active_state == "active":
            return "healthy", round(random.uniform(2.4, 18.5), 1)
        if active_state == "failed":
            return "down", None
        return "down", None

    async def control_unit(self, unit: str, action: ServiceAction) -> ActionResult:
        st = self._ensure_unit(unit)
        await asyncio.sleep(0.12)
        if action == "start":
            self._next_pid += 1
            st.active_state = "active"
            st.sub_state = "running"
            st.pid = self._next_pid
            st.started_at = time.time()
            st.last_error = None
            self._emit_log(st, "INFO", f"[systemd] Started {st.unit} (PID {st.pid})")
        elif action == "stop":
            old_pid = st.pid
            st.active_state = "inactive"
            st.sub_state = "dead"
            st.pid = None
            st.started_at = None
            self._emit_log(st, "WARNING", f"[systemd] Stopping {st.unit} (PID {old_pid}) — Stopped cleanly")
        elif action == "restart":
            self._next_pid += 1
            st.active_state = "active"
            st.sub_state = "running"
            st.pid = self._next_pid
            st.started_at = time.time()
            st.restart_count += 1
            st.last_error = None
            self._emit_log(st, "INFO", f"[systemd] Restarted {st.unit} (new PID {st.pid})")
        elif action == "enable":
            st.enabled = True
            self._emit_log(st, "INFO", f"[systemd] Created symlink default.target.wants/{st.unit}")
        elif action == "disable":
            st.enabled = False
            self._emit_log(st, "INFO", f"[systemd] Removed symlink default.target.wants/{st.unit}")

        return ActionResult(
            ok=True,
            action=action,
            unit=st.unit,
            message=f"[MOCK] {action} applied to {st.unit}",
            output=f"systemctl --user {action} {st.unit} -> OK",
        )

    async def daemon_reload(self) -> ActionResult:
        await asyncio.sleep(0.08)
        return ActionResult(
            ok=True,
            action="daemon-reload",
            unit="systemd-user",
            message="[MOCK] systemd --user daemon reloaded",
            output="systemctl --user daemon-reload -> OK",
        )

    async def get_logs(
        self,
        unit: str,
        lines: int = 150,
        level: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[LogEntry]:
        st = self._ensure_unit(unit)
        entries = list(st.logs)[-lines:]
        lvl = level.upper() if level and level.upper() != "ALL" else None
        needle = search.lower().strip() if search else None
        out: List[LogEntry] = []
        for e in entries:
            if lvl:
                if lvl == "ERROR":
                    if e.level not in ("ERROR", "CRITICAL"):
                        continue
                elif e.level != lvl:
                    continue
            if needle and needle not in e.message.lower():
                continue
            out.append(e)
        return out

    async def stream_logs(self, unit: str, lines: int = 80) -> AsyncIterator[LogEntry]:
        st = self._ensure_unit(unit)
        for entry in list(st.logs)[-lines:]:
            yield entry

        q: asyncio.Queue[LogEntry] = asyncio.Queue(maxsize=200)
        self._subscribers.setdefault(unit, []).append(q)
        try:
            while True:
                try:
                    entry = await asyncio.wait_for(q.get(), timeout=2.6)
                    yield entry
                except asyncio.TimeoutError:
                    if st.active_state == "active" and st.log_templates:
                        lvl, msg = random.choice(st.log_templates)
                        self._emit_log(st, lvl, msg)
                        try:
                            yield q.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
        finally:
            subs = self._subscribers.get(unit, [])
            if q in subs:
                subs.remove(q)

    def get_mock_git(self, unit: str) -> GitStatus:
        st = self._ensure_unit(unit)
        return GitStatus(
            available=True,
            repo_path=str(st.working_dir),
            branch=st.git_branch,
            commit=st.git_commit,
            commit_message=st.git_message,
            commit_date=dt.datetime.now(dt.timezone.utc).isoformat(),
            dirty=st.git_dirty,
            changed_files=2 if st.git_dirty else 0,
            ahead=0,
            behind=st.git_behind,
            remote_url=st.remote_url or f"https://github.com/errypie/{unit.removesuffix('.service')}.git",
        )

    async def mock_git_update(self, unit: str, install_deps: bool, restart_after: bool) -> GitUpdateResult:
        st = self._ensure_unit(unit)
        await asyncio.sleep(0.25)
        steps = ["git pull --ff-only"]
        chunks = [f"$ git pull --ff-only\nFrom {st.remote_url or 'origin'}\n * branch {st.git_branch} -> FETCH_HEAD"]
        if st.git_behind > 0:
            new_sha = f"{random.randint(0x1000000, 0xFFFFFFF):07x}"
            st.git_commit = new_sha
            st.git_behind = 0
            st.git_message = "chore: synced latest upstream changes"
            chunks.append(f"Fast-forward to {new_sha}")
        else:
            chunks.append("Already up to date.")

        if install_deps:
            steps.append("pip install -r requirements.txt")
            chunks.append("$ .venv/bin/python -m pip install -r requirements.txt\nAll requirements satisfied.")

        if restart_after:
            steps.append(f"systemctl --user restart {st.unit}")
            await self.control_unit(st.unit, "restart")
            chunks.append(f"$ systemctl --user restart {st.unit}\nRestarted (PID {st.pid})")

        return GitUpdateResult(
            ok=True,
            steps=steps,
            output="\n\n".join(chunks),
            git=self.get_mock_git(st.unit),
        )
