export type ServiceAction = "start" | "stop" | "restart" | "enable" | "disable";
export type HealthStatus = "healthy" | "degraded" | "down" | "unknown";
export type ConfigFormat = "env" | "json" | "yaml" | "toml" | "systemd" | "text";
export type LogLevel = "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";
export type RestartPolicy = "on-failure" | "always" | "no" | "on-abnormal";

export interface ConfigFileRef {
  path: string;
  label: string;
  format: ConfigFormat;
  exists: boolean;
  writable: boolean;
  readonly_hint: boolean;
  size_bytes: number;
  modified_at: string | null;
}

export interface ConfigBackupInfo {
  name: string;
  created_at: string;
  size_bytes: number;
}

export interface ConfigFileContent {
  path: string;
  label: string;
  format: ConfigFormat;
  content: string;
  exists: boolean;
  writable: boolean;
  readonly_hint: boolean;
  backups: ConfigBackupInfo[];
}

export interface ConfigSaveResult {
  ok: boolean;
  path: string;
  backup_name: string | null;
  validation_warning: string | null;
  message: string;
}

export interface GitStatus {
  available: boolean;
  repo_path: string | null;
  branch: string | null;
  commit: string | null;
  commit_message: string | null;
  commit_date: string | null;
  dirty: boolean;
  changed_files: number;
  ahead: number;
  behind: number;
  remote_url: string | null;
}

export interface GitUpdateResult {
  ok: boolean;
  steps: string[];
  output: string;
  git: GitStatus | null;
}

export interface LogEntry {
  timestamp: string;
  level: LogLevel;
  unit: string;
  message: string;
  pid: number | null;
}

export interface ServiceView {
  id: string;
  name: string;
  unit: string;
  description: string;
  category: string;
  tags: string[];
  pinned: boolean;
  managed: boolean;
  is_self: boolean;

  active_state: string;
  sub_state: string;
  enabled: boolean;
  pid: number | null;
  uptime_seconds: number | null;
  cpu_percent: number;
  memory_mb: number;
  restart_count: number;
  last_error: string | null;

  port: number | null;
  web_url: string | null;
  health_url: string | null;
  health_status: HealthStatus;
  health_latency_ms: number | null;

  working_dir: string | null;
  unit_path: string | null;
  exec_start: string | null;
  log_file: string | null;
  log_source_type: "file" | "journalctl" | "mock" | "none";
  config_files: ConfigFileRef[];
  git: GitStatus;

  cpu_history: number[];
  mem_history: number[];
}

export interface DiscoveredUnit {
  unit: string;
  suggested_id: string;
  description: string;
  unit_path: string;
  working_dir: string | null;
  port: number | null;
  env_files: string[];
  active_state: string;
  already_registered: boolean;
}

export interface DiscoverSyncResult {
  imported_count: number;
  imported_units: string[];
  total_discovered: number;
}

export interface ActionResult {
  ok: boolean;
  action: string;
  unit: string;
  message: string;
  output: string;
}

export interface HostTelemetry {
  mode: "systemd" | "mock";
  hostname: string;
  platform: string;
  python_version: string;
  systemd_unit_dir: string;
  cpu_percent: number;
  memory_percent: number;
  memory_used_gb: number;
  memory_total_gb: number;
  disk_percent: number;
  disk_used_gb: number;
  disk_total_gb: number;
  uptime_seconds: number;
  load_avg: number[];
  cpu_history: number[];
  mem_history: number[];
  services_total: number;
  services_active: number;
  services_failed: number;
  services_inactive: number;
}

export interface ServiceFormPayload {
  name: string;
  unit: string;
  description: string;
  category: string;
  port: number | null;
  web_url: string | null;
  health_url: string | null;
  working_dir: string | null;
  log_file: string | null;
  extra_config_files: string[];
  tags: string[];
  pinned: boolean;
}

export interface UnitCreatePayload {
  name: string;
  unit: string;
  description: string;
  category: string;
  working_dir: string;
  exec_start: string;
  port: number | null;
  web_url: string | null;
  health_url: string | null;
  env_file_path: string | null;
  env_file_content: string | null;
  log_file_path?: string | null;
  enable_file_logging?: boolean;
  environment: Record<string, string>;
  restart_policy: RestartPolicy;
  restart_sec: number;
  no_new_privileges: boolean;
  umask: string;
  tags: string[];
  pinned: boolean;
  enable_after: boolean;
  start_after: boolean;
  overwrite: boolean;
}

export interface UnitPreviewResponse {
  unit: string;
  unit_path: string;
  unit_content: string;
  env_file_path: string | null;
  env_file_content: string | null;
  exists: boolean;
}

export interface UnitCreateResponse {
  ok: boolean;
  unit: string;
  unit_path: string;
  env_file_path: string | null;
  steps: string[];
  message: string;
  service: ServiceView | null;
}

export interface LogSourceInfo {
  source_type: "file" | "journalctl" | "mock" | "none";
  log_file: string | null;
  file_exists: boolean;
  journalctl_available: boolean;
  journalctl_error: string | null;
  can_enable_file_logging: boolean;
  suggested_log_file: string | null;
}

export interface EnableFileLoggingResponse {
  ok: boolean;
  unit: string;
  log_file: string;
  backup_name: string | null;
  steps: string[];
  message: string;
}
