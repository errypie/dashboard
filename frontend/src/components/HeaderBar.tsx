import { FilePlus2, Radio, RefreshCw, Volume2, VolumeX } from "lucide-react";
import { EVA_THEMES, type EvaTheme } from "@/components/evangelion/theme";
import { EvaStatusPlate } from "@/components/evangelion/sync/status-plate";
import { playSfx } from "@/components/evangelion/sfx";
import type { HostTelemetry } from "@/types";

interface HeaderBarProps {
  system: HostTelemetry | null;
  theme: EvaTheme;
  onThemeChange: (t: EvaTheme) => void;
  sfxOn: boolean;
  onToggleSfx: () => void;
  onOpenDiscover: () => void;
  onOpenCreateUnit: () => void;
  onDaemonReload: () => void;
  reloadingDaemon: boolean;
}

export function HeaderBar({
  system,
  theme,
  onThemeChange,
  sfxOn,
  onToggleSfx,
  onOpenDiscover,
  onOpenCreateUnit,
  onDaemonReload,
  reloadingDaemon,
}: HeaderBarProps) {
  const hasFailed = (system?.services_failed ?? 0) > 0;
  const plateTone = hasFailed ? "alert" : system ? "ok" : "neutral";
  const plateLabel = hasFailed
    ? `ALERT (${system?.services_failed} FAILED)`
    : system
      ? `NOMINAL (${system.services_active}/${system.services_total})`
      : "LINKING";

  return (
    <header className="magi-topbar">
      <div className="magi-brand">
        <span className="magi-brand-jp" aria-hidden>
          統合制御
        </span>
        <div>
          <div className="magi-brand-title">MAGI // SERVICE COMMAND</div>
          <div className="magi-brand-sub">
            {system ? (
              <>
                HOST: <strong>{system.hostname}</strong> ·{" "}
                {system.mode === "systemd" ? "SYSTEMD --USER LIVE" : "MOCK DEMO MODE (MACOS/DEV)"} ·{" "}
                {system.systemd_unit_dir}
              </>
            ) : (
              "INITIALIZING TELEMETRY LINK..."
            )}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <EvaStatusPlate
          tone={plateTone}
          label={plateLabel}
          labelJp={hasFailed ? "異常" : "正常"}
          className="!px-3 !py-1.5"
        />

        {system?.mode === "mock" && (
          <span className="eu-badge" data-variant="blue" title="На Linux автоматически переключится на реальный systemd --user">
            SIMULATION
          </span>
        )}

        <button
          type="button"
          className="eu-btn"
          onClick={() => {
            playSfx("click");
            onOpenDiscover();
          }}
        >
          <Radio size={14} />
          DISCOVER
        </button>

        <button
          type="button"
          className="eu-btn"
          data-variant="primary"
          onClick={() => {
            playSfx("select");
            onOpenCreateUnit();
          }}
        >
          <FilePlus2 size={14} />
          CREATE UNIT
        </button>

        <button
          type="button"
          className="eu-btn"
          disabled={reloadingDaemon}
          onClick={() => {
            playSfx("click");
            onDaemonReload();
          }}
          title="systemctl --user daemon-reload"
        >
          <RefreshCw size={14} className={reloadingDaemon ? "animate-spin" : ""} />
          DAEMON-RELOAD
        </button>

        <button
          type="button"
          className="eu-toggle"
          aria-pressed={sfxOn}
          onClick={onToggleSfx}
          title="Переключить звуки терминала EVA"
        >
          {sfxOn ? <Volume2 size={14} /> : <VolumeX size={14} />}
        </button>

        <div className="eu-seg eu-theme-seg" role="radiogroup" aria-label="Evangelion UI Theme">
          {EVA_THEMES.map((item) => (
            <button
              key={item.id}
              type="button"
              role="radio"
              aria-checked={theme === item.id}
              data-selected={theme === item.id ? "" : undefined}
              className="eu-seg-item"
              onClick={() => {
                playSfx("select");
                onThemeChange(item.id);
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
    </header>
  );
}
