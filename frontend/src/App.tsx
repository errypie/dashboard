import { useCallback, useEffect, useState } from "react";
import { EvaShell } from "@/components/evangelion/shell";
import { playSfx, setSfxEnabled } from "@/components/evangelion/sfx";
import type { EvaTheme } from "@/components/evangelion/theme";
import { HeaderBar } from "@/components/HeaderBar";
import { CreateUnitModal } from "@/components/CreateUnitModal";
import { ServiceDetail } from "@/components/ServiceDetail";
import { DiscoverModal, ServiceFormModal } from "@/components/ServiceFormModal";
import { ServiceSidebar } from "@/components/ServiceSidebar";
import { TelemetryOverview } from "@/components/TelemetryOverview";
import { api } from "@/lib/api";
import type {
  DiscoveredUnit,
  HostTelemetry,
  ServiceAction,
  ServiceFormPayload,
  ServiceView,
  UnitCreateResponse,
} from "@/types";

interface ToastItem {
  id: number;
  message: string;
  variant: "amber" | "mint" | "emergency";
}

function loadSavedTheme(): EvaTheme {
  try {
    const raw = localStorage.getItem("eva-dashboard-theme");
    if (raw === "original" || raw === "modern" || raw === "mono") return raw;
  } catch {
    // ignore storage errors
  }
  return "original";
}

export function App() {
  const [theme, setTheme] = useState<EvaTheme>(loadSavedTheme);
  const [sfxOn, setSfxOn] = useState(false);
  const [system, setSystem] = useState<HostTelemetry | null>(null);
  const [services, setServices] = useState<ServiceView[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"ALL" | "ACTIVE" | "FAILED" | "STOPPED">("ALL");
  const [deckCollapsed, setDeckCollapsed] = useState(false);

  const [busyActionKey, setBusyActionKey] = useState<string | null>(null);
  const [reloadingDaemon, setReloadingDaemon] = useState(false);

  const [formOpen, setFormOpen] = useState(false);
  const [createUnitOpen, setCreateUnitOpen] = useState(false);
  const [editingService, setEditingService] = useState<ServiceView | null>(null);
  const [discoverOpen, setDiscoverOpen] = useState(false);
  const [discoverLoading, setDiscoverLoading] = useState(false);
  const [discoveredUnits, setDiscoveredUnits] = useState<DiscoveredUnit[]>([]);
  const [confirmDelete, setConfirmDelete] = useState<ServiceView | null>(null);

  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const notify = useCallback((message: string, variant: "amber" | "mint" | "emergency" = "amber") => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [{ id, message, variant }, ...prev].slice(0, 4));
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [sys, list] = await Promise.all([api.getSystemInfo(), api.listServices()]);
      setSystem(sys);
      setServices(list);
      setSelectedId((prev) => {
        if (prev && list.some((s) => s.id === prev)) return prev;
        return list[0]?.id ?? null;
      });
    } catch {
      // keep existing UI state on transient poll hiccup
    }
  }, []);

  useEffect(() => {
    void refreshAll();
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refreshAll]);

  const handleThemeChange = (next: EvaTheme) => {
    setTheme(next);
    try {
      localStorage.setItem("eva-dashboard-theme", next);
    } catch {
      // ignore
    }
  };

  const handleToggleSfx = () => {
    const next = !sfxOn;
    setSfxOn(next);
    setSfxEnabled(next);
    if (next) playSfx("confirm");
  };

  const handleServiceAction = async (serviceId: string, action: ServiceAction) => {
    const key = `${serviceId}:${action}`;
    setBusyActionKey(key);
    playSfx(action === "stop" ? "cut" : "click");
    try {
      const res = await api.runAction(serviceId, action);
      if (res.ok) {
        playSfx("confirm");
        notify(res.message, action === "stop" ? "amber" : "mint");
      } else {
        playSfx("alert");
        notify(res.message, "emergency");
      }
      await refreshAll();
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "Ошибка выполнения команды", "emergency");
    } finally {
      setBusyActionKey(null);
    }
  };

  const handleDaemonReload = async () => {
    setReloadingDaemon(true);
    try {
      const res = await api.daemonReload();
      if (res.ok) {
        playSfx("confirm");
        notify(res.message, "mint");
      } else {
        playSfx("alert");
        notify(res.message, "emergency");
      }
      await refreshAll();
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "daemon-reload failed", "emergency");
    } finally {
      setReloadingDaemon(false);
    }
  };

  const handleDaemonReloadAndRestart = async (
    serviceId: string,
    action: ServiceAction,
    reloadFirst: boolean,
  ) => {
    if (reloadFirst) {
      await handleDaemonReload();
    }
    await handleServiceAction(serviceId, action);
  };

  const handleOpenDiscover = async () => {
    setDiscoverOpen(true);
    setDiscoverLoading(true);
    try {
      const units = await api.discoverUnits();
      setDiscoveredUnits(units);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Ошибка сканирования юнитов", "emergency");
    } finally {
      setDiscoverLoading(false);
    }
  };

  const handleImportUnit = async (u: DiscoveredUnit) => {
    try {
      const created = await api.createService({
        name: u.suggested_id.toUpperCase(),
        unit: u.unit,
        description: u.description,
        category: "discovered",
        port: u.port,
        web_url: u.port ? `http://127.0.0.1:${u.port}` : null,
        health_url: null,
        working_dir: u.working_dir,
        log_file: null,
        extra_config_files: [],
        tags: ["systemd", "discovered"],
        pinned: false,
      });
      playSfx("confirm");
      notify(`Импортирован юнит ${created.unit}`, "mint");
      setSelectedId(created.id);
      await refreshAll();
      const updated = await api.discoverUnits();
      setDiscoveredUnits(updated);
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "Ошибка импорта юнита", "emergency");
    }
  };

  const handleImportAllDiscovered = async () => {
    try {
      const res = await api.importAllDiscovered();
      playSfx("confirm");
      notify(`Импортировано новых юнитов: ${res.imported_count}`, "mint");
      await refreshAll();
      const updated = await api.discoverUnits();
      setDiscoveredUnits(updated);
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "Ошибка массового импорта", "emergency");
    }
  };

  const handleUnitCreated = async (res: UnitCreateResponse) => {
    notify(res.message, "mint");
    if (res.service) {
      setSelectedId(res.service.id);
    }
    await refreshAll();
  };

  const handleSaveServiceForm = async (payload: ServiceFormPayload) => {
    try {
      if (editingService) {
        await api.updateService(editingService.id, payload);
        playSfx("confirm");
        notify(`Обновлены параметры ${payload.name}`, "mint");
      } else {
        const created = await api.createService(payload);
        playSfx("confirm");
        notify(`Добавлен сервис ${created.name}`, "mint");
        setSelectedId(created.id);
      }
      await refreshAll();
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "Ошибка сохранения сервиса", "emergency");
      throw err;
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDelete) return;
    const target = confirmDelete;
    setConfirmDelete(null);
    try {
      await api.deleteService(target.id);
      playSfx("cut");
      notify(`Сервис ${target.name} убран из дашборда`, "amber");
      await refreshAll();
    } catch (err) {
      playSfx("alert");
      notify(err instanceof Error ? err.message : "Ошибка удаления", "emergency");
    }
  };

  const selectedService = services.find((s) => s.id === selectedId) ?? null;

  return (
    <EvaShell theme={theme}>
      <HeaderBar
        system={system}
        theme={theme}
        onThemeChange={handleThemeChange}
        sfxOn={sfxOn}
        onToggleSfx={handleToggleSfx}
        onOpenDiscover={() => void handleOpenDiscover()}
        onOpenCreateUnit={() => setCreateUnitOpen(true)}
        onDaemonReload={() => void handleDaemonReload()}
        reloadingDaemon={reloadingDaemon}
      />

      <main className="mx-auto flex w-full max-w-[1680px] flex-1 flex-col gap-4 p-4">
        <TelemetryOverview
          system={system}
          services={services}
          collapsed={deckCollapsed}
          onToggleCollapsed={() => setDeckCollapsed((v) => !v)}
        />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-4 xl:col-span-3">
            <ServiceSidebar
              services={services}
              selectedId={selectedId}
              onSelect={setSelectedId}
              search={search}
              onSearchChange={setSearch}
              statusFilter={statusFilter}
              onStatusFilterChange={setStatusFilter}
              onQuickAction={(id, action) => void handleServiceAction(id, action)}
              busyActionKey={busyActionKey}
            />
          </div>

          <div className="lg:col-span-8 xl:col-span-9">
            {selectedService ? (
              <ServiceDetail
                service={selectedService}
                busyActionKey={busyActionKey}
                onAction={handleServiceAction}
                onDaemonReloadAndRestart={handleDaemonReloadAndRestart}
                onEdit={() => {
                  setEditingService(selectedService);
                  setFormOpen(true);
                }}
                onDelete={() => setConfirmDelete(selectedService)}
                onRefresh={refreshAll}
                onNotify={notify}
              />
            ) : (
              <div className="magi-panel p-10 text-center">
                <div className="eu-dialog-jp !text-2xl">待機中</div>
                <h2 className="mt-2 text-xl font-bold tracking-wider">НЕТ ВЫБРАННОГО ЮНИТА</h2>
                <p className="mt-2 font-mono text-xs text-[var(--eu-muted)]">
                  Нажмите <strong>DISCOVER</strong>, чтобы импортировать юниты из{" "}
                  <code>~/.config/systemd/user</code>, или <strong>ADD UNIT</strong> для ручной регистрации.
                </p>
              </div>
            )}
          </div>
        </div>
      </main>

      {/* Modals */}
      <CreateUnitModal
        open={createUnitOpen}
        onClose={() => setCreateUnitOpen(false)}
        onCreated={handleUnitCreated}
        onSwitchToLinkExisting={() => {
          setEditingService(null);
          setFormOpen(true);
        }}
        onNotify={notify}
      />

      <ServiceFormModal
        open={formOpen}
        editing={editingService}
        onClose={() => setFormOpen(false)}
        onSubmit={handleSaveServiceForm}
      />

      <DiscoverModal
        open={discoverOpen}
        loading={discoverLoading}
        units={discoveredUnits}
        onClose={() => setDiscoverOpen(false)}
        onImport={handleImportUnit}
        onImportAll={handleImportAllDiscovered}
        onOpenManualAdd={() => {
          setEditingService(null);
          setFormOpen(true);
        }}
      />

      {/* Delete confirmation dialog */}
      {confirmDelete && (
        <>
          <div className="eu-dialog-backdrop" onClick={() => setConfirmDelete(null)} />
          <div className="eu-dialog" data-variant="emergency" role="alertdialog" aria-modal="true">
            <div className="eu-dialog-hazard" />
            <div className="eu-dialog-inner">
              <span className="eu-dialog-jp">登録解除</span>
              <h2 className="eu-dialog-title">REMOVE {confirmDelete.name}?</h2>
              <p className="eu-dialog-desc">
                Сервис будет убран только из списка дашборда. Код, конфиги и systemd-файл{" "}
                <strong>{confirmDelete.unit}</strong> на диске останутся нетронутыми.
              </p>
              <div className="eu-dialog-actions">
                <button type="button" className="eu-btn" onClick={() => setConfirmDelete(null)}>
                  CANCEL
                </button>
                <button
                  type="button"
                  className="eu-btn"
                  data-variant="emergency"
                  onClick={() => void handleConfirmDelete()}
                >
                  REMOVE FROM DASHBOARD
                </button>
              </div>
            </div>
          </div>
        </>
      )}

      {/* NERV Toast Stack */}
      {toasts.length > 0 && (
        <div className="eu-toast-stack fixed right-4 bottom-4 z-[110] w-[min(420px,calc(100vw-32px))]">
          {toasts.map((t) => (
            <div key={t.id} className="eu-toast" data-variant={t.variant}>
              <span className="eu-toast-jp">
                {t.variant === "emergency" ? "警告" : t.variant === "mint" ? "完了" : "通知"}
              </span>
              <span className="eu-toast-msg">{t.message}</span>
              <button
                type="button"
                className="eu-toast-x"
                onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
    </EvaShell>
  );
}

export default App;
