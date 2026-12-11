#!/usr/bin/env bash
# Установка MAGI Dashboard на Linux без root: сервис работает как systemd --user.
# По образцу install.sh из github.com/errypie/meetbot.
set -Eeuo pipefail

trap 'status=$?; printf "Ошибка: install.sh, строка %s, код %s\n" "$LINENO" "$status" >&2' ERR

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_DIR/systemd/user"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/eva-logs"
DEFAULT_PORT=8790
DEFAULT_GIT_BASE="https://github.com/errypie"

usage() {
    cat <<'EOF'
Использование: ./install.sh [параметры]

  --git-base URL    адрес группы или репозитория dashboard (по умолчанию https://github.com/errypie)
  --root DIR        куда ставить (по умолчанию рядом с dashboard или /home/work/<пользователь>)
  --port PORT       порт веб-интерфейса и API (по умолчанию 8790)
  --pip-index URL   внутреннее зеркало пакетов pip
  --update          обновить репозиторий и зависимости Python (фронт берётся готовый из web/)
  --rebuild-web     принудительно пересобрать фронтенд из frontend/ (требует npm)
  --uninstall       остановить и удалить systemd-сервис, код и конфиги остаются
  -h, --help        эта справка
EOF
}

say() { printf '\n==> %s\n' "$*"; }
warn() { printf 'Внимание: %s\n' "$*" >&2; }
die() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }

default_root() {
    local work_dir=${1:-/home/work}
    local raw short home_base cand
    raw=$(id -un)
    home_base=$(basename "${HOME%/}")
    short=${raw##*\\}
    short=${short%%@*}

    case "${HOME%/}" in
        "$work_dir"/*)
            if [ -d "$HOME" ] && [ -w "$HOME" ]; then
                printf '%s' "${HOME%/}"
                return 0
            fi ;;
    esac

    for cand in "$raw" "$home_base" "$short"; do
        [ -n "$cand" ] || continue
        if [ -d "$work_dir/$cand" ] && [ -w "$work_dir/$cand" ]; then
            printf '%s' "$work_dir/$cand"
            return 0
        fi
    done

    printf '%s' "$HOME/eva-dashboard-app"
}

unit_quote() {
    local s=$1
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    s=${s//%/%%}
    s=${s//\$/\$\$}
    printf '"%s"' "$s"
}

env_line() {
    local s=$2
    s=${s//\\/\\\\}
    s=${s//\"/\\\"}
    printf '%s="%s"\n' "$1" "$s"
}

check_systemd() {
    command -v systemctl >/dev/null || die "нужен Linux с systemd"
    export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    systemctl --user show-environment >/dev/null 2>&1 ||
        die "systemd --user недоступен. Запустите скрипт в обычной сессии пользователя"
}

make_venv() {
    local venv=$1
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || die "нужен python3 версии 3.9 или новее"
    [ -x "$venv/bin/python" ] && return
    say "Создаю окружение Python"
    python3 -m venv "$venv" >/dev/null 2>&1 && return
    rm -rf "$venv"
    python3 -m pip install --user virtualenv && python3 -m virtualenv "$venv" ||
        die "не удалось создать окружение Python"
}

write_env() {
    mkdir -p "$ENV_DIR"
    chmod 700 "$ENV_DIR"
    local name value bypass
    (
        umask 077
        {
            echo "# Создаётся install.sh. Свои значения пишите в local.env."
            env_line PATH "$PATH"
            for name in HTTP_PROXY HTTPS_PROXY http_proxy https_proxy NODE_EXTRA_CA_CERTS SSL_CERT_FILE REQUESTS_CA_BUNDLE; do
                value=${!name:-}
                [ -z "$value" ] || env_line "$name" "$value"
            done
            bypass=${NO_PROXY:-${no_proxy:-}}
            case ",$bypass," in *,127.0.0.1,*) ;; *) bypass="${bypass:+$bypass,}127.0.0.1" ;; esac
            case ",$bypass," in *,localhost,*) ;; *) bypass="${bypass:+$bypass,}localhost" ;; esac
            env_line NO_PROXY "$bypass"
            env_line no_proxy "$bypass"
        } > "$ENV_DIR/install.env"
        [ -e "$ENV_DIR/local.env" ] || echo '# Свои переменные для eva-dashboard: ИМЯ="значение"' > "$ENV_DIR/local.env"
    )
}

systemd_log_mode() {
    local ver
    ver=$(systemctl --version 2>/dev/null | head -n 1 | sed -n 's/^systemd \([0-9][0-9]*\).*/\1/p')
    if [ -n "$ver" ] && [ "$ver" -lt 240 ]; then
        printf 'file'
    else
        printf 'append'
    fi
}

write_unit() {
    local python=$1 app_dir=$2 port=$3
    local log_mode log_file
    mkdir -p "$UNIT_DIR" "$LOG_DIR"
    chmod 700 "$LOG_DIR"
    log_mode=$(systemd_log_mode)
    log_file="$LOG_DIR/eva-dashboard.log"
    cat > "$UNIT_DIR/eva-dashboard.service" <<EOF
[Unit]
Description=MAGI Dashboard — управление локальными systemd --user сервисами

[Service]
WorkingDirectory=$app_dir
EnvironmentFile=$ENV_DIR/install.env
EnvironmentFile=-$ENV_DIR/local.env
Environment=PYTHONUNBUFFERED=1
ExecStart=$(unit_quote "$python") -m dashboard --port $port --mode systemd
StandardOutput=$log_mode:$log_file
StandardError=$log_mode:$log_file
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077

[Install]
WantedBy=default.target
EOF
}

wait_port() {
    local python=$1 port=$2
    "$python" - "$port" <<'PY'
import socket, sys, time
for _ in range(40):
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[1])), 1).close()
        sys.exit(0)
    except OSError:
        time.sleep(0.5)
sys.exit(1)
PY
}

uninstall() {
    check_systemd
    systemctl --user disable --now eva-dashboard.service 2>/dev/null || true
    rm -f "$UNIT_DIR/eva-dashboard.service"
    systemctl --user daemon-reload
    say "Сервис eva-dashboard.service удалён. Код и конфиги остались на месте."
}

main() {
    GIT_BASE="" ROOT="" PORT="" UPDATE=0 REBUILD_WEB=0
    while [ $# -gt 0 ]; do
        case $1 in
            --git-base) GIT_BASE=${2%/}; shift 2 ;;
            --root) ROOT=$2; shift 2 ;;
            --port) PORT=$2; shift 2 ;;
            --pip-index) export PIP_INDEX_URL=$2; shift 2 ;;
            --update) UPDATE=1; shift ;;
            --rebuild-web) REBUILD_WEB=1; shift ;;
            --uninstall) uninstall; return ;;
            -h|--help) usage; return ;;
            *) usage >&2; die "неизвестный параметр $1" ;;
        esac
    done

    say "Проверяю окружение для установки MAGI Dashboard"
    [ "$(id -u)" != 0 ] || die "запускайте без sudo: root не нужен"
    check_systemd

    local self_dir="" app_dir
    if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]:-}" ]; then
        self_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    fi

    if [ -n "$self_dir" ] && [ -f "$self_dir/dashboard/__main__.py" ]; then
        app_dir=$self_dir
        ROOT=${ROOT:-$(dirname "$self_dir")}
    else
        ROOT=${ROOT:-$(default_root)}
        app_dir=$ROOT/dashboard
        GIT_BASE=${GIT_BASE:-$DEFAULT_GIT_BASE}
        if [ ! -d "$app_dir/.git" ]; then
            say "Клонирую dashboard"
            git clone "$GIT_BASE/dashboard.git" "$app_dir"
        fi
    fi

    if [ "$UPDATE" = 1 ] && [ -d "$app_dir/.git" ]; then
        say "Обновляю репозиторий"
        git -C "$app_dir" pull --ff-only
    fi

    PORT=${PORT:-$DEFAULT_PORT}
    ENV_DIR=$ROOT/dashboard-config

    local venv=$app_dir/.venv
    make_venv "$venv"
    say "Устанавливаю зависимости Python"
    "$venv/bin/python" -m pip install --quiet --no-cache-dir -r "$app_dir/requirements.txt"

    if [ ! -f "$app_dir/web/index.html" ] || [ "$REBUILD_WEB" = 1 ]; then
        if command -v npm >/dev/null && [ -d "$app_dir/frontend" ]; then
            say "Собираю фронтенд (EVA-UI)"
            (cd "$app_dir/frontend" && npm ci --no-audit --no-fund && npm run build)
        else
            [ -f "$app_dir/web/index.html" ] || die "нет собранного $app_dir/web/index.html и не найден npm"
        fi
    else
        echo "Использую заранее собранный фронтенд: $app_dir/web (npm не требуется)"
    fi

    say "Настраиваю systemd --user"
    write_env
    write_unit "$venv/bin/python" "$app_dir" "$PORT"
    systemctl --user daemon-reload
    systemctl --user enable eva-dashboard.service
    systemctl --user restart eva-dashboard.service

    wait_port "$venv/bin/python" "$PORT" ||
        die "eva-dashboard не запустился. Журнал: journalctl --user -u eva-dashboard -n 50"

    cat <<EOF

Готово.
  MAGI Dashboard: http://127.0.0.1:$PORT
  Код:            $app_dir
  Окружение:      $ENV_DIR/local.env
  Журнал:         journalctl --user -u eva-dashboard -f
  Состояние:      systemctl --user status eva-dashboard
EOF
}

main "$@"
