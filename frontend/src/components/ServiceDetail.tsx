import { useState } from "react";
import {
  Activity,
  ExternalLink,
  FileCode2,
  GitBranch,
  Pencil,
  Play,
  Power,
  RotateCw,
  ScrollText,
  Square,
  Trash2,
} from "lucide-react";
import { EvaLineChart } from "@/components/evangelion/line-chart";
import { EvaStatTile } from "@/components/evangelion/sync/stat-tile";
import { EvaStatusPlate } from "@/components/evangelion/sync/status-plate";
import { playSfx } from "@/components/evangelion/sfx";
import { formatUptime } from "@/lib/api";
import type { ServiceAction, ServiceView } from "@/types";
import { ConfigEditorPanel } from "./ConfigEditorPanel";
import { GitPanel } from "./GitPanel";
import { LiveLogsPanel } from "./LiveLogsPanel";

interface ServiceDetailProps {
  service: ServiceView;
  busyActionKey: string | null;
  onAction: (serviceId: string, action: ServiceAction) => Promise<void>;
  onDaemonReloadAndRestart: (serviceId: string, action: ServiceAction, reloadFirst: boolean) => Promise<void>;
  onEdit: () => void;
  onDelete: () => void;
  onRefresh: () => Promise<void>;
  onNotify: (msg: string, variant?: "amber" | "mint" | "emergency") => void;
}

type DetailTab = "telemetry" | "logs" | "configs" | "git";

export function ServiceDetail({
  service,
  busyActionKey,
  onAction,
  onDaemonReloadAndRestart,
  onEdit,
  onDelete,
  onRefresh,
  onNotify,
}: ServiceDetailProps) {
  const [tab, setTab] = useState<DetailTab>("telemetry");

  const isActive = service.active_state === "active";
  const isFailed = service.active_state === "failed";
  const busy = Boolean(busyActionKey?.startsWith(`${service.id}:`));

  const plateTone = isFailed ? "alert" : isActive ? "ok" : "neutral";
  const plateLabel = isFailed
    ? "FAILED"
    : isActive
      ? `${service.active_state.toUpperCase()} · ${service.sub_state.toUpperCase()}`
      : `${service.active_state.toUpperCase()}`;

  const histLen = Math.max(service.cpu_history.length, service.mem_history.length, 2);
  const traceData = Array.from({ length: histLen }, (_, idx) => ({
    t: `T-${String(histLen - idx).padStart(2, "0")}`,
    cpu: Number((service.cpu_history[idx] ?? service.cpu_percent).toFixed(1)),
    mem: Number((service.mem_history[idx] ?? service.memory_mb).toFixed(1)),
  }));

  return (
    <div className="flex flex-col gap-4">
      {/* Emergency alert strip when unit is failed */}
      {isFailed && (
        <div className="eu-alert" data-variant="emergency">
          <div className="eu-alert-hazard" />
          <div className="eu-alert-body flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="eu-alert-head">
                <span className="eu-alert-jp">異常発生</span>
                <span className="eu-alert-title">UNIT FAULT DETECTED // {service.unit}</span>
              </div>
              <p className="eu-alert-desc">
                {service.last_error ?? "Процесс завершился с ошибкой. Проверьте вкладку LIVE LOGS или выполните перезапуск."}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="eu-btn"
                onClick={() => {
                  playSfx("click");
                  setTab("logs");
                }}
              >
                INSPECT LOGS
              </button>
              <button
                type="button"
                className="eu-btn"
                data-variant="emergency"
                disabled={busy}
                onClick={() => void onAction(service.id, "restart")}
              >
                <RotateCw size={14} className={busy ? "animate-spin" : ""} />
                EMERGENCY RESTART
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Command Header Card */}
      <section className="magi-panel">
        <div className="magi-panel-head flex-wrap">
          <div className="flex flex-wrap items-center gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-2xl font-bold tracking-wider text-[var(--eu-ink)]">
                  {service.name}
                </h1>
                <span className="eu-badge" data-variant="blue">
                  {service.unit}
                </span>
                <span className="eu-badge" data-variant={service.enabled ? "mint" : "monolith"}>
                  {service.enabled ? "AUTOSTART ON" : "AUTOSTART OFF"}
                </span>
                {service.is_self && (
                  <span className="eu-badge" data-variant="emergency" title="Это сам дашборд: остановка отключит веб-интерфейс">
                    SELF
                  </span>
                )}
              </div>
              <p className="mt-1 font-mono text-xs text-[var(--eu-muted)]">
                {service.description || "Локальный systemd --user сервис"}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <EvaStatusPlate tone={plateTone} label={plateLabel} labelJp={isFailed ? "停止" : isActive ? "稼働" : "待機"} />
            {service.web_url && (
              <a
                href={service.web_url}
                target="_blank"
                rel="noreferrer"
                className="eu-btn"
                data-variant="nominal"
              >
                <ExternalLink size={14} />
                OPEN UI {service.port ? `:${service.port}` : ""}
              </a>
            )}
          </div>
        </div>

        {/* Process Control Strip */}
        <div className="flex flex-wrap items-center justify-between gap-3 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="eu-btn"
              data-variant="nominal"
              disabled={busy || isActive}
              onClick={() => void onAction(service.id, "start")}
            >
              <Play size={14} />
              START
            </button>
            <button
              type="button"
              className="eu-btn"
              data-variant="primary"
              disabled={busy}
              onClick={() => void onAction(service.id, "restart")}
            >
              <RotateCw size={14} className={busy ? "animate-spin" : ""} />
              RESTART
            </button>
            <button
              type="button"
              className="eu-btn"
              data-variant="emergency"
              disabled={busy || !isActive}
              onClick={() => void onAction(service.id, "stop")}
            >
              <Square size={14} />
              STOP
            </button>
            <button
              type="button"
              className="eu-btn"
              disabled={busy}
              onClick={() => void onAction(service.id, service.enabled ? "disable" : "enable")}
            >
              <Power size={14} />
              {service.enabled ? "DISABLE" : "ENABLE"}
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              className="eu-btn"
              onClick={() => {
                playSfx("click");
                onEdit();
              }}
            >
              <Pencil size={13} />
              EDIT META
            </button>
            <button
              type="button"
              className="eu-btn"
              onClick={() => {
                playSfx("cut");
                onDelete();
              }}
              title="Удалить только из дашборда (файлы и systemd unit останутся)"
            >
              <Trash2 size={13} />
              REMOVE
            </button>
          </div>
        </div>
      </section>

      {/* Main EVA Tabs */}
      <section className="eu-tabs">
        <div className="eu-tablist" role="tablist" aria-label="Service sections">
          {(
            [
              { id: "telemetry", label: "TELEMETRY // 計測", icon: Activity },
              { id: "logs", label: "LIVE LOGS // 記録", icon: ScrollText },
              { id: "configs", label: `CONFIGS (${service.config_files.length}) // 設定`, icon: FileCode2 },
              { id: "git", label: "GIT & UPDATE // 更新", icon: GitBranch },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            const selected = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={selected}
                data-selected={selected ? "" : undefined}
                className="eu-tab inline-flex items-center gap-2"
                onClick={() => {
                  playSfx("select");
                  setTab(item.id);
                }}
              >
                <Icon size={13} />
                {item.label}
              </button>
            );
          })}
        </div>

        <div className="eu-tabpanel">
          {tab === "telemetry" && (
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <EvaStatTile
                  className="magi-stat-tile"
                  label="CPU USAGE"
                  labelJp="負荷"
                  value={service.cpu_percent.toFixed(1)}
                  unit="%"
                  caption={service.pid ? `PID ${service.pid}` : "NO PROCESS"}
                  tone={service.cpu_percent > 80 ? "alert" : isActive ? "ok" : "default"}
                />
                <EvaStatTile
                  className="magi-stat-tile"
                  label="MEMORY RSS"
                  labelJp="領域"
                  value={service.memory_mb.toFixed(1)}
                  unit="MB"
                  caption={`RESTARTS: ${service.restart_count}`}
                  tone={service.memory_mb > 1024 ? "warn" : "default"}
                />
                <EvaStatTile
                  className="magi-stat-tile"
                  label="UPTIME"
                  labelJp="稼働時間"
                  value={formatUptime(service.uptime_seconds)}
                  caption={service.port ? `PORT :${service.port}` : "NO PORT"}
                  tone={isActive ? "ok" : isFailed ? "alert" : "default"}
                />
                <EvaStatTile
                  className="magi-stat-tile"
                  label="HEALTH CHECK"
                  labelJp="応答"
                  value={service.health_status.toUpperCase()}
                  unit={service.health_latency_ms != null ? `${service.health_latency_ms}ms` : undefined}
                  caption={service.health_url ?? (service.port ? `TCP 127.0.0.1:${service.port}` : "NOT SET")}
                  tone={
                    service.health_status === "healthy"
                      ? "ok"
                      : service.health_status === "degraded"
                        ? "warn"
                        : service.health_status === "down"
                          ? "alert"
                          : "default"
                  }
                />
              </div>

              <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
                <EvaLineChart
                  data={traceData}
                  xKey="t"
                  series={[{ key: "cpu", label: "CPU %", tone: "amber" }]}
                  limit={85}
                  max={100}
                  ticks={5}
                  alarm={["HIGH LOAD", "CPU LIMIT"]}
                  title="CPU TELEMETRY TRACE"
                  titleJp="演算波形"
                  height={210}
                  formatY={(v) => `${Math.round(v)}%`}
                  status={[
                    { label: "CURRENT", value: `${service.cpu_percent.toFixed(1)}%`, tone: "amber" },
                    { label: "STATE", value: service.active_state.toUpperCase(), tone: isFailed ? "red" : "mint" },
                  ]}
                />

                <EvaLineChart
                  data={traceData}
                  xKey="t"
                  series={[{ key: "mem", label: "RAM MB", tone: "mint" }]}
                  ticks={5}
                  title="MEMORY FOOTPRINT TRACE"
                  titleJp="記憶領域"
                  height={210}
                  formatY={(v) => `${Math.round(v)}M`}
                  status={[
                    { label: "RSS", value: `${service.memory_mb.toFixed(0)} MB`, tone: "mint" },
                    { label: "PID", value: service.pid ? String(service.pid) : "—", tone: "amber" },
                  ]}
                />
              </div>

              <div className="eu-table-wrap">
                <table className="eu-table">
                  <thead>
                    <tr>
                      <th>PARAMETER</th>
                      <th>VALUE</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>SYSTEMD UNIT FILE</td>
                      <td className="eu-td-mono break-all">{service.unit_path ?? "Not found on disk"}</td>
                    </tr>
                    <tr>
                      <td>WORKING DIRECTORY</td>
                      <td className="eu-td-mono break-all">{service.working_dir ?? "—"}</td>
                    </tr>
                    <tr>
                      <td>EXEC START</td>
                      <td className="eu-td-mono break-all">{service.exec_start ?? "—"}</td>
                    </tr>
                    <tr>
                      <td>LOG SOURCE</td>
                      <td className="eu-td-mono break-all">
                        {service.log_file ? `FILE: ${service.log_file}` : service.log_source_type.toUpperCase()}
                      </td>
                    </tr>
                    <tr>
                      <td>WEB / HEALTH ENDPOINT</td>
                      <td className="eu-td-mono break-all">
                        {service.web_url ?? "—"}
                        {service.health_url ? `  |  health: ${service.health_url}` : ""}
                      </td>
                    </tr>
                    <tr>
                      <td>TAGS / CATEGORY</td>
                      <td>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="eu-badge">{service.category}</span>
                          {service.tags.map((t) => (
                            <span key={t} className="eu-badge" data-variant="monolith">
                              {t}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "logs" && (
            <LiveLogsPanel
              serviceId={service.id}
              unit={service.unit}
              isSelf={service.is_self}
              onRefreshService={onRefresh}
              onNotify={onNotify}
            />
          )}

          {tab === "configs" && (
            <ConfigEditorPanel
              serviceId={service.id}
              configFiles={service.config_files}
              onNotify={onNotify}
              onDaemonReloadAndRestart={(action, reloadFirst) =>
                onDaemonReloadAndRestart(service.id, action, reloadFirst)
              }
            />
          )}

          {tab === "git" && (
            <GitPanel
              serviceId={service.id}
              git={service.git}
              onUpdated={onRefresh}
              onNotify={onNotify}
            />
          )}
        </div>
      </section>
    </div>
  );
}
