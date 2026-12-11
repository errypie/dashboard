from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


ServiceAction = Literal["start", "stop", "restart", "enable", "disable"]
HealthStatus = Literal["healthy", "degraded", "down", "unknown"]
ConfigFormat = Literal["env", "json", "yaml", "toml", "systemd", "text"]
RestartPolicy = Literal["on-failure", "always", "no", "on-abnormal"]


class ConfigFileRef(BaseModel):
    path: str
    label: str
    format: ConfigFormat
    exists: bool = True
    writable: bool = True
    readonly_hint: bool = False
    size_bytes: int = 0
    modified_at: Optional[str] = None


class ConfigBackupInfo(BaseModel):
    name: str
    created_at: str
    size_bytes: int


class ConfigFileContent(BaseModel):
    path: str
    label: str
    format: ConfigFormat
    content: str
    exists: bool
    writable: bool
    readonly_hint: bool = False
    backups: List[ConfigBackupInfo] = Field(default_factory=list)


class ConfigSaveRequest(BaseModel):
    path: str
    content: str
    validate_syntax: bool = True


class ConfigSaveResult(BaseModel):
    ok: bool
    path: str
    backup_name: Optional[str] = None
    validation_warning: Optional[str] = None
    message: str


class ConfigRestoreRequest(BaseModel):
    path: str
    backup_name: str


class GitStatus(BaseModel):
    available: bool = False
    repo_path: Optional[str] = None
    branch: Optional[str] = None
    commit: Optional[str] = None
    commit_message: Optional[str] = None
    commit_date: Optional[str] = None
    dirty: bool = False
    changed_files: int = 0
    ahead: int = 0
    behind: int = 0
    remote_url: Optional[str] = None


class GitUpdateRequest(BaseModel):
    install_deps: bool = False
    restart_after: bool = True


class GitUpdateResult(BaseModel):
    ok: bool
    steps: List[str] = Field(default_factory=list)
    output: str = ""
    git: Optional[GitStatus] = None


class LogEntry(BaseModel):
    timestamp: str
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    unit: str
    message: str
    pid: Optional[int] = None


class ServiceRecord(BaseModel):
    """Persisted user configuration for a dashboard service."""

    id: str
    name: str
    unit: str
    description: str = ""
    category: str = "service"
    port: Optional[int] = None
    web_url: Optional[str] = None
    health_url: Optional[str] = None
    working_dir: Optional[str] = None
    log_file: Optional[str] = None
    extra_config_files: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    pinned: bool = False


class ServiceCreateRequest(BaseModel):
    id: Optional[str] = None
    name: str
    unit: str
    description: str = ""
    category: str = "service"
    port: Optional[int] = None
    web_url: Optional[str] = None
    health_url: Optional[str] = None
    working_dir: Optional[str] = None
    log_file: Optional[str] = None
    extra_config_files: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    pinned: bool = False


class ServiceUpdateRequest(BaseModel):
    name: Optional[str] = None
    unit: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    port: Optional[int] = None
    web_url: Optional[str] = None
    health_url: Optional[str] = None
    working_dir: Optional[str] = None
    log_file: Optional[str] = None
    extra_config_files: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    pinned: Optional[bool] = None


class LogSourceInfo(BaseModel):
    source_type: Literal["file", "journalctl", "mock", "none"]
    log_file: Optional[str] = None
    file_exists: bool = False
    journalctl_available: bool = False
    journalctl_error: Optional[str] = None
    can_enable_file_logging: bool = False
    suggested_log_file: Optional[str] = None


class EnableFileLoggingRequest(BaseModel):
    log_file: Optional[str] = None
    restart_after: bool = True


class EnableFileLoggingResponse(BaseModel):
    ok: bool
    unit: str
    log_file: str
    backup_name: Optional[str] = None
    steps: List[str] = Field(default_factory=list)
    message: str


class UnitCreateRequest(BaseModel):
    """Request payload for generating a new systemd --user .service unit from UI."""

    name: str
    unit: str
    description: str = ""
    category: str = "service"
    working_dir: str
    exec_start: str
    port: Optional[int] = None
    web_url: Optional[str] = None
    health_url: Optional[str] = None
    env_file_path: Optional[str] = None
    env_file_content: Optional[str] = None
    log_file_path: Optional[str] = None
    enable_file_logging: bool = True
    environment: Dict[str, str] = Field(default_factory=lambda: {"PYTHONUNBUFFERED": "1"})
    restart_policy: RestartPolicy = "on-failure"
    restart_sec: int = Field(default=5, ge=0, le=300)
    no_new_privileges: bool = True
    umask: str = "0077"
    tags: List[str] = Field(default_factory=lambda: ["systemd"])
    pinned: bool = False
    enable_after: bool = True
    start_after: bool = True
    overwrite: bool = False


class UnitPreviewResponse(BaseModel):
    unit: str
    unit_path: str
    unit_content: str
    env_file_path: Optional[str] = None
    env_file_content: Optional[str] = None
    exists: bool = False


class UnitCreateResponse(BaseModel):
    ok: bool
    unit: str
    unit_path: str
    env_file_path: Optional[str] = None
    steps: List[str] = Field(default_factory=list)
    message: str
    service: Optional["ServiceView"] = None


class DiscoverSyncResult(BaseModel):
    imported_count: int
    imported_units: List[str] = Field(default_factory=list)
    total_discovered: int


class ServiceView(BaseModel):
    """Combined registry metadata + live systemd runtime + telemetry + git."""

    id: str
    name: str
    unit: str
    description: str = ""
    category: str = "service"
    tags: List[str] = Field(default_factory=list)
    pinned: bool = False
    managed: bool = True
    is_self: bool = False

    active_state: str = "unknown"
    sub_state: str = "unknown"
    enabled: bool = False
    pid: Optional[int] = None
    uptime_seconds: Optional[int] = None
    cpu_percent: float = 0.0
    memory_mb: float = 0.0
    restart_count: int = 0
    last_error: Optional[str] = None

    port: Optional[int] = None
    web_url: Optional[str] = None
    health_url: Optional[str] = None
    health_status: HealthStatus = "unknown"
    health_latency_ms: Optional[float] = None

    working_dir: Optional[str] = None
    unit_path: Optional[str] = None
    exec_start: Optional[str] = None
    log_file: Optional[str] = None
    log_source_type: Literal["file", "journalctl", "mock", "none"] = "journalctl"
    config_files: List[ConfigFileRef] = Field(default_factory=list)
    git: GitStatus = Field(default_factory=GitStatus)

    cpu_history: List[float] = Field(default_factory=list)
    mem_history: List[float] = Field(default_factory=list)


class DiscoveredUnit(BaseModel):
    unit: str
    suggested_id: str
    description: str = ""
    unit_path: str
    working_dir: Optional[str] = None
    port: Optional[int] = None
    env_files: List[str] = Field(default_factory=list)
    active_state: str = "unknown"
    already_registered: bool = False


class ActionRequest(BaseModel):
    action: ServiceAction


class ActionResult(BaseModel):
    ok: bool
    action: str
    unit: str
    message: str
    output: str = ""


class HostTelemetry(BaseModel):
    mode: Literal["systemd", "mock"]
    hostname: str
    platform: str
    python_version: str
    systemd_unit_dir: str
    cpu_percent: float
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_percent: float
    disk_used_gb: float
    disk_total_gb: float
    uptime_seconds: int
    load_avg: List[float] = Field(default_factory=list)
    cpu_history: List[float] = Field(default_factory=list)
    mem_history: List[float] = Field(default_factory=list)
    services_total: int = 0
    services_active: int = 0
    services_failed: int = 0
    services_inactive: int = 0
