# MAGI // Local Service Command Dashboard

Дашборд для локальных сервисов (`systemd --user`) в стиле **Evangelion UI (`ff.bio/ui/evangelion`)**.

- **Backend:** Python (FastAPI + uvicorn + psutil + httpx + PyYAML)
- **Frontend:** React 19 + TypeScript + Vite + Tailwind CSS + **EVA-UI** (`https://www.ff.bio/r/eva-all.json`)
- **Темы:** `ORIGINAL` (классический NERV), `MODERN`, `MONO`
- **Режимы работы:**
  - `auto` (по умолчанию): на Linux использует реальный `systemd --user` / `journalctl --user`, на macOS — встроенный интерактивный **mock-режим** с пресетами `meetbot`, `gigaserve`, `mail-tools`, `truetrack`, `report-writer`.
  - `--mode systemd` / `--mode mock` — явное переключение.

## Быстрый старт (разработка / просмотр на macOS и Linux)

### 1. Запуск в одном процессе (FastAPI отдаёт собранный UI)
```bash
.venv/bin/python -m dashboard --port 8790
# открыть http://127.0.0.1:8790
```

### 2. Режим разработки фронтенда (HMR)
```bash
# Терминал 1 — Python API
.venv/bin/python -m dashboard --port 8790

# Терминал 2 — Vite dev server (проксирует /api -> 127.0.0.1:8790)
cd frontend && npm run dev
```

### 3. Сборка UI в `web/` (для разработки)
```bash
cd frontend && npm ci && npm run build
```
> Собранный бандл `web/` заранее коммитится в репозиторий, поэтому на Linux при `./install.sh` и `./install.sh --update` вызов `npm` не требуется (принудительная пересборка — `./install.sh --rebuild-web`).
> Все зависимости в `frontend/package.json` закреплены точно и собраны с `--before=2026-11-19` без уязвимостей (`npm audit`: 0 vulnerabilities), чтобы проходить корпоративный WAF.

## Установка на Linux как `systemd --user` сервис

```bash
chmod +x install.sh
./install.sh --port 8790
```

## Тесты бэкенда
```bash
.venv/bin/pytest -v
```
