import { useEffect, useState } from "react";
import { Plus, Radio, X } from "lucide-react";
import type { DiscoveredUnit, ServiceFormPayload, ServiceView } from "@/types";

interface ServiceFormModalProps {
  open: boolean;
  editing: ServiceView | null;
  onClose: () => void;
  onSubmit: (payload: ServiceFormPayload) => Promise<void>;
}

export function ServiceFormModal({ open, editing, onClose, onSubmit }: ServiceFormModalProps) {
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("service");
  const [port, setPort] = useState("");
  const [webUrl, setWebUrl] = useState("");
  const [healthUrl, setHealthUrl] = useState("");
  const [workingDir, setWorkingDir] = useState("");
  const [logFile, setLogFile] = useState("");
  const [extraConfigs, setExtraConfigs] = useState("");
  const [tags, setTags] = useState("");
  const [pinned, setPinned] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (editing) {
      setName(editing.name);
      setUnit(editing.unit);
      setDescription(editing.description);
      setCategory(editing.category);
      setPort(editing.port ? String(editing.port) : "");
      setWebUrl(editing.web_url ?? "");
      setHealthUrl(editing.health_url ?? "");
      setWorkingDir(editing.working_dir ?? "");
      setLogFile(editing.log_file ?? "");
      setExtraConfigs("");
      setTags(editing.tags.join(", "));
      setPinned(editing.pinned);
    } else {
      setName("");
      setUnit("");
      setDescription("");
      setCategory("service");
      setPort("");
      setWebUrl("");
      setHealthUrl("");
      setWorkingDir("");
      setLogFile("");
      setExtraConfigs("");
      setTags("systemd");
      setPinned(false);
    }
  }, [open, editing]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !unit.trim()) return;
    setSubmitting(true);
    try {
      const parsedPort = port.trim() ? Number(port.trim()) : null;
      await onSubmit({
        name: name.trim(),
        unit: unit.trim(),
        description: description.trim(),
        category: category.trim() || "service",
        port: Number.isFinite(parsedPort) ? parsedPort : null,
        web_url: webUrl.trim() || null,
        health_url: healthUrl.trim() || null,
        working_dir: workingDir.trim() || null,
        log_file: logFile.trim() || null,
        extra_config_files: extraConfigs
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        tags: tags
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        pinned,
      });
      onClose();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <div className="eu-dialog-backdrop" onClick={onClose} />
      <div className="eu-dialog !w-[min(620px,calc(100vw-24px))]" role="dialog" aria-modal="true">
        <div className="eu-dialog-inner max-h-[88dvh] overflow-y-auto">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <div className="eu-dialog-jp !mb-1 !text-lg">{editing ? "設定変更" : "新規登録"}</div>
              <h2 className="eu-dialog-title !mb-0">
                {editing ? `EDIT UNIT // ${editing.name}` : "REGISTER SYSTEMD SERVICE"}
              </h2>
            </div>
            <button type="button" className="eu-toast-x" onClick={onClose}>
              <X size={16} />
            </button>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-col gap-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="eu-field">
                <span className="eu-field-label">DISPLAY NAME *</span>
                <input
                  className="eu-input"
                  required
                  placeholder="MEETBOT"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>

              <label className="eu-field">
                <span className="eu-field-label">SYSTEMD UNIT *</span>
                <input
                  className="eu-input"
                  required
                  placeholder="meetbot.service"
                  value={unit}
                  onChange={(e) => setUnit(e.target.value)}
                />
              </label>
            </div>

            <label className="eu-field">
              <span className="eu-field-label">DESCRIPTION</span>
              <input
                className="eu-input"
                placeholder="Ассистент встреч / локальный прокси..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="eu-field">
                <span className="eu-field-label">CATEGORY</span>
                <input
                  className="eu-input"
                  placeholder="assistant / proxy"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                />
              </label>
              <label className="eu-field">
                <span className="eu-field-label">PORT</span>
                <input
                  className="eu-input"
                  type="number"
                  placeholder="8780"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                />
              </label>
              <label className="eu-field">
                <span className="eu-field-label">TAGS (COMMA)</span>
                <input
                  className="eu-input"
                  placeholder="systemd, python"
                  value={tags}
                  onChange={(e) => setTags(e.target.value)}
                />
              </label>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="eu-field">
                <span className="eu-field-label">WEB UI URL</span>
                <input
                  className="eu-input"
                  placeholder="http://127.0.0.1:8780"
                  value={webUrl}
                  onChange={(e) => setWebUrl(e.target.value)}
                />
              </label>
              <label className="eu-field">
                <span className="eu-field-label">HEALTHCHECK URL</span>
                <input
                  className="eu-input"
                  placeholder="http://127.0.0.1:8780/health"
                  value={healthUrl}
                  onChange={(e) => setHealthUrl(e.target.value)}
                />
              </label>
            </div>

            <label className="eu-field">
              <span className="eu-field-label">WORKING DIRECTORY (OPTIONAL — AUTO FROM UNIT)</span>
              <input
                className="eu-input"
                placeholder="/home/work/user/meetbot"
                value={workingDir}
                onChange={(e) => setWorkingDir(e.target.value)}
              />
            </label>

            <label className="eu-field">
              <span className="eu-field-label">LOG FILE PATH (OPTIONAL — BYPASSES JOURNALCTL)</span>
              <input
                className="eu-input"
                placeholder="~/.local/state/eva-logs/meetbot.log"
                value={logFile}
                onChange={(e) => setLogFile(e.target.value)}
              />
            </label>

            <label className="eu-field">
              <span className="eu-field-label">EXTRA CONFIG FILES (ONE ABSOLUTE PATH PER LINE)</span>
              <textarea
                className="eu-textarea min-h-[76px]"
                placeholder="/home/work/user/config/local.env"
                value={extraConfigs}
                onChange={(e) => setExtraConfigs(e.target.value)}
              />
            </label>

            <label className="eu-check-row">
              <input
                type="checkbox"
                checked={pinned}
                onChange={(e) => setPinned(e.target.checked)}
                className="accent-[var(--eu-accent)]"
              />
              <span className="eu-check-label">Закрепить сервис наверху списка (PINNED)</span>
              <span className="eu-check-jp">固定</span>
            </label>

            <div className="eu-dialog-actions pt-2">
              <button type="button" className="eu-btn" onClick={onClose}>
                CANCEL
              </button>
              <button type="submit" className="eu-btn" data-variant="primary" disabled={submitting}>
                {submitting ? "SAVING..." : editing ? "SAVE CHANGES" : "REGISTER UNIT"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </>
  );
}

interface DiscoverModalProps {
  open: boolean;
  loading: boolean;
  units: DiscoveredUnit[];
  onClose: () => void;
  onImport: (unit: DiscoveredUnit) => Promise<void>;
  onImportAll: () => Promise<void>;
  onOpenManualAdd: () => void;
}

export function DiscoverModal({
  open,
  loading,
  units,
  onClose,
  onImport,
  onImportAll,
  onOpenManualAdd,
}: DiscoverModalProps) {
  const [importing, setImporting] = useState<string | null>(null);
  const [importingAll, setImportingAll] = useState(false);

  if (!open) return null;

  const unregisteredCount = units.filter((u) => !u.already_registered).length;

  return (
    <>
      <div className="eu-dialog-backdrop" onClick={onClose} />
      <div className="eu-dialog !w-[min(680px,calc(100vw-24px))]" role="dialog" aria-modal="true">
        <div className="eu-dialog-inner max-h-[85dvh] overflow-y-auto">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <div className="eu-dialog-jp !mb-1 !text-lg">自動検出</div>
              <h2 className="eu-dialog-title !mb-0 flex items-center gap-2">
                <Radio size={18} />
                DISCOVERED SYSTEMD --USER UNITS
              </h2>
            </div>
            <button type="button" className="eu-toast-x" onClick={onClose}>
              <X size={16} />
            </button>
          </div>
          <p className="eu-dialog-desc !mb-4">
            Просканирован каталог пользовательских юнитов. Параметры порта, рабочей папки и EnvironmentFile подхватываются автоматически.
          </p>

          {loading ? (
            <div className="py-10 text-center font-mono text-xs text-[var(--eu-muted)]">
              SCANNING SYSTEMD --USER DIRECTORY...
            </div>
          ) : units.length === 0 ? (
            <div className="py-10 text-center font-mono text-xs text-[var(--eu-muted)]">
              Файлы *.service не найдены.
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {units.map((u) => (
                <div
                  key={u.unit}
                  className="flex flex-wrap items-center justify-between gap-3 border border-[var(--eu-border-soft)] bg-[var(--eu-bg)] p-3"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-bold text-[var(--eu-ink)]">{u.unit}</span>
                      <span
                        className="eu-badge !px-1.5 !py-0.5 !text-[10px]"
                        data-variant={u.active_state === "active" ? "mint" : u.active_state === "failed" ? "red-plate" : "monolith"}
                      >
                        {u.active_state}
                      </span>
                      {u.port && <span className="eu-badge !px-1.5 !py-0.5 !text-[10px]">:{u.port}</span>}
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-[var(--eu-muted)]">
                      {u.description || u.unit_path}
                    </div>
                    {u.working_dir && (
                      <div className="truncate font-mono text-[10px] text-[var(--eu-muted)]">
                        DIR: {u.working_dir}
                      </div>
                    )}
                  </div>

                  {u.already_registered ? (
                    <span className="eu-badge" data-variant="mint">
                      REGISTERED
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="eu-btn"
                      data-variant="primary"
                      disabled={importing === u.unit || importingAll}
                      onClick={async () => {
                        setImporting(u.unit);
                        try {
                          await onImport(u);
                        } finally {
                          setImporting(null);
                        }
                      }}
                    >
                      <Plus size={13} />
                      {importing === u.unit ? "ADDING..." : "IMPORT"}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          <div className="eu-dialog-actions mt-4 flex-wrap !justify-between">
            <button
              type="button"
              className="eu-btn"
              onClick={() => {
                onClose();
                onOpenManualAdd();
              }}
            >
              LINK MANUALLY
            </button>
            <div className="flex items-center gap-2">
              {unregisteredCount > 0 && (
                <button
                  type="button"
                  className="eu-btn"
                  data-variant="primary"
                  disabled={importingAll}
                  onClick={async () => {
                    setImportingAll(true);
                    try {
                      await onImportAll();
                    } finally {
                      setImportingAll(false);
                    }
                  }}
                >
                  <Plus size={13} />
                  {importingAll ? "IMPORTING..." : `IMPORT ALL NEW (${unregisteredCount})`}
                </button>
              )}
              <button type="button" className="eu-btn" onClick={onClose}>
                CLOSE
              </button>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
