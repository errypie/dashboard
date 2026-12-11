import { useEffect, useState } from "react";
import { AlertTriangle, FileCode2, History, RefreshCw, RotateCcw, Save } from "lucide-react";
import { api } from "@/lib/api";
import { playSfx } from "@/components/evangelion/sfx";
import type { ConfigFileContent, ConfigFileRef, ServiceAction } from "@/types";

interface ConfigEditorPanelProps {
  serviceId: string;
  configFiles: ConfigFileRef[];
  onNotify: (msg: string, variant?: "amber" | "mint" | "emergency") => void;
  onDaemonReloadAndRestart: (action: ServiceAction, reloadFirst: boolean) => Promise<void>;
}

export function ConfigEditorPanel({
  serviceId,
  configFiles,
  onNotify,
  onDaemonReloadAndRestart,
}: ConfigEditorPanelProps) {
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [fileData, setFileData] = useState<ConfigFileContent | null>(null);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [validateSyntax, setValidateSyntax] = useState(true);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState<{ path: string; isUnit: boolean } | null>(null);

  useEffect(() => {
    if (configFiles.length === 0) {
      setSelectedPath(null);
      setFileData(null);
      setDraft("");
      return;
    }
    const stillExists = configFiles.some((f) => f.path === selectedPath);
    if (!stillExists) {
      const preferred =
        configFiles.find((f) => f.label === "local.env") ??
        configFiles.find((f) => !f.readonly_hint) ??
        configFiles[0];
      setSelectedPath(preferred.path);
    }
  }, [serviceId, configFiles, selectedPath]);

  const loadFile = async (path: string) => {
    setLoading(true);
    setValidationError(null);
    setSavedNotice(null);
    try {
      const data = await api.readConfig(serviceId, path);
      setFileData(data);
      setDraft(data.content);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to load config file", "emergency");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (selectedPath) {
      void loadFile(selectedPath);
    }
  }, [serviceId, selectedPath]);

  const dirty = fileData !== null && draft !== fileData.content;

  const handleSave = async () => {
    if (!selectedPath) return;
    setSaving(true);
    setValidationError(null);
    try {
      const res = await api.saveConfig(serviceId, selectedPath, draft, validateSyntax);
      if (!res.ok) {
        playSfx("alert");
        setValidationError(res.message);
        onNotify(res.message, "emergency");
        return;
      }
      playSfx("confirm");
      onNotify(
        res.backup_name
          ? `Сохранено (бэкап: ${res.backup_name})`
          : "Конфигурация сохранена",
        "mint",
      );
      await loadFile(selectedPath);
      setSavedNotice({
        path: selectedPath,
        isUnit: fileData?.format === "systemd",
      });
    } catch (err) {
      playSfx("alert");
      onNotify(err instanceof Error ? err.message : "Ошибка сохранения", "emergency");
    } finally {
      setSaving(false);
    }
  };

  const handleRestore = async (backupName: string) => {
    if (!selectedPath) return;
    setSaving(true);
    try {
      const res = await api.restoreConfig(serviceId, selectedPath, backupName);
      if (res.ok) {
        playSfx("confirm");
        onNotify(`Восстановлен бэкап ${backupName}`, "mint");
        await loadFile(selectedPath);
      }
    } catch (err) {
      playSfx("alert");
      onNotify(err instanceof Error ? err.message : "Ошибка восстановления", "emergency");
    } finally {
      setSaving(false);
    }
  };

  if (configFiles.length === 0) {
    return (
      <div className="eu-alert">
        <div className="eu-alert-rail" />
        <div className="eu-alert-body">
          <div className="eu-alert-head">
            <span className="eu-alert-jp">未検出</span>
            <span className="eu-alert-title">КОНФИГУРАЦИОННЫЕ ФАЙЛЫ НЕ НАЙДЕНЫ</span>
          </div>
          <p className="eu-alert-desc">
            Укажите пути к конфигам в настройках сервиса (кнопка EDIT META) или убедитесь, что в unit-файле прописаны
            WorkingDirectory= / EnvironmentFile=.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: File selector + Backups */}
      <div className="flex flex-col gap-3 lg:col-span-4">
        <div className="magi-panel">
          <div className="magi-panel-head">
            <div className="magi-panel-title !text-xs">
              <FileCode2 size={14} />
              <span>DETECTED FILES ({configFiles.length})</span>
            </div>
          </div>
          <div className="flex flex-col">
            {configFiles.map((ref) => {
              const active = ref.path === selectedPath;
              return (
                <button
                  key={ref.path}
                  type="button"
                  data-selected={active}
                  className="magi-service-row !py-2.5"
                  onClick={() => {
                    playSfx("click");
                    setSelectedPath(ref.path);
                  }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono text-xs font-bold text-[var(--eu-ink)]">
                      {ref.label}
                    </span>
                    <span
                      className="eu-badge !px-1.5 !py-0.5 !text-[10px]"
                      data-variant={ref.format === "systemd" ? "blue" : ref.readonly_hint ? "monolith" : "amber"}
                    >
                      {ref.format}
                    </span>
                  </div>
                  <div className="mt-1 truncate font-mono text-[10px] text-[var(--eu-muted)]" title={ref.path}>
                    {ref.path}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Backups list */}
        <div className="magi-panel">
          <div className="magi-panel-head">
            <div className="magi-panel-title !text-xs">
              <History size={14} />
              <span>AUTO-BACKUPS ({fileData?.backups.length ?? 0})</span>
            </div>
          </div>
          <div className="max-h-[220px] overflow-y-auto p-2.5">
            {!fileData || fileData.backups.length === 0 ? (
              <div className="py-4 text-center font-mono text-[11px] text-[var(--eu-muted)]">
                Бэкапы создаются автоматически перед каждым сохранением.
              </div>
            ) : (
              <div className="flex flex-col gap-1.5">
                {fileData.backups.map((b) => (
                  <div
                    key={b.name}
                    className="flex items-center justify-between gap-2 border border-[var(--eu-border-soft)] bg-[var(--eu-bg)] px-2.5 py-1.5 font-mono text-[11px]"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-[var(--eu-ink)]">{b.name}</div>
                      <div className="text-[10px] text-[var(--eu-muted)]">{b.size_bytes} B</div>
                    </div>
                    <button
                      type="button"
                      className="eu-btn !min-h-0 !px-2 !py-1 !text-[10px]"
                      disabled={saving}
                      onClick={() => void handleRestore(b.name)}
                    >
                      <RotateCcw size={11} />
                      RESTORE
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Right: Code editor */}
      <div className="flex flex-col gap-3 lg:col-span-8">
        {fileData?.readonly_hint && (
          <div className="eu-alert">
            <div className="eu-alert-rail" />
            <div className="eu-alert-body">
              <div className="eu-alert-head">
                <span className="eu-alert-jp">注意</span>
                <span className="eu-alert-title">INSTALL.ENV ПЕРЕЗАПИСЫВАЕТСЯ УСТАНОВЩИКОМ</span>
              </div>
              <p className="eu-alert-desc">
                Для своих переопределений рекомендуется редактировать <strong>local.env</strong>, иначе{" "}
                <code>install.sh</code> перезапишет этот файл при обновлении.
              </p>
            </div>
          </div>
        )}

        {validationError && (
          <div className="eu-alert" data-variant="emergency">
            <div className="eu-alert-hazard" />
            <div className="eu-alert-body">
              <div className="eu-alert-head">
                <span className="eu-alert-jp">構文異常</span>
                <span className="eu-alert-title">SYNTAX VALIDATION FAILED</span>
              </div>
              <p className="eu-alert-desc">{validationError}</p>
            </div>
          </div>
        )}

        {savedNotice && (
          <div className="eu-alert" data-variant="nominal">
            <div className="eu-alert-rail" />
            <div className="eu-alert-body flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="eu-alert-head !mb-0">
                  <span className="eu-alert-jp">適用待</span>
                  <span className="eu-alert-title">
                    {savedNotice.isUnit
                      ? "UNIT ИЗМЕНЁН — НУЖЕН DAEMON-RELOAD И RESTART"
                      : "КОНФИГ СОХРАНЁН — ПЕРЕЗАПУСТИТЬ СЕРВИС?"}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="eu-btn"
                data-variant="primary"
                onClick={async () => {
                  await onDaemonReloadAndRestart("restart", savedNotice.isUnit);
                  setSavedNotice(null);
                }}
              >
                <RefreshCw size={13} />
                {savedNotice.isUnit ? "DAEMON-RELOAD & RESTART" : "RESTART SERVICE"}
              </button>
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="eu-field-label">{fileData?.label ?? "SELECT FILE"}</span>
              {dirty && (
                <span className="eu-badge" data-variant="emergency">
                  UNSAVED
                </span>
              )}
            </div>
            <div className="truncate font-mono text-[11px] text-[var(--eu-muted)]">
              {fileData?.path}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="eu-toggle"
              aria-pressed={validateSyntax}
              onClick={() => setValidateSyntax((v) => !v)}
              title="Проверять синтаксис ENV/YAML/JSON/TOML/SYSTEMD перед записью"
            >
              VALIDATE: {validateSyntax ? "ON" : "OFF"}
            </button>

            <button
              type="button"
              className="eu-btn"
              disabled={!selectedPath || loading}
              onClick={() => selectedPath && void loadFile(selectedPath)}
            >
              <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
              RELOAD
            </button>

            <button
              type="button"
              className="eu-btn"
              data-variant="primary"
              disabled={!dirty || saving || loading}
              onClick={() => void handleSave()}
            >
              <Save size={13} />
              {saving ? "SAVING..." : "SAVE + BACKUP"}
            </button>
          </div>
        </div>

        <textarea
          className="magi-code-editor"
          spellCheck={false}
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value);
            if (validationError) setValidationError(null);
          }}
          disabled={loading}
          placeholder="Содержимое конфигурационного файла..."
        />

        {fileData && !fileData.exists && (
          <div className="flex items-center gap-2 font-mono text-xs text-[var(--eu-accent)]">
            <AlertTriangle size={14} />
            Файл пока не существует на диске — будет создан при сохранении.
          </div>
        )}
      </div>
    </div>
  );
}
