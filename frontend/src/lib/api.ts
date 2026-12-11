import type {
  ActionResult,
  ConfigFileContent,
  ConfigFileRef,
  ConfigSaveResult,
  DiscoveredUnit,
  DiscoverSyncResult,
  EnableFileLoggingResponse,
  GitStatus,
  GitUpdateResult,
  HostTelemetry,
  LogEntry,
  LogSourceInfo,
  ServiceAction,
  ServiceFormPayload,
  ServiceView,
  UnitCreatePayload,
  UnitCreateResponse,
  UnitPreviewResponse,
} from "@/types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getSystemInfo: () => req<HostTelemetry>("/api/system/info"),
  daemonReload: () => req<ActionResult>("/api/system/daemon-reload", { method: "POST" }),

  listServices: () => req<ServiceView[]>("/api/services"),
  getService: (id: string) => req<ServiceView>(`/api/services/${encodeURIComponent(id)}`),
  discoverUnits: () => req<DiscoveredUnit[]>("/api/services/discover"),
  importAllDiscovered: () =>
    req<DiscoverSyncResult>("/api/services/discover/import-all", { method: "POST" }),
  createService: (payload: ServiceFormPayload) =>
    req<ServiceView>("/api/services", { method: "POST", body: JSON.stringify(payload) }),
  updateService: (id: string, payload: Partial<ServiceFormPayload>) =>
    req<ServiceView>(`/api/services/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteService: (id: string) =>
    req<{ ok: boolean; id: string }>(`/api/services/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  previewUnit: (payload: UnitCreatePayload) =>
    req<UnitPreviewResponse>("/api/units/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createUnit: (payload: UnitCreatePayload) =>
    req<UnitCreateResponse>("/api/units/create", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  runAction: (id: string, action: ServiceAction) =>
    req<ActionResult>(`/api/services/${encodeURIComponent(id)}/action`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  getLogSource: (id: string) =>
    req<LogSourceInfo>(`/api/services/${encodeURIComponent(id)}/logs/source`),
  enableFileLogging: (id: string, log_file: string | null = null, restart_after = true) =>
    req<EnableFileLoggingResponse>(`/api/services/${encodeURIComponent(id)}/logs/enable-file`, {
      method: "POST",
      body: JSON.stringify({ log_file, restart_after }),
    }),
  getLogs: (id: string, params: { lines?: number; level?: string; search?: string } = {}) => {
    const q = new URLSearchParams();
    if (params.lines) q.set("lines", String(params.lines));
    if (params.level && params.level !== "ALL") q.set("level", params.level);
    if (params.search) q.set("search", params.search);
    return req<LogEntry[]>(`/api/services/${encodeURIComponent(id)}/logs?${q.toString()}`);
  },
  logStreamUrl: (id: string, lines = 80) =>
    `/api/services/${encodeURIComponent(id)}/logs/stream?lines=${lines}`,
  logDownloadUrl: (id: string, lines = 1000) =>
    `/api/services/${encodeURIComponent(id)}/logs/download?lines=${lines}`,

  listConfigs: (id: string) => req<ConfigFileRef[]>(`/api/services/${encodeURIComponent(id)}/configs`),
  readConfig: (id: string, path: string) =>
    req<ConfigFileContent>(
      `/api/services/${encodeURIComponent(id)}/configs/file?path=${encodeURIComponent(path)}`,
    ),
  saveConfig: (id: string, path: string, content: string, validate_syntax = true) =>
    req<ConfigSaveResult>(`/api/services/${encodeURIComponent(id)}/configs/file`, {
      method: "PUT",
      body: JSON.stringify({ path, content, validate_syntax }),
    }),
  restoreConfig: (id: string, path: string, backup_name: string) =>
    req<ConfigSaveResult>(`/api/services/${encodeURIComponent(id)}/configs/restore`, {
      method: "POST",
      body: JSON.stringify({ path, backup_name }),
    }),

  getGitStatus: (id: string) => req<GitStatus>(`/api/services/${encodeURIComponent(id)}/git`),
  gitUpdate: (id: string, install_deps: boolean, restart_after: boolean) =>
    req<GitUpdateResult>(`/api/services/${encodeURIComponent(id)}/git/update`, {
      method: "POST",
      body: JSON.stringify({ install_deps, restart_after }),
    }),
};

export function formatUptime(seconds: number | null | undefined): string {
  if (seconds == null || seconds < 0) return "OFFLINE";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (d > 0) return `${d}d ${String(h).padStart(2, "0")}h ${String(m).padStart(2, "0")}m`;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m ${String(s).padStart(2, "0")}s`;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

export function formatTimeShort(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString("ru-RU", { hour12: false });
  } catch {
    return iso.slice(11, 19);
  }
}
