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

from .config_manager import ConfigManager
from .git_manager import get_git_status, run_git_update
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
    GitStatus,
    GitUpdateRequest,
    GitUpdateResult,
    HostTelemetry,
    LogEntry,
    ServiceCreateRequest,
    ServiceRecord,
    ServiceUpdateRequest,
    ServiceView,
)
from .registry import ServiceRegistry, normalize_unit
from .systemd_adapter import RealSystemdBackend, ServiceBackend, is_systemd_user_available

HISTORY_LEN = 24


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

    async def start_sampler(self) -> None:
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

        return ServiceView(
            id=rec.id,
            name=rec.name,
            unit=rec.unit,
            description=rec.description or rt.description,
            category=rec.category,
            tags=rec.tags,
            pinned=rec.pinned,
            managed=True,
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

    app = FastAPI(title="MAGI Local Service Command", version="0.1.0", lifespan=lifespan)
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

    @app.get("/api/services/{service_id}/logs", response_model=List[LogEntry])
    async def service_logs(
        service_id: str,
        lines: int = Query(default=150, ge=1, le=2000),
        level: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
    ) -> List[LogEntry]:
        rec = state.require_record(service_id)
        return await state.backend.get_logs(rec.unit, lines=lines, level=level, search=search)

    @app.get("/api/services/{service_id}/logs/stream")
    async def stream_service_logs(
        service_id: str,
        lines: int = Query(default=80, ge=1, le=500),
    ) -> StreamingResponse:
        rec = state.require_record(service_id)

        async def event_gen():
            yield "retry: 2000\n\n"
            async for entry in state.backend.stream_logs(rec.unit, lines=lines):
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
        entries = await state.backend.get_logs(rec.unit, lines=lines)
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
