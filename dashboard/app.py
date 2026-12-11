from __future__ import annotations

import asyncio
import json
import os
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Deque, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config_manager import (
    ConfigManager,
    expand_systemd_path,
    render_systemd_unit,
    validate_config_syntax,
    validate_unit_name,
)
from .git_manager import get_git_status, run_git_update
from .log_file import (
    detect_systemd_log_directive,
    get_default_log_dir,
    patch_unit_for_file_logging,
    read_log_file_tail,
    stream_log_file,
)
from .mock_adapter import MockSystemdBackend
from .models import (
    ActionRequest,
    ActionResult,
    ConfigFileContent,
    ConfigFileRef,
    ConfigRestoreRequest,
    ConfigSaveRequest,
    ConfigSaveResult,
    DiscoveredUnit,
    DiscoverSyncResult,
    EnableFileLoggingRequest,
    EnableFileLoggingResponse,
    GitStatus,
    GitUpdateRequest,
    GitUpdateResult,
    HostTelemetry,
    LogEntry,
    LogSourceInfo,
    ServiceCreateRequest,
    ServiceRecord,
    ServiceUpdateRequest,
    ServiceView,
    UnitCreateRequest,
    UnitCreateResponse,
    UnitPreviewResponse,
)
from .registry import ServiceRegistry, normalize_unit
from .systemd_adapter import RealSystemdBackend, ServiceBackend, is_systemd_user_available

HISTORY_LEN = 24
SELF_UNITS = {"eva-dashboard.service", "dashboard.service"}

# Smart metadata defaults applied during automatic Linux systemd --user discovery
KNOWN_UNIT_PRESETS: Dict[str, Dict[str, object]] = {
    "meetbot.service": {
        "name": "MEETBOT",
        "category": "assistant",
        "tags": ["systemd", "python", "exchange", "gigacode"],
        "pinned": True,
    },
    "gigaserve.service": {
        "name": "GIGASERVE",
        "category": "ai-gateway",
        "tags": ["systemd", "llm", "proxy"],
        "pinned": True,
    },
    "gigacode-serve.service": {
        "name": "GIGACODE-SERVE",
        "category": "ai-gateway",
        "tags": ["systemd", "llm", "gigacode"],
        "pinned": True,
    },
    "mail-tools.service": {
        "name": "MAIL-TOOLS",
        "category": "automation",
        "tags": ["systemd", "mail"],
        "pinned": True,
    },
    "mailbot.service": {
        "name": "MAILBOT",
        "category": "automation",
        "tags": ["systemd", "mail"],
        "pinned": True,
    },
    "truetrack.service": {
        "name": "TRUETRACK",
        "category": "analytics",
        "tags": ["systemd", "sbertrack", "jira", "react"],
        "pinned": True,
    },
    "report-writer.service": {
        "name": "REPORT-WRITER",
        "category": "reporting",
        "tags": ["systemd", "pentest", "flask"],
        "pinned": True,
    },
    "eva-dashboard.service": {
        "name": "EVA-DASHBOARD",
        "category": "command",
        "tags": ["systemd", "self"],
        "pinned": False,
    },
}


class DashboardState:
    def __init__(
        self,
        mode: Literal["auto", "systemd", "mock"] = "auto",
        data_dir: Optional[Path] = None,
    ) -> None:
        resolved_mode: Literal["systemd", "mock"]
        if mode == "auto":
            resolved_mode = "systemd" if is_systemd_user_available() else "mock"
        else:
            resolved_mode = mode

        if data_dir is None:
            env_dir = os.environ.get("DASHBOARD_DATA_DIR")
            if env_dir:
                data_dir = Path(env_dir).expanduser().resolve()
            elif resolved_mode == "mock":
                data_dir = Path(__file__).resolve().parent.parent / "data" / "mock_state"
            else:
                xdg = os.environ.get("XDG_CONFIG_HOME")
                base = Path(xdg) if xdg else Path.home() / ".config"
                data_dir = base / "eva-dashboard"

        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self._is_first_boot = not (self.data_dir / "services.json").is_file()
        self.registry = ServiceRegistry(self.data_dir / "services.json")
        self.config_manager = ConfigManager(self.data_dir / "backups")

        if resolved_mode == "systemd":
            self.backend: ServiceBackend = RealSystemdBackend()
        else:
            mock = MockSystemdBackend(self.data_dir / "mock_fs")
            self.registry.seed_if_empty(mock.default_registry_records())
            self.backend = mock

        self.host_cpu_hist: Deque[float] = deque(maxlen=HISTORY_LEN)
        self.host_mem_hist: Deque[float] = deque(maxlen=HISTORY_LEN)
        self.service_cpu_hist: Dict[str, Deque[float]] = {}
        self.service_mem_hist: Dict[str, Deque[float]] = {}
        self._sampler_task: Optional[asyncio.Task[None]] = None

    async def auto_import_discovered_units(self) -> DiscoverSyncResult:
        """Import all unregistered *.service units found in systemd --user dir."""
        registered = {normalize_unit(r.unit) for r in self.registry.list_all()}
        discovered = await self.backend.discover_units(registered)
        imported_units: List[str] = []

        for item in discovered:
            if item.already_registered:
                continue
            preset = KNOWN_UNIT_PRESETS.get(item.unit, {})
            display_name = str(preset.get("name") or item.suggested_id.upper())
            category = str(preset.get("category") or "service")
            tags = list(preset.get("tags") or ["systemd", "auto-discovered"])  # type: ignore[arg-type]
            pinned = bool(preset.get("pinned", False))
            self.registry.create(
                ServiceCreateRequest(
                    id=item.suggested_id,
                    name=display_name,
                    unit=item.unit,
                    description=item.description,
                    category=category,
                    port=item.port,
                    web_url=f"http://127.0.0.1:{item.port}" if item.port else None,
                    working_dir=item.working_dir,
                    tags=tags,
                    pinned=pinned,
                )
            )
            imported_units.append(item.unit)

        if not self.registry.file_path.is_file():
            self.registry.save()

        return DiscoverSyncResult(
            imported_count=len(imported_units),
            imported_units=imported_units,
            total_discovered=len(discovered),
        )

    async def start_sampler(self) -> None:
        # On first Linux startup with an empty services.json, auto-import all ~/.config/systemd/user/*.service units!
        if self.backend.mode == "systemd" and self._is_first_boot and not self.registry.list_all():
            try:
                await self.auto_import_discovered_units()
            except Exception:
                pass
        if self._sampler_task is None or self._sampler_task.done():
            await self.sample_once()
            self._sampler_task = asyncio.create_task(self._sampler_loop())

    async def stop_sampler(self) -> None:
        if self._sampler_task and not self._sampler_task.done():
            self._sampler_task.cancel()
            try:
                await self._sampler_task
            except asyncio.CancelledError:
                pass

    async def _sampler_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(3.0)
                await self.sample_once()
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    async def sample_once(self) -> None:
        telemetry = self.backend.collect_host_telemetry([], [], (0, 0, 0, 0))
        self.host_cpu_hist.append(telemetry.cpu_percent)
        self.host_mem_hist.append(telemetry.memory_percent)

        for rec in self.registry.list_all():
            rt = await self.backend.get_runtime(rec.unit)
            self.service_cpu_hist.setdefault(rec.id, deque(maxlen=HISTORY_LEN)).append(rt.cpu_percent)
            self.service_mem_hist.setdefault(rec.id, deque(maxlen=HISTORY_LEN)).append(rt.memory_mb)

    def default_log_file_for(self, unit: str) -> str:
        stem = normalize_unit(unit).removesuffix(".service")
        base_dir = (
            self.data_dir / "mock_fs" / "logs"
            if isinstance(self.backend, MockSystemdBackend)
            else get_default_log_dir()
        )
        return str((base_dir / f"{stem}.log").resolve())

    def resolve_log_file(self, rec: ServiceRecord, unit_log_file: Optional[str]) -> Optional[str]:
        if rec.log_file and rec.log_file.strip():
            return os.path.abspath(expand_systemd_path(rec.log_file.strip()))
        if unit_log_file and unit_log_file.strip():
            return os.path.abspath(expand_systemd_path(unit_log_file.strip()))
        candidate = Path(self.default_log_file_for(rec.unit))
        if candidate.is_file():
            return str(candidate)
        return None

    async def build_service_view(self, rec: ServiceRecord) -> ServiceView:
        rt = await self.backend.get_runtime(rec.unit)
        port = rec.port or rt.port
        working_dir = rec.working_dir or rt.working_dir
        web_url = rec.web_url or (f"http://127.0.0.1:{port}" if port else None)

        health_status, latency_ms = await self.backend.check_health(
            rec.unit,
            rt.active_state,
            port,
            rec.health_url,
        )

        config_files = self.config_manager.discover_configs(
            unit_path=rt.unit_path,
            working_dir=working_dir,
            extra_paths=rec.extra_config_files,
        )

        if isinstance(self.backend, MockSystemdBackend):
            git_status = self.backend.get_mock_git(rec.unit)
        else:
            git_status = await get_git_status(working_dir)

        cpu_h = list(self.service_cpu_hist.get(rec.id, [rt.cpu_percent]))
        mem_h = list(self.service_mem_hist.get(rec.id, [rt.memory_mb]))
        resolved_log_file = self.resolve_log_file(rec, rt.log_file)
        log_source_type: Literal["file", "journalctl", "mock", "none"]
        if resolved_log_file:
            log_source_type = "file"
        elif isinstance(self.backend, MockSystemdBackend):
            log_source_type = "mock"
        else:
            log_source_type = "journalctl"

        return ServiceView(
            id=rec.id,
            name=rec.name,
            unit=rec.unit,
            description=rec.description or rt.description,
            category=rec.category,
            tags=rec.tags,
            pinned=rec.pinned,
            managed=True,
            is_self=normalize_unit(rec.unit) in SELF_UNITS,
            active_state=rt.active_state,
            sub_state=rt.sub_state,
            enabled=rt.enabled,
            pid=rt.pid,
            uptime_seconds=rt.uptime_seconds,
            cpu_percent=rt.cpu_percent,
            memory_mb=rt.memory_mb,
            restart_count=rt.restart_count,
            last_error=rt.last_error,
            port=port,
            web_url=web_url,
            health_url=rec.health_url,
            health_status=health_status,
            health_latency_ms=latency_ms,
            working_dir=working_dir,
            unit_path=rt.unit_path,
            exec_start=rt.exec_start,
            log_file=resolved_log_file,
            log_source_type=log_source_type,
            config_files=config_files,
            git=git_status,
            cpu_history=cpu_h,
            mem_history=mem_h,
        )

    def require_record(self, service_id: str) -> ServiceRecord:
        rec = self.registry.get(service_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Service '{service_id}' not found")
        return rec

    def build_unit_preview(self, req: UnitCreateRequest) -> UnitPreviewResponse:
        unit_name = validate_unit_name(req.unit)
        unit_path = self.backend.unit_dir() / unit_name
        env_path: Optional[str] = None
        env_content = req.env_file_content
        if req.env_file_path and req.env_file_path.strip():
            env_path = os.path.abspath(expand_systemd_path(req.env_file_path.strip()))
        elif env_content is not None and env_content.strip():
            stem = unit_name.removesuffix(".service")
            base_parent = (
                self.data_dir / "mock_fs" / "configs"
                if isinstance(self.backend, MockSystemdBackend)
                else Path(expand_systemd_path(req.working_dir)).parent
            )
            env_path = str((base_parent / f"{stem}-config" / "local.env").resolve())

        log_path: Optional[str] = None
        if req.enable_file_logging:
            if req.log_file_path and req.log_file_path.strip():
                log_path = os.path.abspath(expand_systemd_path(req.log_file_path.strip()))
            else:
                log_path = self.default_log_file_for(unit_name)

        directive = detect_systemd_log_directive() if self.backend.mode == "systemd" else "append"
        unit_content = render_systemd_unit(
            req,
            resolved_env_file=env_path,
            resolved_log_file=log_path,
            log_directive=directive,
        )
        return UnitPreviewResponse(
            unit=unit_name,
            unit_path=str(unit_path),
            unit_content=unit_content,
            env_file_path=env_path,
            env_file_content=env_content,
            exists=unit_path.is_file(),
        )


def create_app(
    mode: Literal["auto", "systemd", "mock"] = "auto",
    data_dir: Optional[Path] = None,
    static_dir: Optional[Path] = None,
) -> FastAPI:
    state = DashboardState(mode=mode, data_dir=data_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await state.start_sampler()
        try:
            yield
        finally:
            await state.stop_sampler()

    app = FastAPI(title="MAGI Local Service Command", version="0.2.0", lifespan=lifespan)
    app.state.dashboard = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def api_health() -> dict:
        return {"status": "ok", "mode": state.backend.mode}

    @app.get("/api/system/info", response_model=HostTelemetry)
    async def system_info() -> HostTelemetry:
        records = state.registry.list_all()
        active = failed = inactive = 0
        for rec in records:
            rt = await state.backend.get_runtime(rec.unit)
            if rt.active_state == "active":
                active += 1
            elif rt.active_state == "failed":
                failed += 1
            else:
                inactive += 1
        return state.backend.collect_host_telemetry(
            cpu_history=list(state.host_cpu_hist),
            mem_history=list(state.host_mem_hist),
            services_counts=(len(records), active, failed, inactive),
        )

    @app.post("/api/system/daemon-reload", response_model=ActionResult)
    async def system_daemon_reload() -> ActionResult:
        return await state.backend.daemon_reload()

    @app.get("/api/services", response_model=List[ServiceView])
    async def list_services() -> List[ServiceView]:
        records = state.registry.list_all()
        views = await asyncio.gather(*(state.build_service_view(r) for r in records))
        views_sorted = sorted(views, key=lambda v: (not v.pinned, v.name.lower()))
        return views_sorted

    @app.get("/api/services/discover", response_model=List[DiscoveredUnit])
    async def discover_services() -> List[DiscoveredUnit]:
        registered = {normalize_unit(r.unit) for r in state.registry.list_all()}
        return await state.backend.discover_units(registered)

    @app.post("/api/services/discover/import-all", response_model=DiscoverSyncResult)
    async def import_all_discovered_services() -> DiscoverSyncResult:
        return await state.auto_import_discovered_units()

    @app.post("/api/units/preview", response_model=UnitPreviewResponse)
    async def preview_systemd_unit(req: UnitCreateRequest) -> UnitPreviewResponse:
        try:
            return state.build_unit_preview(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/units/create", response_model=UnitCreateResponse, status_code=201)
    async def create_systemd_unit(req: UnitCreateRequest) -> UnitCreateResponse:
        try:
            preview = state.build_unit_preview(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if preview.env_file_path and preview.env_file_content is not None:
            ok_env, err_env = validate_config_syntax("env", preview.env_file_content)
            if not ok_env:
                raise HTTPException(status_code=400, detail=err_env or "Invalid env file syntax")

        steps: List[str] = []

        # 1. Write optional local.env file (restricted permissions 0600)
        if preview.env_file_path:
            env_p = Path(preview.env_file_path)
            env_p.parent.mkdir(parents=True, exist_ok=True)
            if preview.env_file_content is not None or not env_p.exists():
                body = (
                    preview.env_file_content
                    if preview.env_file_content is not None
                    else f'# Переменные окружения для {preview.unit}: ИМЯ="значение"\n'
                )
                env_p.write_text(body, encoding="utf-8")
                try:
                    os.chmod(env_p, 0o600)
                except OSError:
                    pass
                steps.append(f"write {env_p}")

        # 2. Ensure log directory exists if file logging is enabled
        if req.enable_file_logging:
            log_target = (
                Path(os.path.abspath(expand_systemd_path(req.log_file_path.strip())))
                if req.log_file_path and req.log_file_path.strip()
                else Path(state.default_log_file_for(preview.unit))
            )
            log_target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(log_target.parent, 0o700)
            except OSError:
                pass

        # 3. Write .service file into ~/.config/systemd/user/
        try:
            written = state.backend.write_unit_file(preview.unit, preview.unit_content, overwrite=req.overwrite)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        steps.append(f"write {written}")

        # 3. daemon-reload (+ optional enable / start)
        reload_res = await state.backend.daemon_reload()
        steps.append(f"daemon-reload: {'OK' if reload_res.ok else 'FAIL'}")

        if req.enable_after:
            en_res = await state.backend.control_unit(preview.unit, "enable")
            steps.append(f"enable: {'OK' if en_res.ok else 'FAIL'}")

        if req.start_after:
            st_res = await state.backend.control_unit(preview.unit, "start")
            steps.append(f"start: {'OK' if st_res.ok else 'FAIL'}")

        # 4. Register (or update) in dashboard registry
        existing = state.registry.find_by_unit(preview.unit)
        web_url = req.web_url or (f"http://127.0.0.1:{req.port}" if req.port else None)
        if existing:
            rec = state.registry.update(
                existing.id,
                ServiceUpdateRequest(
                    name=req.name,
                    description=req.description,
                    category=req.category,
                    port=req.port,
                    web_url=web_url,
                    health_url=req.health_url,
                    working_dir=expand_systemd_path(req.working_dir),
                    tags=req.tags,
                    pinned=req.pinned,
                ),
            )
        else:
            rec = state.registry.create(
                ServiceCreateRequest(
                    id=preview.unit.removesuffix(".service"),
                    name=req.name,
                    unit=preview.unit,
                    description=req.description,
                    category=req.category,
                    port=req.port,
                    web_url=web_url,
                    health_url=req.health_url,
                    working_dir=expand_systemd_path(req.working_dir),
                    tags=req.tags,
                    pinned=req.pinned,
                )
            )
        view = await state.build_service_view(rec)
        return UnitCreateResponse(
            ok=True,
            unit=preview.unit,
            unit_path=str(written),
            env_file_path=preview.env_file_path,
            steps=steps,
            message=f"Создан юнит {preview.unit} и зарегистрирован в дашборде",
            service=view,
        )

    @app.post("/api/services", response_model=ServiceView, status_code=201)
    async def create_service(req: ServiceCreateRequest) -> ServiceView:
        try:
            rec = state.registry.create(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return await state.build_service_view(rec)

    @app.get("/api/services/{service_id}", response_model=ServiceView)
    async def get_service(service_id: str) -> ServiceView:
        rec = state.require_record(service_id)
        return await state.build_service_view(rec)

    @app.patch("/api/services/{service_id}", response_model=ServiceView)
    async def update_service(service_id: str, req: ServiceUpdateRequest) -> ServiceView:
        try:
            rec = state.registry.update(service_id, req)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return await state.build_service_view(rec)

    @app.delete("/api/services/{service_id}")
    async def delete_service(service_id: str) -> dict:
        if not state.registry.delete(service_id):
            raise HTTPException(status_code=404, detail=f"Service '{service_id}' not found")
        state.service_cpu_hist.pop(service_id, None)
        state.service_mem_hist.pop(service_id, None)
        return {"ok": True, "id": service_id}

    @app.post("/api/services/{service_id}/action", response_model=ActionResult)
    async def service_action(service_id: str, req: ActionRequest) -> ActionResult:
        rec = state.require_record(service_id)
        return await state.backend.control_unit(rec.unit, req.action)

    @app.get("/api/services/{service_id}/logs/source", response_model=LogSourceInfo)
    async def service_log_source(service_id: str) -> LogSourceInfo:
        rec = state.require_record(service_id)
        rt = await state.backend.get_runtime(rec.unit)
        log_file = state.resolve_log_file(rec, rt.log_file)
        suggested = state.default_log_file_for(rec.unit)
        can_enable = bool(rt.unit_path and Path(rt.unit_path).is_file() and os.access(rt.unit_path, os.W_OK))

        if log_file:
            return LogSourceInfo(
                source_type="file",
                log_file=log_file,
                file_exists=Path(log_file).is_file(),
                journalctl_available=False,
                journalctl_error=None,
                can_enable_file_logging=can_enable,
                suggested_log_file=suggested,
            )

        if isinstance(state.backend, MockSystemdBackend):
            return LogSourceInfo(
                source_type="mock",
                log_file=None,
                file_exists=False,
                journalctl_available=False,
                journalctl_error=None,
                can_enable_file_logging=can_enable,
                suggested_log_file=suggested,
            )

        j_ok, j_err = await state.backend.check_journalctl(rec.unit)
        return LogSourceInfo(
            source_type="journalctl" if j_ok else "none",
            log_file=None,
            file_exists=False,
            journalctl_available=j_ok,
            journalctl_error=j_err,
            can_enable_file_logging=can_enable,
            suggested_log_file=suggested,
        )

    @app.post("/api/services/{service_id}/logs/enable-file", response_model=EnableFileLoggingResponse)
    async def enable_service_file_logging(
        service_id: str,
        req: EnableFileLoggingRequest,
    ) -> EnableFileLoggingResponse:
        rec = state.require_record(service_id)
        rt = await state.backend.get_runtime(rec.unit)
        if not rt.unit_path or not Path(rt.unit_path).is_file():
            raise HTTPException(status_code=400, detail=f"Unit file for '{rec.unit}' not found on disk")

        log_file = (
            os.path.abspath(expand_systemd_path(req.log_file.strip()))
            if req.log_file and req.log_file.strip()
            else state.default_log_file_for(rec.unit)
        )
        lp = Path(log_file)
        lp.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(lp.parent, 0o700)
        except OSError:
            pass
        if not lp.exists():
            lp.touch()
            try:
                os.chmod(lp, 0o600)
            except OSError:
                pass

        orig_content = Path(rt.unit_path).read_text(encoding="utf-8", errors="replace")
        directive = detect_systemd_log_directive() if state.backend.mode == "systemd" else "append"
        patched_content, changed = patch_unit_for_file_logging(orig_content, log_file, directive=directive)

        steps: List[str] = []
        backup_name: Optional[str] = None
        if changed:
            allowed = await _allowed_configs(rec)
            save_res = state.config_manager.write_config(
                service_id=rec.id,
                allowed_refs=allowed,
                requested_path=rt.unit_path,
                content=patched_content,
                validate_syntax=True,
            )
            if not save_res.ok:
                raise HTTPException(status_code=400, detail=save_res.message)
            backup_name = save_res.backup_name
            steps.append(f"patched {rt.unit_path} (StandardOutput/StandardError={directive}:{log_file})")

        state.registry.update(rec.id, ServiceUpdateRequest(log_file=log_file))
        reload_res = await state.backend.daemon_reload()
        steps.append(f"daemon-reload: {'OK' if reload_res.ok else 'FAIL'}")

        if req.restart_after:
            act_res = await state.backend.control_unit(rec.unit, "restart")
            steps.append(f"restart {rec.unit}: {'OK' if act_res.ok else 'FAIL'}")

        return EnableFileLoggingResponse(
            ok=True,
            unit=rec.unit,
            log_file=log_file,
            backup_name=backup_name,
            steps=steps,
            message=f"Файловое логирование включено: {log_file}",
        )

    @app.get("/api/services/{service_id}/logs", response_model=List[LogEntry])
    async def service_logs(
        service_id: str,
        lines: int = Query(default=150, ge=1, le=2000),
        level: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
    ) -> List[LogEntry]:
        rec = state.require_record(service_id)
        rt = await state.backend.get_runtime(rec.unit)
        log_file = state.resolve_log_file(rec, rt.log_file)
        if log_file:
            return read_log_file_tail(log_file, rec.unit, lines=lines, level=level, search=search)
        return await state.backend.get_logs(rec.unit, lines=lines, level=level, search=search)

    @app.get("/api/services/{service_id}/logs/stream")
    async def stream_service_logs(
        service_id: str,
        lines: int = Query(default=80, ge=1, le=500),
    ) -> StreamingResponse:
        rec = state.require_record(service_id)
        rt = await state.backend.get_runtime(rec.unit)
        log_file = state.resolve_log_file(rec, rt.log_file)

        async def event_gen():
            yield "retry: 2000\n\n"
            source = (
                stream_log_file(log_file, rec.unit, lines=lines)
                if log_file
                else state.backend.stream_logs(rec.unit, lines=lines)
            )
            async for entry in source:
                payload = json.dumps(entry.model_dump(), ensure_ascii=False)
                yield f"data: {payload}\n\n"

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/services/{service_id}/logs/download")
    async def download_service_logs(
        service_id: str,
        lines: int = Query(default=1000, ge=1, le=5000),
    ) -> PlainTextResponse:
        rec = state.require_record(service_id)
        rt = await state.backend.get_runtime(rec.unit)
        log_file = state.resolve_log_file(rec, rt.log_file)
        entries = (
            read_log_file_tail(log_file, rec.unit, lines=lines)
            if log_file
            else await state.backend.get_logs(rec.unit, lines=lines)
        )
        text = "\n".join(f"{e.timestamp} [{e.level}] {e.unit}: {e.message}" for e in entries) + "\n"
        return PlainTextResponse(
            content=text,
            headers={"Content-Disposition": f'attachment; filename="{rec.id}.log"'},
        )

    async def _allowed_configs(rec: ServiceRecord) -> List[ConfigFileRef]:
        rt = await state.backend.get_runtime(rec.unit)
        return state.config_manager.discover_configs(
            unit_path=rt.unit_path,
            working_dir=rec.working_dir or rt.working_dir,
            extra_paths=rec.extra_config_files,
        )

    @app.get("/api/services/{service_id}/configs", response_model=List[ConfigFileRef])
    async def list_service_configs(service_id: str) -> List[ConfigFileRef]:
        rec = state.require_record(service_id)
        return await _allowed_configs(rec)

    @app.get("/api/services/{service_id}/configs/file", response_model=ConfigFileContent)
    async def read_service_config(service_id: str, path: str = Query(...)) -> ConfigFileContent:
        rec = state.require_record(service_id)
        allowed = await _allowed_configs(rec)
        try:
            return state.config_manager.read_config(rec.id, allowed, path)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.put("/api/services/{service_id}/configs/file", response_model=ConfigSaveResult)
    async def save_service_config(service_id: str, req: ConfigSaveRequest) -> ConfigSaveResult:
        rec = state.require_record(service_id)
        allowed = await _allowed_configs(rec)
        try:
            return state.config_manager.write_config(
                service_id=rec.id,
                allowed_refs=allowed,
                requested_path=req.path,
                content=req.content,
                validate_syntax=req.validate_syntax,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.post("/api/services/{service_id}/configs/restore", response_model=ConfigSaveResult)
    async def restore_service_config(service_id: str, req: ConfigRestoreRequest) -> ConfigSaveResult:
        rec = state.require_record(service_id)
        allowed = await _allowed_configs(rec)
        try:
            return state.config_manager.restore_backup(rec.id, allowed, req.path, req.backup_name)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/services/{service_id}/git", response_model=GitStatus)
    async def service_git_status(service_id: str) -> GitStatus:
        rec = state.require_record(service_id)
        if isinstance(state.backend, MockSystemdBackend):
            return state.backend.get_mock_git(rec.unit)
        rt = await state.backend.get_runtime(rec.unit)
        return await get_git_status(rec.working_dir or rt.working_dir)

    @app.post("/api/services/{service_id}/git/update", response_model=GitUpdateResult)
    async def service_git_update(service_id: str, req: GitUpdateRequest) -> GitUpdateResult:
        rec = state.require_record(service_id)
        if isinstance(state.backend, MockSystemdBackend):
            return await state.backend.mock_git_update(rec.unit, req.install_deps, req.restart_after)

        rt = await state.backend.get_runtime(rec.unit)
        res = await run_git_update(rec.working_dir or rt.working_dir, install_deps=req.install_deps)
        if res.ok and req.restart_after:
            action_res = await state.backend.control_unit(rec.unit, "restart")
            res.steps.append(f"systemctl --user restart {rec.unit}")
            res.output = f"{res.output}\n\n$ systemctl --user restart {rec.unit}\n{action_res.message}"
            if not action_res.ok:
                res.ok = False
        return res

    # Static frontend serving (production bundle built into ../web)
    web_root = static_dir or (Path(__file__).resolve().parent.parent / "web")
    assets_dir = web_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if web_root.is_dir():
            candidate = (web_root / full_path).resolve()
            if full_path and str(candidate).startswith(str(web_root.resolve())) and candidate.is_file():
                return FileResponse(str(candidate))
            index_file = web_root / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
        return PlainTextResponse(
            "MAGI Dashboard API is running. Build frontend (`cd frontend && npm run build`) or run Vite dev server.",
            status_code=200,
        )

    return app
