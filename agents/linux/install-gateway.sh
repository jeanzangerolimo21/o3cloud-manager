#!/usr/bin/env bash
set -euo pipefail

MANAGER_URL=""
PREFIX="/opt/o3cloud-central"
CONFIG="/etc/o3cloud-central-gateway/gateway.json"
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
SERVICE_USER="o3central"

usage() { printf 'Uso: sudo bash %s --manager https://manager.exemplo\n' "$0"; }

while [ "$#" -gt 0 ]; do
  case "$1" in
    --manager) [ "$#" -ge 2 ] || { usage >&2; exit 2; }; MANAGER_URL="$2"; shift 2 ;;
    *) usage >&2; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo 'Execute como root.' >&2; exit 1; }
[[ "$MANAGER_URL" == https://* ]] || { echo 'Manager deve usar HTTPS.' >&2; exit 1; }
[ -d "$SCRIPT_DIR/wheels" ] || { echo 'Pacote sem dependências wheel.' >&2; exit 1; }
command -v python3 >/dev/null || { echo 'Python 3 é obrigatório.' >&2; exit 1; }
command -v useradd >/dev/null || { echo 'useradd é obrigatório.' >&2; exit 1; }

if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin "$SERVICE_USER"
fi
install -d -o root -g root -m 0755 "$PREFIX"
install -o root -g root -m 0755 "$SCRIPT_DIR/o3central_gateway.py" "$PREFIX/o3central_gateway.py"
install -d -o root -g root -m 0755 "$PREFIX/wheels"
install -o root -g root -m 0644 "$SCRIPT_DIR"/wheels/*.whl "$PREFIX/wheels/"
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install --no-index --find-links "$PREFIX/wheels" 'cryptography==50.0.2'
install -o root -g root -m 0644 "$SCRIPT_DIR/o3central-gateway.service" /etc/systemd/system/o3central-gateway.service
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 0700 "$(dirname "$CONFIG")"
"$PREFIX/venv/bin/python" "$PREFIX/o3central_gateway.py" --config "$CONFIG" enroll --manager "$MANAGER_URL"
chown -R "$SERVICE_USER:$SERVICE_USER" "$(dirname "$CONFIG")"
chmod 0700 "$(dirname "$CONFIG")"
find "$(dirname "$CONFIG")" -type f -exec chmod 0600 {} +
systemctl daemon-reload
systemctl enable --now o3central-gateway.service
echo 'Gateway de laboratório instalado. Consulte: systemctl status o3central-gateway.service'
