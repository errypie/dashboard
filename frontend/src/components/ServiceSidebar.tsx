import { ExternalLink, GitBranch, Play, RotateCw, Search, Square } from "lucide-react";
import { playSfx } from "@/components/evangelion/sfx";
import type { ServiceAction, ServiceView } from "@/types";

interface ServiceSidebarProps {
  services: ServiceView[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  search: string;
  onSearchChange: (val: string) => void;
  statusFilter: "ALL" | "ACTIVE" | "FAILED" | "STOPPED";
  onStatusFilterChange: (val: "ALL" | "ACTIVE" | "FAILED" | "STOPPED") => void;
  onQuickAction: (serviceId: string, action: ServiceAction) => void;
  busyActionKey: string | null;
}

function badgeVariantFor(state: string): string {
  if (state === "active") return "mint";
  if (state === "failed") return "red-plate";
  if (state === "activating" || state === "deactivating") return "amber";
  return "monolith";
}

export function ServiceSidebar({
  services,
  selectedId,
  onSelect,
  search,
  onSearchChange,
  statusFilter,
  onStatusFilterChange,
  onQuickAction,
  busyActionKey,
}: ServiceSidebarProps) {
  const filtered = services.filter((s) => {
    if (statusFilter === "ACTIVE" && s.active_state !== "active") return false;
    if (statusFilter === "FAILED" && s.active_state !== "failed") return false;
    if (statusFilter === "STOPPED" && (s.active_state === "active" || s.active_state === "failed")) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      const hay = `${s.name} ${s.unit} ${s.description} ${s.tags.join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  return (
    <aside className="magi-panel flex flex-col overflow-hidden">
      <div className="magi-panel-head">
        <div className="magi-panel-title">
          <span>UNIT ROSTER</span>
          <span className="magi-jp-sub">対象一覧</span>
        </div>
        <span className="eu-badge">{filtered.length} UNITS</span>
      </div>

      <div className="flex flex-col gap-2.5 border-b border-[var(--eu-border-soft)] p-3">
        <div className="eu-input-group items-center">
          <span className="pl-2.5 text-[var(--eu-muted)]">
            <Search size={14} />
          </span>
          <input
            type="text"
            className="eu-input"
            placeholder="Фильтр по имени, юниту, тегу..."
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
          />
          {search && (
            <button type="button" className="eu-input-clear" onClick={() => onSearchChange("")}>
              CLR
            </button>
          )}
        </div>

        <div className="eu-seg w-full" role="radiogroup" aria-label="Status Filter">
          {(["ALL", "ACTIVE", "FAILED", "STOPPED"] as const).map((st) => (
            <button
              key={st}
              type="button"
              role="radio"
              aria-checked={statusFilter === st}
              data-selected={statusFilter === st ? "" : undefined}
              data-tone={st === "FAILED" ? "alert" : st === "ACTIVE" ? "mint" : undefined}
              className="eu-seg-item flex-1"
              onClick={() => {
                playSfx("click");
                onStatusFilterChange(st);
              }}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      <div className="max-h-[720px] flex-1 overflow-y-auto">
        {filtered.length === 0 ? (
          <div className="p-6 text-center font-mono text-xs text-[var(--eu-muted)]">
            Нет сервисов по текущему фильтру. Нажмите <strong>DISCOVER</strong> или{" "}
            <strong>ADD UNIT</strong>.
          </div>
        ) : (
          filtered.map((svc) => {
            const selected = svc.id === selectedId;
            const isActive = svc.active_state === "active";
            const isFailed = svc.active_state === "failed";
            const busy = busyActionKey?.startsWith(`${svc.id}:`);

            return (
              <div
                key={svc.id}
                role="button"
                tabIndex={0}
                data-selected={selected}
                data-failed={isFailed}
                className="magi-service-row"
                onClick={() => {
                  playSfx("select");
                  onSelect(svc.id);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(svc.id);
                  }
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-bold tracking-wider text-[var(--eu-ink)]">
                        {svc.name}
                      </span>
                      {svc.git.available && svc.git.behind > 0 && (
                        <span className="eu-badge !px-1.5 !py-0.5 !text-[10px]" data-variant="blue">
                          <GitBranch size={10} className="mr-1" />↓{svc.git.behind}
                        </span>
                      )}
                    </div>
                    <div className="truncate font-mono text-[11px] text-[var(--eu-muted)]">
                      {svc.unit}
                      {svc.port ? ` · :${svc.port}` : ""}
                    </div>
                  </div>
                  <span className="eu-badge" data-variant={badgeVariantFor(svc.active_state)}>
                    {svc.active_state}
                  </span>
                </div>

                <div className="mt-2 flex items-center justify-between gap-2 font-mono text-[11px] text-[var(--eu-muted)]">
                  <div className="flex items-center gap-3 tabular-nums">
                    <span>CPU {svc.cpu_percent.toFixed(1)}%</span>
                    <span>RAM {svc.memory_mb.toFixed(0)}M</span>
                    {svc.health_latency_ms != null && (
                      <span className="eu-txt-mint">{svc.health_latency_ms}ms</span>
                    )}
                  </div>

                  <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                    {isActive ? (
                      <>
                        <button
                          type="button"
                          className="eu-toast-x"
                          title="Restart"
                          disabled={Boolean(busy)}
                          onClick={() => onQuickAction(svc.id, "restart")}
                        >
                          <RotateCw size={12} className={busy ? "animate-spin" : ""} />
                        </button>
                        <button
                          type="button"
                          className="eu-toast-x eu-txt-alert"
                          title="Stop"
                          disabled={Boolean(busy)}
                          onClick={() => onQuickAction(svc.id, "stop")}
                        >
                          <Square size={12} />
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="eu-toast-x eu-txt-mint"
                        title="Start"
                        disabled={Boolean(busy)}
                        onClick={() => onQuickAction(svc.id, "start")}
                      >
                        <Play size={12} />
                      </button>
                    )}

                    {svc.web_url && isActive && (
                      <a
                        href={svc.web_url}
                        target="_blank"
                        rel="noreferrer"
                        className="eu-toast-x inline-flex items-center justify-center"
                        title={`Open ${svc.web_url}`}
                      >
                        <ExternalLink size={12} />
                      </a>
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
