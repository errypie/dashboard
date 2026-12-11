import { EvaAreaChart } from "@/components/evangelion/area-chart";
import { EvaEmergencyHex } from "@/components/evangelion/emergency-hex";
import { EvaLevelBars } from "@/components/evangelion/level-bars";
import { EvaMeter } from "@/components/evangelion/meter";
import { EvaStatTile } from "@/components/evangelion/sync/stat-tile";
import { formatUptime } from "@/lib/api";
import type { HostTelemetry, ServiceView } from "@/types";

interface TelemetryOverviewProps {
  system: HostTelemetry | null;
  services: ServiceView[];
  collapsed: boolean;
  onToggleCollapsed: () => void;
}

export function TelemetryOverview({
  system,
  services,
  collapsed,
  onToggleCollapsed,
}: TelemetryOverviewProps) {
  if (!system) return null;

  const historyLen = Math.max(system.cpu_history.length, system.mem_history.length, 2);
  const chartData = Array.from({ length: historyLen }, (_, idx) => ({
    t: `T-${String(historyLen - idx).padStart(2, "0")}`,
    cpu: system.cpu_history[idx] ?? system.cpu_percent,
    mem: system.mem_history[idx] ?? system.memory_percent,
  }));

  const serviceColumns = services.slice(0, 8).map((s) => {
    const score =
      s.active_state === "active"
        ? s.health_status === "healthy"
          ? 92
          : s.health_status === "degraded"
            ? 62
            : 45
        : s.active_state === "failed"
          ? 18
          : 8;
    const tone: "mint" | "amber" | "red" | "grey" =
      s.active_state === "failed"
        ? "red"
        : s.active_state === "active"
          ? s.health_status === "degraded"
            ? "amber"
            : "mint"
          : "grey";

    return {
      key: s.id,
      label: s.name.slice(0, 8),
      value: score,
      tone,
    };
  });

  return (
    <section className="magi-panel">
      <div className="magi-panel-head">
        <div className="magi-panel-title">
          <span>HOST &amp; FLEET TELEMETRY</span>
          <span className="magi-jp-sub">機体状態監視</span>
        </div>
        <div className="flex items-center gap-3">
          <span className="eu-inline-meta hidden sm:inline">
            UPTIME <strong>{formatUptime(system.uptime_seconds)}</strong>
            {system.load_avg.length > 0 && (
              <>
                {" "}
                · LOAD <strong>{system.load_avg.join(" / ")}</strong>
              </>
            )}
          </span>
          <button type="button" className="eu-toggle" aria-pressed={!collapsed} onClick={onToggleCollapsed}>
            {collapsed ? "EXPAND DECK" : "COMPACT"}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="grid grid-cols-1 gap-4 p-4 xl:grid-cols-12">
          {/* Left: KPI Tiles + Segmented Meters */}
          <div className="flex flex-col gap-3 xl:col-span-4">
            <div className="grid grid-cols-2 gap-2.5">
              <EvaStatTile
                className="magi-stat-tile"
                label="HOST CPU"
                labelJp="演算"
                value={system.cpu_percent.toFixed(1)}
                unit="%"
                caption={system.platform.split(" ")[0]}
                tone={system.cpu_percent > 85 ? "alert" : system.cpu_percent > 65 ? "warn" : "ok"}
              />
              <EvaStatTile
                className="magi-stat-tile"
                label="MEMORY"
                labelJp="記憶"
                value={system.memory_percent.toFixed(1)}
                unit="%"
                caption={`${system.memory_used_gb} / ${system.memory_total_gb} GB`}
                tone={system.memory_percent > 88 ? "alert" : system.memory_percent > 72 ? "warn" : "default"}
              />
              <EvaStatTile
                className="magi-stat-tile"
                label="ACTIVE UNITS"
                labelJp="稼働"
                value={`${system.services_active}/${system.services_total}`}
                caption={`${system.services_inactive} STOPPED`}
                tone={system.services_failed > 0 ? "alert" : "ok"}
              />
              <EvaStatTile
                className="magi-stat-tile"
                label="STORAGE"
                labelJp="容量"
                value={system.disk_percent.toFixed(0)}
                unit="%"
                caption={`${system.disk_used_gb} / ${system.disk_total_gb} GB`}
                tone={system.disk_percent > 90 ? "alert" : "default"}
              />
            </div>

            <div className="eu-life-box flex flex-col gap-2.5">
              <EvaMeter
                label="CPU LOAD"
                value={system.cpu_percent}
                low={50}
                high={80}
                optimum={20}
                segments={18}
                showValue
                size="sm"
              />
              <EvaMeter
                label="RAM ALLOCATION"
                value={system.memory_percent}
                low={60}
                high={85}
                optimum={30}
                segments={18}
                showValue
                size="sm"
              />
            </div>
          </div>

          {/* Center: Rolling Area Chart */}
          <div className="xl:col-span-5">
            <EvaAreaChart
              data={chartData}
              xKey="t"
              series={[
                { key: "cpu", label: "CPU %", tone: "amber" },
                { key: "mem", label: "RAM %", tone: "blue" },
              ]}
              title="SYSTEM LOAD TRACE"
              titleJp="負荷推移"
              axes
              legend
              height={186}
              formatY={(v) => `${Math.round(v)}%`}
            />
          </div>

          {/* Right: Unit Health Bars + Emergency Indicator */}
          <div className="flex flex-col justify-between gap-3 xl:col-span-3">
            {serviceColumns.length > 0 ? (
              <EvaLevelBars
                columns={serviceColumns}
                segments={8}
                max={100}
                threshold={40}
                label="UNIT INTEGRITY"
                thresholdLabel={system.services_failed > 0 ? `${system.services_failed} FAULT` : "MIN 40%"}
                box
              />
            ) : (
              <div className="eu-life-box text-center text-xs text-[var(--eu-muted)]">
                NO UNITS REGISTERED
              </div>
            )}

            <div className="eu-life-box flex items-center justify-between gap-3">
              <div>
                <div className="eu-field-label">FLEET CONDITION</div>
                <div className="mt-1 font-mono text-xs text-[var(--eu-muted)]">
                  {system.services_failed > 0
                    ? "Обнаружены аварийные юниты — требуется перезапуск или проверка логов."
                    : "Все активные локальные сервисы работают в штатном режиме."}
                </div>
              </div>
              <EvaEmergencyHex
                word={system.services_failed > 0 ? "FAULT" : "NOMINAL"}
                tone={system.services_failed > 0 ? "red" : "amber"}
                lit={system.services_failed > 0}
                size={84}
              />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
