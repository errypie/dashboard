import { useState } from "react";
import { GitBranch, GitCommitHorizontal, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { playSfx } from "@/components/evangelion/sfx";
import type { GitStatus, GitUpdateResult } from "@/types";

interface GitPanelProps {
  serviceId: string;
  git: GitStatus;
  onUpdated: () => Promise<void>;
  onNotify: (msg: string, variant?: "amber" | "mint" | "emergency") => void;
}

export function GitPanel({ serviceId, git, onUpdated, onNotify }: GitPanelProps) {
  const [installDeps, setInstallDeps] = useState(false);
  const [restartAfter, setRestartAfter] = useState(true);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<GitUpdateResult | null>(null);

  if (!git.available) {
    return (
      <div className="eu-alert">
        <div className="eu-alert-rail" />
        <div className="eu-alert-body">
          <div className="eu-alert-head">
            <span className="eu-alert-jp">未接続</span>
            <span className="eu-alert-title">GIT-РЕПОЗИТОРИЙ НЕ ОБНАРУЖЕН</span>
          </div>
          <p className="eu-alert-desc">
            В каталоге WorkingDirectory не найдена папка <code>.git</code>. Укажите рабочий каталог в EDIT META, чтобы
            видеть ветку, коммит и обновлять сервис одной кнопкой.
          </p>
        </div>
      </div>
    );
  }

  const handlePull = async () => {
    setRunning(true);
    playSfx("select");
    try {
      const res = await api.gitUpdate(serviceId, installDeps, restartAfter);
      setResult(res);
      if (res.ok) {
        playSfx("confirm");
        onNotify("Git-обновление выполнено успешно", "mint");
      } else {
        playSfx("alert");
        onNotify("Ошибка при обновлении Git — проверьте вывод", "emergency");
      }
      await onUpdated();
    } catch (err) {
      playSfx("alert");
      onNotify(err instanceof Error ? err.message : "Ошибка Git update", "emergency");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="eu-life-box">
          <div className="eu-field-label flex items-center gap-1.5">
            <GitBranch size={13} /> BRANCH
          </div>
          <div className="mt-2 font-mono text-lg font-bold text-[var(--eu-ink)]">
            {git.branch ?? "—"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[var(--eu-muted)]">
            {git.behind > 0 ? `Доступно обновлений: ↓${git.behind}` : "Актуальная ветка"}
          </div>
        </div>

        <div className="eu-life-box">
          <div className="eu-field-label flex items-center gap-1.5">
            <GitCommitHorizontal size={13} /> HEAD COMMIT
          </div>
          <div className="mt-2 font-mono text-lg font-bold text-[var(--eu-accent)]">
            {git.commit ?? "—"}
          </div>
          <div className="mt-1 truncate font-mono text-[11px] text-[var(--eu-muted)]" title={git.commit_message ?? ""}>
            {git.commit_message ?? "No commit message"}
          </div>
        </div>

        <div className="eu-life-box">
          <div className="eu-field-label">WORKING TREE</div>
          <div className="mt-2 flex items-center gap-2">
            <span className="eu-badge" data-variant={git.dirty ? "emergency" : "mint"}>
              {git.dirty ? `DIRTY (${git.changed_files} FILES)` : "CLEAN"}
            </span>
          </div>
          <div className="mt-2 truncate font-mono text-[11px] text-[var(--eu-muted)]" title={git.remote_url ?? ""}>
            {git.remote_url ?? git.repo_path}
          </div>
        </div>
      </div>

      <div className="eu-life-box flex flex-col gap-3">
        <div className="eu-field-label">UPDATE SEQUENCE // 更新手順</div>
        <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
          <label className="eu-check-row">
            <input
              type="checkbox"
              checked={installDeps}
              onChange={(e) => setInstallDeps(e.target.checked)}
              className="accent-[var(--eu-accent)]"
            />
            <span className="eu-check-label">Обновить Python-зависимости (.venv pip install)</span>
            <span className="eu-check-jp">依存</span>
          </label>

          <label className="eu-check-row">
            <input
              type="checkbox"
              checked={restartAfter}
              onChange={(e) => setRestartAfter(e.target.checked)}
              className="accent-[var(--eu-accent)]"
            />
            <span className="eu-check-label">Перезапустить systemd-сервис после git pull</span>
            <span className="eu-check-jp">再起動</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            className="eu-btn"
            data-variant="primary"
            disabled={running}
            onClick={() => void handlePull()}
          >
            <RefreshCw size={14} className={running ? "animate-spin" : ""} />
            {running ? "UPDATING..." : "GIT PULL & UPDATE"}
          </button>
          <span className="eu-inline-meta">
            Выполнит <strong>git pull --ff-only</strong> в {git.repo_path}
          </span>
        </div>
      </div>

      {result && (
        <div className="magi-panel">
          <div className="magi-panel-head">
            <span className="magi-panel-title !text-xs">EXECUTION OUTPUT</span>
            <span className="eu-badge" data-variant={result.ok ? "mint" : "red-plate"}>
              {result.ok ? "SUCCESS" : "FAILED"}
            </span>
          </div>
          <pre className="max-h-[260px] overflow-auto bg-[var(--eu-bg)] p-3 font-mono text-xs whitespace-pre-wrap text-[var(--eu-ink)]">
            {result.output}
          </pre>
        </div>
      )}
    </div>
  );
}
