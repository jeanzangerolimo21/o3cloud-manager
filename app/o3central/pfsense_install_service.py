import base64
import ipaddress
import json
import re
import shlex
from urllib.parse import urlsplit
from uuid import UUID


class O3CentralPfsenseInstallError(ValueError):
    pass


def construir_comando_instalacao(manager_url, package_url, package_sha256, gateway, ticket,
                                  manager_ca_certificate=None):
    manager = str(manager_url or "").rstrip("/")
    pacote = str(package_url or "")
    if not manager.startswith("https://") or not pacote.startswith("https://"):
        raise O3CentralPfsenseInstallError("A instalação do pfSense exige URLs HTTPS.")
    if not re.fullmatch(r"[0-9a-f]{64}", str(package_sha256 or "")):
        raise O3CentralPfsenseInstallError("SHA-256 do pacote inválido.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,200}", str(ticket or "")):
        raise O3CentralPfsenseInstallError("Ticket de enrollment inválido.")
    try:
        gateway_uuid = str(UUID(str(gateway["uuid"])))
        parsed_listen = urlsplit("//" + str(gateway["endereco_escuta"]))
        listen_ip = str(ipaddress.ip_address(parsed_listen.hostname or ""))
        listen_port = parsed_listen.port
    except (KeyError, TypeError, ValueError) as erro:
        raise O3CentralPfsenseInstallError("Gateway sem UUID ou endereço de escuta válido.") from erro
    if not listen_port or not 1 <= listen_port <= 65535:
        raise O3CentralPfsenseInstallError("Porta de escuta do gateway inválida.")
    listen_host = f"[{listen_ip}]" if ":" in listen_ip else listen_ip
    bundle = {
        "kind": "gateway", "manager_url": manager, "gateway_id": gateway_uuid,
        "listen_address": f"{listen_host}:{listen_port}", "ticket": ticket,
    }
    ca_b64 = ""
    if manager_ca_certificate:
        ca_pem = str(manager_ca_certificate)
        if "-----BEGIN CERTIFICATE-----" not in ca_pem:
            raise O3CentralPfsenseInstallError("Certificado de confiança HTTPS do Manager inválido.")
        bundle["manager_ca_certificate"] = ca_pem
        ca_b64 = base64.b64encode(ca_pem.encode("ascii")).decode("ascii")
    bundle_b64 = base64.b64encode(
        json.dumps(bundle, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).decode("ascii")
    fetch_ca = 'fetch_ca=""; [ ! -s "$edge_tmp/manager-ca.crt" ] || fetch_ca="--ca-cert=$edge_tmp/manager-ca.crt"; '
    if ca_b64:
        write_ca = f"printf %s {ca_b64} | openssl enc -base64 -d -A > \"$edge_tmp/manager-ca.crt\"; "
    else:
        write_ca = ""
    script = (
        'set -eu; '
        '[ "$(id -u)" -eq 0 ] || { echo "Execute como root no pfSense." >&2; exit 1; }; '
        'case "$(uname -s):$(uname -m):$(uname -r)" in '
        'FreeBSD:amd64:14.*|FreeBSD:amd64:15.*|FreeBSD:amd64:16.*) ;; '
        '*) echo "Requer pfSense CE 2.7.x, 2.8.x ou 2.9.x amd64 (FreeBSD 14, 15 ou 16)." >&2; exit 1 ;; esac; '
        'umask 077; export O3C_PRESERVE_STATE=1; '
        'edge_lock=/var/run/o3central-gateway-install.lock; edge_locked=0; edge_tmp=""; edge_old=0; '
        'edge_cleanup() { edge_result=$?; trap - EXIT; trap "" HUP INT TERM; set +e; '
        'if [ -n "$edge_tmp" ]; then rm -f "$edge_tmp/manager-ca.crt" "$edge_tmp/enrollment.json" "$edge_tmp/package.pkg" || edge_result=1; rmdir "$edge_tmp" || edge_result=1; fi; '
        'if [ "$edge_locked" -eq 1 ]; then rmdir "$edge_lock" || edge_result=1; fi; '
        'if [ "$edge_result" -ne 0 ] && [ "$edge_old" -eq 1 ] && [ -x /usr/local/etc/rc.d/o3central_gateway ]; then service o3central_gateway start || true; fi; '
        'exit "$edge_result"; }; '
        'trap edge_cleanup EXIT; edge_tmp=$(mktemp -d /tmp/o3central-gateway-install.XXXXXX); '
        'trap "exit 1" HUP INT TERM; '
        f"{write_ca}"
        f"{fetch_ca}"
        f"printf %s {bundle_b64} | openssl enc -base64 -d -A > \"$edge_tmp/enrollment.json\"; "
        f"fetch $fetch_ca -T 60 -o \"$edge_tmp/package.pkg\" {shlex.quote(pacote)}; "
        f"[ \"$(sha256 -q \"$edge_tmp/package.pkg\")\" = {package_sha256} ] || "
        '{ echo "Pacote alterado ou download inválido. Gere novo comando." >&2; exit 1; }; '
        'if [ -e /usr/local/etc/o3cloudcentral/config.json ] || [ -L /usr/local/etc/o3cloudcentral/config.json ]; then '
        '{ echo "Instalação do protótipo antigo detectada. A identidade legada não será removida automaticamente." >&2; exit 1; }; fi; '
        f'if [ -e /usr/local/etc/o3cloudcentral/gateway.json ] || [ -L /usr/local/etc/o3cloudcentral/gateway.json ]; then '
        f'[ -f /usr/local/etc/o3cloudcentral/gateway.json ] && [ ! -L /usr/local/etc/o3cloudcentral/gateway.json ] && '
        f'grep -Eq \'"gateway_id"[[:space:]]*:[[:space:]]*"{gateway_uuid}"\' /usr/local/etc/o3cloudcentral/gateway.json || '
        '{ echo "A configuração existente pertence a outro gateway. Nada foi substituído." >&2; exit 1; }; '
        'edge_old=1; fi; '
        'mkdir -m 700 "$edge_lock" || { echo "Já existe uma operação em andamento." >&2; exit 1; }; edge_locked=1; '
        'if [ "$edge_old" -eq 1 ]; then service o3central_gateway stop; fi; '
        'pkg add -f "$edge_tmp/package.pkg"; '
        'pkg annotate -y -A pfSense-pkg-O3CloudCentral repository pfSense; '
        'install -d -m 0700 /usr/local/etc/o3cloudcentral; '
        'if [ "$edge_old" -eq 1 ]; then /usr/local/sbin/o3central-gateway enroll --bundle "$edge_tmp/enrollment.json" --replace; '
        'else /usr/local/sbin/o3central-gateway enroll --bundle "$edge_tmp/enrollment.json"; fi; '
        'sysrc o3central_gateway_enable=YES; service o3central_gateway start; service o3central_gateway status; '
        'echo "O3Cloud Central Gateway instalado/atualizado. Confira o estado no Manager."'
    )
    return "/bin/sh -c " + shlex.quote(script)
