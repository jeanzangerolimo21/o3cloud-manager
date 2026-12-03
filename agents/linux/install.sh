#!/usr/bin/env bash
set -euo pipefail

MANAGER_URL=""
PREFIX="/opt/o3cloud-central"
CONFIG="/etc/o3cloud-central/agent.json"
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
SERVICE_USER="o3central"

usage() {
  printf 'Uso: sudo %s [--manager https://manager.exemplo]\n' "$0"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --manager) [ "$#" -ge 2 ] || { usage >&2; exit 2; }; MANAGER_URL="$2"; shift 2 ;;
    *) usage >&2; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo 'Execute como root.' >&2; exit 1; }
ENROLLMENT_FILE="$SCRIPT_DIR/.o3central-enrollment.json"
[ -d "$SCRIPT_DIR/wheels" ] || { echo 'Pacote sem dependências wheel.' >&2; exit 1; }
command -v useradd >/dev/null || { echo 'useradd é obrigatório.' >&2; exit 1; }

find_supported_python() {
  local candidate
  for candidate in python3.12 python3.11 python3; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] in ((3, 11), (3, 12)) else 1)' >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

install_python_runtime() {
  echo 'Python 3.11/3.12 não encontrado. Instalando o runtime necessário...'
  if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    if apt-get install -y python3.12 python3.12-venv; then return 0; fi
    apt-get install -y python3 python3-venv
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y python3.12 || dnf install -y python3
  elif command -v yum >/dev/null 2>&1; then
    yum install -y python3.12 || yum install -y python3
  elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install python312 python312-venv || \
      zypper --non-interactive install python3 python3-venv
  elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache python3 py3-pip py3-virtualenv
  elif command -v pacman >/dev/null 2>&1; then
    pacman -Sy --noconfirm python
  else
    echo 'Não encontrei um gerenciador de pacotes compatível para instalar Python.' >&2
    return 1
  fi
}

PYTHON_BIN="$(find_supported_python || true)"
if [ -z "$PYTHON_BIN" ]; then
  install_python_runtime
  PYTHON_BIN="$(find_supported_python || true)"
fi
if [ -z "$PYTHON_BIN" ]; then
  echo 'Não foi possível instalar Python 3.11 ou 3.12. Use uma distribuição Linux que forneça uma dessas versões.' >&2
  exit 1
fi
echo "Usando $PYTHON_BIN ($($PYTHON_BIN --version 2>&1))."

if [ -f "$ENROLLMENT_FILE" ]; then
  [ -n "$MANAGER_URL" ] || MANAGER_URL="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["manager_url"])' "$ENROLLMENT_FILE")"
fi
[[ "$MANAGER_URL" == https://* ]] || { echo 'Manager deve usar HTTPS.' >&2; exit 1; }

if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin "$SERVICE_USER"
fi
install -d -o root -g root -m 0755 "$PREFIX"
install -o root -g root -m 0755 "$SCRIPT_DIR/o3central_agent.py" "$PREFIX/o3central_agent.py"
install -d -o root -g root -m 0755 "$PREFIX/wheels"
install -o root -g root -m 0644 "$SCRIPT_DIR"/wheels/*.whl "$PREFIX/wheels/"
if ! "$PYTHON_BIN" -m venv "$PREFIX/venv"; then
  PYTHON_MINOR="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if command -v apt-get >/dev/null 2>&1; then
    apt-get install -y "python${PYTHON_MINOR}-venv" || apt-get install -y python3-venv
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y "python${PYTHON_MINOR}" "python${PYTHON_MINOR}-pip"
  elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install "python${PYTHON_MINOR}-venv"
  elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache py3-virtualenv
  fi
  "$PYTHON_BIN" -m venv "$PREFIX/venv"
fi
"$PREFIX/venv/bin/pip" install --no-index --find-links "$PREFIX/wheels" 'cryptography==50.0.2'
install -o root -g root -m 0644 "$SCRIPT_DIR/o3central-agent.service" /etc/systemd/system/o3central-agent.service
install -d -o root -g root -m 0700 "$(dirname "$CONFIG")"
if [ -f "$ENROLLMENT_FILE" ]; then
  "$PREFIX/venv/bin/python" - "$ENROLLMENT_FILE" <<'PY' | \
    "$PREFIX/venv/bin/python" "$PREFIX/o3central_agent.py" --config "$CONFIG" enroll --manager "$MANAGER_URL" --ticket-stdin
import json, sys
with open(sys.argv[1], encoding="utf-8") as source:
    sys.stdout.write(json.load(source)["ticket"] + "\n")
PY
  rm -f -- "$ENROLLMENT_FILE"
else
  "$PREFIX/venv/bin/python" "$PREFIX/o3central_agent.py" --config "$CONFIG" enroll --manager "$MANAGER_URL"
fi
chown -R "$SERVICE_USER:$SERVICE_USER" "$(dirname "$CONFIG")"
chmod 0700 "$(dirname "$CONFIG")"
find "$(dirname "$CONFIG")" -type f -exec chmod 0600 {} +
systemctl daemon-reload
systemctl enable --now o3central-agent.service
echo 'Agente instalado. Consulte: systemctl status o3central-agent.service'
