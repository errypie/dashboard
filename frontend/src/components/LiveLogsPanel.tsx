import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, FileText, Pause, Play, Search, Trash2 } from "lucide-react";
import { api, formatTimeShort } from "@/lib/api";
import { playSfx } from "@/components/evangelion/sfx";
import type { LogEntry, LogSourceInfo } from "@/types";

interface LiveLogsPanelProps {
  serviceId: string;
  unit: string;
  isSelf?: boolean;
  onRefreshService: () => Promise<void>;
  onNotify: (msg: string, variant?: "amber" | "mint" | "emergency") => void;
}

const LEVELS = ["ALL", "INFO", "WARNING", "ERROR", "DEBUG"] as const;

export function LiveLogsPanel({
  serviceId,
  unit,
  isSelf = false,
  onRefreshService,
  onNotify,
}: LiveLogsPanelProps) {
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [sourceInfo, setSourceInfo] = useState<LogSourceInfo | null>(null);
  const [enablingFile, setEnablingFile] = useState(false);
  const [streamEpoch, setStreamEpoch] = useState(0);
  const [streaming, setStreaming] = useState(true);
  const [connected, setConnected] = useState(false);
  const [level, setLevel] = useState<(typeof LEVELS)[number]>("ALL");
  const [search, setSearch] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const [tailLines, setTailLines] = useState(120);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const loadSource = useCallback(async () => {
    try {
      const info = await api.getLogSource(serviceId);
      setSourceInfo(info);
    } catch {
      setSourceInfo(null);
    }
  }, [serviceId]);

  useEffect(() => {
    void loadSource();
  }, [loadSource, streamEpoch]);

  useEffect(() => {
    setLogs([]);
    setConnected(false);

    if (!streaming) {
      let active = true;
      api
        .getLogs(serviceId, { lines: tailLines })
        .then((items) => {
          if (active) setLogs(items);
        })
        .catch(() => {});
      return () => {
        active = false;
      };
    }

    const es = new EventSource(api.logStreamUrl(serviceId, tailLines));
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (ev) => {
      try {
        const entry = JSON.parse(ev.data) as LogEntry;
        setConnected(true);
        setLogs((prev) => {
          const next = [...prev, entry];
          return next.length > 1000 ? next.slice(-1000) : next;
        });
      } catch {
        // ignore malformed chunk
      }
    };

    return () => {
      es.close();
      setConnected(false);
    };
  }, [serviceId, streaming, tailLines, streamEpoch]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return logs.filter((entry) => {
      if (level !== "ALL") {
        if (level === "ERROR") {
          if (entry.level !== "ERROR" && entry.level !== "CRITICAL") return false;
        } else if (entry.level !== level) {
          return false;
        }
      }
      if (q && !entry.message.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [logs, level, search]);

  useEffect(() => {
    if (autoScroll && boxRef.current) {
      boxRef.current.scrollTop = boxRef.current.scrollHeight;
    }
  }, [filtered, autoScroll]);

  const handleEnableFileLogging = async (restartAfter: boolean) => {
    setEnablingFile(true);
    playSfx("select");
    try {
      const res = await api.enableFileLogging(serviceId, null, restartAfter);
      playSfx("confirm");
      onNotify(res.message, "mint");
      await onRefreshService();
      setStreamEpoch((n) => n + 1);
    } catch (err) {
      playSfx("alert");
      onNotify(err instanceof Error ? err.message : "Не удалось включить файловое логирование", "emergency");
    } finally {
      setEnablingFile(false);
    }
  };

  const journalBlocked = sourceInfo?.source_type === "none";
  const showFileSwitchBanner =
    sourceInfo && sourceInfo.source_type !== "file" && sourceInfo.can_enable_file_logging;

  return (
    <div className="flex flex-col gap-3">
      {showFileSwitchBanner && (
        <div className="eu-alert" data-variant={journalBlocked ? "emergency" : undefined}>
          <div className={journalBlocked ? "eu-alert-hazard" : "eu-alert-rail"} />
          <div className="eu-alert-body flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="eu-alert-head">
                <span className="eu-alert-jp">{journalBlocked ? "制限" : "推奨"}</span>
                <span className="eu-alert-title">
                  {journalBlocked
                    ? "JOURNALCTL ОГРАНИЧЕН — ВКЛЮЧИТЕ ФАЙЛОВЫЕ ЛОГИ"
                    : "ПЕРЕКЛЮЧИТЬ ЮНИТ НА ФАЙЛОВЫЙ ЛОГ (БЕЗ JOURNALCTL)"}
                </span>
              </div>
              <p className="eu-alert-desc">
                {journalBlocked && sourceInfo.journalctl_error
                  ? `journalctl: ${sourceInfo.journalctl_error}. `
                  : ""}
                Дашборд автоматически добавит <code>StandardOutput/StandardError</code> в{" "}
                <strong>{unit}</strong> (с авто-бэкапом), и Live Logs будет читать напрямую из{" "}
                <code>{sourceInfo.suggested_log_file}</code>.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {!isSelf && (
                <button
                  type="button"
                  className="eu-btn"
                  data-variant="primary"
                  disabled={enablingFile}
                  onClick={() => void handleEnableFileLogging(true)}
                >
                  <FileText size={13} />
                  {enablingFile ? "PATCHING..." : "ENABLE FILE LOGGING & RESTART"}
                </button>
              )}
              <button
                type="button"
                className="eu-btn"
                disabled={enablingFile}
                onClick={() => void handleEnableFileLogging(false)}
              >
                PATCH UNIT ONLY
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="eu-btn"
            data-variant={streaming ? "nominal" : undefined}
            onClick={() => {
              playSfx("click");
              setStreaming((v) => !v);
            }}
          >
            {streaming ? <Pause size={13} /> : <Play size={13} />}
            {streaming ? "PAUSE STREAM" : "RESUME LIVE"}
          </button>

          <span className="eu-badge" data-variant={connected ? "mint" : "monolith"}>
            {streaming ? (connected ? "SSE LIVE" : "CONNECTING") : "PAUSED"}
          </span>

          {sourceInfo && (
            <span
              className="eu-badge"
              data-variant={
                sourceInfo.source_type === "file"
                  ? "mint"
                  : sourceInfo.source_type === "none"
                    ? "emergency"
                    : "blue"
              }
            >
              {sourceInfo.source_type === "file"
                ? "FILE TAIL"
                : sourceInfo.source_type === "journalctl"
                  ? "JOURNALCTL"
                  : sourceInfo.source_type === "mock"
                    ? "MOCK STREAM"
                    : "NO SOURCE"}
            </span>
          )}

          <div className="eu-seg" role="radiogroup" aria-label="Log level filter">
            {LEVELS.map((lvl) => (
              <button
                key={lvl}
                type="button"
                role="radio"
                aria-checked={level === lvl}
                data-selected={level === lvl ? "" : undefined}
                data-tone={lvl === "ERROR" ? "alert" : lvl === "INFO" ? "mint" : undefined}
                className="eu-seg-item"
                onClick={() => setLevel(lvl)}
              >
                {lvl}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            className="eu-select-trigger !w-auto !py-1.5 !text-xs"
            value={tailLines}
            onChange={(e) => setTailLines(Number(e.target.value))}
            aria-label="Tail size"
          >
            <option value={80}>TAIL 80</option>
            <option value={120}>TAIL 120</option>
            <option value={300}>TAIL 300</option>
            <option value={500}>TAIL 500</option>
          </select>

          <button
            type="button"
            className="eu-toggle"
            aria-pressed={autoScroll}
            onClick={() => setAutoScroll((v) => !v)}
          >
            AUTO-SCROLL
          </button>

          <button
            type="button"
            className="eu-btn"
            onClick={() => {
              playSfx("cut");
              setLogs([]);
            }}
          >
            <Trash2 size={13} />
            CLEAR
          </button>

          <a
            href={api.logDownloadUrl(serviceId, 1500)}
            className="eu-btn"
            download={`${serviceId}.log`}
          >
            <Download size={13} />
            EXPORT
          </a>
        </div>
      </div>

      <div className="eu-input-group items-center">
        <span className="pl-2.5 text-[var(--eu-muted)]">
          <Search size={14} />
        </span>
        <input
          type="text"
          className="eu-input"
          placeholder={`Поиск по журналу ${unit}...`}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        {search && (
          <button type="button" className="eu-input-clear" onClick={() => setSearch("")}>
            CLR
          </button>
        )}
      </div>

      <div ref={boxRef} className="magi-log-stream" role="log" aria-live="off">
        {filtered.length === 0 ? (
          <div className="py-16 text-center text-xs text-[var(--eu-muted)]">
            {sourceInfo?.source_type === "file"
              ? "Файл лога пока пуст — новые записи появятся здесь автоматически в реальном времени."
              : "Журнал пуст или недоступен. Нажмите «ENABLE FILE LOGGING» выше, чтобы перевести сервис на файловый лог."}
          </div>
        ) : (
          filtered.map((entry, idx) => (
            <div key={`${entry.timestamp}-${idx}`} className="magi-log-line" data-level={entry.level}>
              <span className="text-[var(--eu-muted)] tabular-nums">
                {formatTimeShort(entry.timestamp)}
              </span>
              <span className="font-bold">[{entry.level}]</span>
              <span className="whitespace-pre-wrap">{entry.message}</span>
            </div>
          ))
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-[var(--eu-muted)]">
        <span className="truncate">
          SOURCE:{" "}
          <strong>
            {sourceInfo?.source_type === "file" && sourceInfo.log_file
              ? `FILE ${sourceInfo.log_file}`
              : `journalctl --user -u ${unit} -f`}
          </strong>
        </span>
        <span>
          SHOWN <strong>{filtered.length}</strong> / {logs.length} LINES
        </span>
      </div>
    </div>
  );
}
