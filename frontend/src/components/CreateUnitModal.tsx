import { useEffect, useState } from "react";
import { FilePlus2, Terminal, X } from "lucide-react";
import { api } from "@/lib/api";
import { playSfx } from "@/components/evangelion/sfx";
import type { RestartPolicy, UnitCreatePayload, UnitCreateResponse, UnitPreviewResponse } from "@/types";

interface CreateUnitModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (res: UnitCreateResponse) => Promise<void>;
  onSwitchToLinkExisting: () => void;
  onNotify: (msg: string, variant?: "amber" | "mint" | "emergency") => void;
}

type TemplateId = "python-module" | "uvicorn" | "node" | "custom";

export function CreateUnitModal({
  open,
  onClose,
  onCreated,
  onSwitchToLinkExisting,
  onNotify,
}: CreateUnitModalProps) {
  const [template, setTemplate] = useState<TemplateId>("python-module");
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const [unitTouched, setUnitTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("service");
  const [workingDir, setWorkingDir] = useState("");
  const [execStart, setExecStart] = useState("");
  const [execTouched, setExecTouched] = useState(false);
  const [port, setPort] = useState("8770");
  const [healthUrl, setHealthUrl] = useState("");
  const [envFilePath, setEnvFilePath] = useState("");
  const [envFileContent, setEnvFileContent] = useState('# Свои переменные окружения: ИМЯ="значение"\n');
  const [restartPolicy, setRestartPolicy] = useState<RestartPolicy>("on-failure");
  const [restartSec, setRestartSec] = useState(5);
  const [enableAfter, setEnableAfter] = useState(true);
  const [startAfter, setStartAfter] = useState(true);
  const [overwrite, setOverwrite] = useState(false);

  const [preview, setPreview] = useState<UnitPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Reset form when opening
  useEffect(() => {
    if (!open) return;
    setTemplate("python-module");
    setName("");
    setUnit("");
    setUnitTouched(false);
    setDescription("");
    setCategory("service");
    setWorkingDir("");
    setExecStart("");
    setExecTouched(false);
    setPort("8770");
    setHealthUrl("");
    setEnvFilePath("");
    setEnvFileContent('# Свои переменные окружения: ИМЯ="значение"\n');
    setRestartPolicy("on-failure");
    setRestartSec(5);
    setEnableAfter(true);
    setStartAfter(true);
    setOverwrite(false);
    setPreview(null);
    setPreviewError(null);
  }, [open]);

  // Auto-derive unit name from display name unless edited manually
  useEffect(() => {
    if (!unitTouched && name.trim()) {
      const slug = name
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9._-]+/g, "-")
        .replace(/^-+|-+$/g, "");
      if (slug) setUnit(`${slug}.service`);
    }
  }, [name, unitTouched]);

  // Auto-derive ExecStart from template + workingDir + unit + port unless edited manually
  useEffect(() => {
    if (execTouched) return;
    const wd = workingDir.trim() || "/home/work/user/my-app";
    const mod = (unit.replace(/\.service$/, "") || name.trim() || "app")
      .toLowerCase()
      .replace(/[^a-z0-9_]+/g, "_");
    const p = port.trim();
    if (template === "python-module") {
      setExecStart(`"${wd}/.venv/bin/python" -m ${mod}${p ? ` --port ${p}` : ""}`);
    } else if (template === "uvicorn") {
      setExecStart(`"${wd}/.venv/bin/uvicorn" ${mod}.app:app --host 127.0.0.1${p ? ` --port ${p}` : " --port 8000"}`);
    } else if (template === "node") {
      setExecStart(`/usr/bin/env npm run start`);
    }
  }, [template, workingDir, unit, name, port, execTouched]);

  const buildPayload = (): UnitCreatePayload => {
    const parsedPort = port.trim() ? Number(port.trim()) : null;
    const validPort = parsedPort && Number.isFinite(parsedPort) ? parsedPort : null;
    return {
      name: name.trim() || unit.replace(/\.service$/, "").toUpperCase() || "SERVICE",
      unit: unit.trim(),
      description: description.trim(),
      category: category.trim() || "service",
      working_dir: workingDir.trim(),
      exec_start: execStart.trim(),
      port: validPort,
      web_url: validPort ? `http://127.0.0.1:${validPort}` : null,
      health_url: healthUrl.trim() || null,
      env_file_path: envFilePath.trim() || null,
      env_file_content: envFileContent,
      enable_file_logging: true,
      environment: { PYTHONUNBUFFERED: "1" },
      restart_policy: restartPolicy,
      restart_sec: restartSec,
      no_new_privileges: true,
      umask: "0077",
      tags: ["systemd", "ui-created"],
      pinned: false,
      enable_after: enableAfter,
      start_after: startAfter,
      overwrite,
    };
  };

  // Debounced live preview of generated .service unit
  useEffect(() => {
    if (!open || !unit.trim() || !workingDir.trim() || !execStart.trim()) {
      setPreview(null);
      setPreviewError(null);
      return;
    }
    const timer = window.setTimeout(() => {
      api
        .previewUnit(buildPayload())
        .then((res) => {
          setPreview(res);
          setPreviewError(null);
        })
        .catch((err) => {
          setPreview(null);
          setPreviewError(err instanceof Error ? err.message : "Invalid unit config");
        });
    }, 220);
    return () => window.clearTimeout(timer);
  }, [
    open,
    name,
    unit,
    description,
    workingDir,
    execStart,
    port,
    envFilePath,
    envFileContent,
    restartPolicy,
    restartSec,
  ]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!unit.trim() || !workingDir.trim() || !execStart.trim()) return;
    setSubmitting(true);
    playSfx("select");
    try {
      const res = await api.createUnit(buildPayload());
      playSfx("confirm");
      await onCreated(res);
      onClose();
    } catch (err) {
      playSfx("alert");
      onNotify(err instanceof Error ? err.message : "Не удалось создать systemd-юнит", "emergency");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <div className="eu-dialog-backdrop" onClick={onClose} />
      <div className="eu-dialog !w-[min(960px,calc(100vw-24px))]" role="dialog" aria-modal="true">
        <div className="eu-dialog-inner max-h-[90dvh] overflow-y-auto">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="eu-dialog-jp !mb-1 !text-lg">新規生成</div>
              <h2 className="eu-dialog-title !mb-0 flex items-center gap-2">
                <FilePlus2 size={18} />
                CREATE SYSTEMD --USER UNIT
              </h2>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="eu-btn !min-h-0 !px-3 !py-1.5 !text-xs"
                onClick={() => {
                  onClose();
                  onSwitchToLinkExisting();
                }}
              >
                LINK EXISTING UNIT INSTEAD
              </button>
              <button type="button" className="eu-toast-x" onClick={onClose}>
                <X size={16} />
              </button>
            </div>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Left form column */}
            <div className="flex flex-col gap-3 lg:col-span-7">
              <div>
                <div className="eu-field-label mb-1.5">EXEC TEMPLATE // テンプレート</div>
                <div className="eu-seg w-full" role="radiogroup">
                  {(
                    [
                      { id: "python-module", label: "PYTHON -M" },
                      { id: "uvicorn", label: "UVICORN" },
                      { id: "node", label: "NODE / NPM" },
                      { id: "custom", label: "CUSTOM" },
                    ] as const
                  ).map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      role="radio"
                      aria-checked={template === tpl.id}
                      data-selected={template === tpl.id ? "" : undefined}
                      className="eu-seg-item flex-1"
                      onClick={() => {
                        setTemplate(tpl.id);
                        setExecTouched(false);
                      }}
                    >
                      {tpl.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="eu-field">
                  <span className="eu-field-label">DISPLAY NAME *</span>
                  <input
                    className="eu-input"
                    required
                    placeholder="TRUETRACK"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>

                <label className="eu-field">
                  <span className="eu-field-label">UNIT FILENAME *</span>
                  <input
                    className="eu-input"
                    required
                    placeholder="truetrack.service"
                    value={unit}
                    onChange={(e) => {
                      setUnitTouched(true);
                      setUnit(e.target.value);
                    }}
                  />
                </label>
              </div>

              <label className="eu-field">
                <span className="eu-field-label">DESCRIPTION</span>
                <input
                  className="eu-input"
                  placeholder="truetrack — аналитика Jira / SberTrack"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </label>

              <label className="eu-field">
                <span className="eu-field-label">WORKING DIRECTORY *</span>
                <input
                  className="eu-input"
                  required
                  placeholder="/home/work/user/truetrack"
                  value={workingDir}
                  onChange={(e) => setWorkingDir(e.target.value)}
                />
              </label>

              <label className="eu-field">
                <span className="eu-field-label">EXEC START COMMAND *</span>
                <input
                  className="eu-input"
                  required
                  placeholder='"/home/work/user/truetrack/.venv/bin/python" -m truetrack --port 8770'
                  value={execStart}
                  onChange={(e) => {
                    setExecTouched(true);
                    setExecStart(e.target.value);
                  }}
                />
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="eu-field">
                  <span className="eu-field-label">PORT</span>
                  <input
                    className="eu-input"
                    type="number"
                    placeholder="8770"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                  />
                </label>

                <label className="eu-field">
                  <span className="eu-field-label">RESTART POLICY</span>
                  <select
                    className="eu-select-trigger !py-2 !text-xs"
                    value={restartPolicy}
                    onChange={(e) => setRestartPolicy(e.target.value as RestartPolicy)}
                  >
                    <option value="on-failure">on-failure</option>
                    <option value="always">always</option>
                    <option value="on-abnormal">on-abnormal</option>
                    <option value="no">no</option>
                  </select>
                </label>

                <label className="eu-field">
                  <span className="eu-field-label">RESTART SEC</span>
                  <input
                    className="eu-input"
                    type="number"
                    min={0}
                    max={300}
                    value={restartSec}
                    onChange={(e) => setRestartSec(Number(e.target.value) || 0)}
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="eu-field">
                  <span className="eu-field-label">LOCAL.ENV PATH (OPTIONAL — AUTO)</span>
                  <input
                    className="eu-input"
                    placeholder="Авто: <parent>/<unit>-config/local.env"
                    value={envFilePath}
                    onChange={(e) => setEnvFilePath(e.target.value)}
                  />
                </label>
                <label className="eu-field">
                  <span className="eu-field-label">HEALTHCHECK URL (OPTIONAL)</span>
                  <input
                    className="eu-input"
                    placeholder="http://127.0.0.1:8770/health"
                    value={healthUrl}
                    onChange={(e) => setHealthUrl(e.target.value)}
                  />
                </label>
              </div>

              <label className="eu-field">
                <span className="eu-field-label">INITIAL LOCAL.ENV CONTENT</span>
                <textarea
                  className="eu-textarea min-h-[82px]"
                  spellCheck={false}
                  value={envFileContent}
                  onChange={(e) => setEnvFileContent(e.target.value)}
                />
              </label>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <label className="eu-check-row">
                  <input
                    type="checkbox"
                    checked={enableAfter}
                    onChange={(e) => setEnableAfter(e.target.checked)}
                    className="accent-[var(--eu-accent)]"
                  />
                  <span className="eu-check-label">systemctl --user enable</span>
                  <span className="eu-check-jp">自動</span>
                </label>
                <label className="eu-check-row">
                  <input
                    type="checkbox"
                    checked={startAfter}
                    onChange={(e) => setStartAfter(e.target.checked)}
                    className="accent-[var(--eu-accent)]"
                  />
                  <span className="eu-check-label">systemctl --user start</span>
                  <span className="eu-check-jp">起動</span>
                </label>
              </div>
            </div>

            {/* Right live unit preview column */}
            <div className="flex flex-col gap-3 lg:col-span-5">
              <div className="magi-panel flex flex-1 flex-col">
                <div className="magi-panel-head">
                  <div className="magi-panel-title !text-xs">
                    <Terminal size={13} />
                    <span>GENERATED UNIT PREVIEW</span>
                  </div>
                  {preview?.exists && (
                    <span className="eu-badge" data-variant="emergency">
                      FILE EXISTS
                    </span>
                  )}
                </div>
                <div className="flex-1 p-3">
                  {previewError ? (
                    <div className="font-mono text-xs text-[var(--eu-alert)]">{previewError}</div>
                  ) : preview ? (
                    <>
                      <div className="mb-2 break-all font-mono text-[10px] text-[var(--eu-muted)]">
                        TARGET: <strong>{preview.unit_path}</strong>
                        {preview.env_file_path && (
                          <>
                            <br />
                            ENV: <strong>{preview.env_file_path}</strong>
                          </>
                        )}
                      </div>
                      <pre className="max-h-[380px] overflow-auto border border-[var(--eu-border-soft)] bg-[var(--eu-bg)] p-3 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap text-[var(--eu-ink)]">
                        {preview.unit_content}
                      </pre>
                    </>
                  ) : (
                    <div className="py-12 text-center font-mono text-xs text-[var(--eu-muted)]">
                      Заполните имя юнита, рабочий каталог и ExecStart — здесь появится готовый файл{" "}
                      <code>.service</code>.
                    </div>
                  )}
                </div>
              </div>

              {preview?.exists && (
                <label className="eu-check-row !border-[var(--eu-alert)]">
                  <input
                    type="checkbox"
                    checked={overwrite}
                    onChange={(e) => setOverwrite(e.target.checked)}
                    className="accent-[var(--eu-alert)]"
                  />
                  <span className="eu-check-label eu-txt-alert">
                    Перезаписать существующий файл {preview.unit}
                  </span>
                  <span className="eu-check-jp">上書</span>
                </label>
              )}

              <div className="eu-dialog-actions pt-1">
                <button type="button" className="eu-btn" onClick={onClose}>
                  CANCEL
                </button>
                <button
                  type="submit"
                  className="eu-btn"
                  data-variant="primary"
                  disabled={submitting || !preview || (preview.exists && !overwrite)}
                >
                  {submitting ? "DEPLOYING..." : "CREATE & DEPLOY UNIT"}
                </button>
              </div>
            </div>
          </form>
        </div>
      </div>
    </>
  );
}
