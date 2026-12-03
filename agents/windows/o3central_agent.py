#!/usr/bin/env python3
"""O3Cloud Central Windows endpoint agent for development and controlled labs."""

import argparse
import hashlib
import getpass
import hmac
import ipaddress
import json
import os
import platform
import select
import socket
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


DEFAULT_CONFIG = Path(r"C:\ProgramData\O3Cloud Central\agent.json")
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
USER_AGENT = "o3central-agent-windows/0.2.0"
MAX_ACTIVE_TUNNELS = threading.BoundedSemaphore(128)
_FORWARDERS = {}
_FORWARDERS_LOCK = threading.RLock()


class AgentError(RuntimeError):
    pass


def _local_ip_for_manager(manager_url):
    """Return the local interface address selected for the Manager route."""
    try:
        parsed = urlsplit(str(manager_url or ""))
        if not parsed.hostname:
            return None
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        for family, socktype, proto, _, address in socket.getaddrinfo(
                parsed.hostname, port, type=socket.SOCK_DGRAM):
            try:
                with socket.socket(family, socktype, proto) as probe:
                    probe.connect(address)
                    selected = probe.getsockname()[0].split("%", 1)[0]
                ip = ipaddress.ip_address(selected)
                if not (ip.is_unspecified or ip.is_loopback or ip.is_link_local):
                    return str(ip)
            except (OSError, ValueError):
                continue
    except (OSError, ValueError, TypeError):
        pass
    return None


def _https_json(url, payload, bearer=None, idempotency_key=None, timeout=15):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise AgentError("Resposta do Manager excedeu o limite permitido.")
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise AgentError("Resposta inválida do Manager.")
            return data
    except urllib.error.HTTPError as erro:
        try:
            payload_erro = json.loads(erro.read(MAX_RESPONSE_BYTES).decode("utf-8"))
            code = payload_erro.get("error", {}).get("code", "ERRO_HTTP")
        except Exception:
            code = "ERRO_HTTP"
        raise AgentError(f"Manager recusou a solicitação ({erro.code}, {code}).") from None
    except (urllib.error.URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError) as erro:
        raise AgentError(f"Não foi possível comunicar com o Manager: {type(erro).__name__}.") from None


def _atomic_write(path, content, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode) if hasattr(os, "fchmod") else None
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_name, path)
        os.chmod(path, mode)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def _identity(config_path):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    private_key = serialization.load_pem_private_key(
        Path(config["private_key_path"]).read_bytes(), password=None
    )
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
        raise AgentError("A identidade local não usa ECDSA P-256.")
    return config, private_key


def enroll(args):
    if not args.manager.startswith("https://"):
        raise AgentError("O endpoint do Manager deve usar HTTPS.")
    config_path = Path(args.config)
    if config_path.exists():
        raise AgentError("Este terminal já possui identidade. Remova-o pelo procedimento de laboratório antes de reinstalar.")
    key_path = config_path.with_suffix(".key")
    if key_path.exists():
        try:
            private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        except (ValueError, TypeError) as erro:
            raise AgentError("Chave local de enrollment inválida; remova-a apenas se o ticket ainda não foi consumido.") from erro
        if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
            raise AgentError("Chave local de enrollment não usa ECDSA P-256.")
    else:
        private_key = ec.generate_private_key(ec.SECP256R1())
        private_pem = private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        _atomic_write(key_path, private_pem, 0o600)
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    idem_path = config_path.with_suffix(".idempotency")
    if idem_path.exists():
        idem = idem_path.read_text(encoding="ascii").strip()
    else:
        idem = str(uuid.uuid4()) + str(uuid.uuid4())
        _atomic_write(idem_path, idem.encode("ascii"), 0o600)
    if args.ticket_stdin:
        ticket = sys.stdin.readline().strip()
    else:
        ticket = args.ticket or getpass.getpass("Ticket temporário de enrollment: ")
    if not ticket:
        raise AgentError("Ticket de enrollment obrigatório.")
    payload = {
        "ticket": ticket,
        "public_key": public_pem,
        "agent_version": "0.2.0",
        "hostname": socket.gethostname()[:253],
        "plataforma": "WINDOWS",
        "local_ip": _local_ip_for_manager(args.manager),
        "os": f"{platform.system()} {platform.release()}"[:120],
    }
    try:
        result = _https_json(
            args.manager.rstrip("/") + "/api/o3central/v1/enroll/agent",
            payload,
            idempotency_key=idem,
        )
    except Exception:
        # Keep the private key and idempotency key so retrying uses the same identity.
        raise
    required = ("device_id", "token", "certificate", "ca_certificate", "gateway", "policy")
    if any(key not in result for key in required):
        raise AgentError("Resposta de enrollment incompleta; identidade não ativada localmente.")
    cert = x509.load_pem_x509_certificate(result["certificate"].encode("ascii"))
    ca_cert = x509.load_pem_x509_certificate(result["ca_certificate"].encode("ascii"))
    ca_cert.public_key().verify(cert.signature, cert.tbs_certificate_bytes, ec.ECDSA(cert.signature_hash_algorithm))
    if cert.public_key().public_numbers() != private_key.public_key().public_numbers():
        raise AgentError("O certificado emitido não corresponde à chave privada local.")
    cert_path = config_path.with_suffix(".crt")
    ca_path = config_path.with_suffix(".ca.crt")
    _atomic_write(cert_path, result["certificate"].encode("ascii"), 0o644)
    _atomic_write(ca_path, result["ca_certificate"].encode("ascii"), 0o644)
    policy_path = config_path.with_suffix(".policy.json")
    _atomic_write(policy_path, json.dumps(result["policy"], separators=(",", ":")).encode(), 0o600)
    config = {
        "device_id": result["device_id"],
        "token": result["token"],
        "manager_url": args.manager.rstrip("/"),
        "gateway": result["gateway"],
        "private_key_path": str(key_path),
        "certificate_path": str(cert_path),
        "ca_certificate_path": str(ca_path),
        "policy_path": str(policy_path),
        "agent_version": "0.2.0",
    }
    _atomic_write(config_path, json.dumps(config, separators=(",", ":")).encode(), 0o600)
    idem_path.unlink(missing_ok=True)
    print(f"Enrollment concluído. Identidade: {result['device_id']}")


def sync_once(config_path):
    config, _ = _identity(config_path)
    payload = {
        "device_id": config["device_id"], "agent_version": config["agent_version"],
        "status": "OK", "local_ip": _local_ip_for_manager(config.get("manager_url")),
    }
    response = _https_json(
        config["manager_url"] + "/api/o3central/v1/agent/policy",
        payload,
        bearer=config["token"],
    )
    if response.get("schema_version") != 1 or not isinstance(response.get("services"), list):
        raise AgentError("Política recebida em formato inválido.")
    policy_path = Path(config["policy_path"])
    _atomic_write(policy_path, json.dumps(response, separators=(",", ":")).encode(), 0o600)
    return int(response.get("poll_interval_seconds", 60)) + int(response.get("jitter_seconds", 0))


def _gateway_address(endpoint):
    endpoint = str(endpoint or "").strip()
    parsed = urlsplit(endpoint if "://" in endpoint else f"//{endpoint}")
    if not parsed.hostname or not parsed.port:
        raise AgentError("Endpoint do gateway inválido; informe host e porta TCP.")
    return parsed.hostname, parsed.port


def _public_key_fingerprint(pem):
    key = serialization.load_pem_public_key(str(pem).encode("ascii"))
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def _close_forwarder(forwarder):
    forwarder["stop"].set()
    try:
        forwarder["listener"].close()
    except OSError:
        pass
    with forwarder["connections_lock"]:
        connections = list(forwarder["connections"])
    for connection in connections:
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            connection.close()
        except OSError:
            pass


def _relay(local_socket, gateway_socket, forwarder):
    sockets = (local_socket, gateway_socket)
    last_activity = time.monotonic()
    while not forwarder["stop"].is_set():
        if time.monotonic() - last_activity > 900:
            return
        try:
            pendente_tls = gateway_socket.pending() > 0
            readable, _, exceptional = select.select(sockets, (), sockets, 0 if pendente_tls else 1.0)
            if pendente_tls:
                readable = list(readable) + [gateway_socket]
        except (OSError, ValueError):
            return
        if exceptional:
            return
        for source in readable:
            destination = gateway_socket if source is local_socket else local_socket
            try:
                data = source.recv(65536)
                if not data:
                    return
                destination.sendall(data)
                last_activity = time.monotonic()
            except (OSError, ssl.SSLError):
                return


def _tunnel_connection(client, forwarder):
    config = forwarder["config"]
    service = forwarder["service"]
    gateway = forwarder["policy"].get("gateway") or config.get("gateway") or {}
    endpoint = gateway.get("endpoint")
    host, port = _gateway_address(endpoint)
    context = ssl.create_default_context(cafile=config["ca_certificate_path"])
    context.check_hostname = False
    context.load_cert_chain(config["certificate_path"], config["private_key_path"])
    upstream = socket.create_connection((host, port), timeout=10)
    try:
        tls = context.wrap_socket(upstream)
    except Exception:
        upstream.close()
        raise
    try:
        peer = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
        peer_key = peer.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("ascii")
        expected = str(gateway.get("host_public_key") or "")
        if not expected or not hmac.compare_digest(
                _public_key_fingerprint(peer_key), _public_key_fingerprint(expected)):
            raise AgentError("O certificado do gateway não corresponde à chave pinada pelo Manager.")
        tls.settimeout(10)
        tls.sendall(b"O3C1" + str(service["id"]).encode("ascii"))
        resposta = tls.recv(1)
        if resposta != b"\x00":
            raise AgentError("Gateway negou o serviço solicitado.")
        client.settimeout(None)
        tls.settimeout(None)
        _relay(client, tls, forwarder)
    finally:
        try:
            tls.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        tls.close()


def _serve_client(client, forwarder):
    if not MAX_ACTIVE_TUNNELS.acquire(blocking=False):
        client.close()
        return
    with forwarder["connections_lock"]:
        forwarder["connections"].add(client)
    try:
        client.settimeout(10)
        _tunnel_connection(client, forwarder)
    except (AgentError, OSError, ValueError, KeyError, ssl.SSLError) as erro:
        print(f"Túnel {forwarder['service'].get('name', 'serviço')}: {erro}", file=sys.stderr, flush=True)
    finally:
        with forwarder["connections_lock"]:
            forwarder["connections"].discard(client)
        try:
            client.close()
        except OSError:
            pass
        MAX_ACTIVE_TUNNELS.release()


def _listener_loop(forwarder):
    listener = forwarder["listener"]
    while not forwarder["stop"].is_set():
        try:
            client, _ = listener.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        thread = threading.Thread(target=_serve_client, args=(client, forwarder), daemon=True)
        thread.start()


def _refresh_forwarders(config, policy):
    gateway = policy.get("gateway") or config.get("gateway") or {}
    fingerprint = gateway.get("host_public_key")
    endpoint = gateway.get("endpoint")
    desejados = {}
    for service in policy.get("services", []):
        if service.get("protocol", "TCP").upper() != "TCP":
            continue
        try:
            service_id = str(uuid.UUID(str(service["id"])))
            port = int(service["local_port"])
            if not 1 <= port <= 65535:
                continue
            _gateway_address(endpoint)
            if not fingerprint:
                continue
            _public_key_fingerprint(fingerprint)
            desejados[service_id] = (port, service)
        except (KeyError, TypeError, ValueError, AgentError):
            continue

    with _FORWARDERS_LOCK:
        for service_id, forwarder in list(_FORWARDERS.items()):
            novo = desejados.get(service_id)
            if not novo or novo[0] != forwarder["port"]:
                _close_forwarder(forwarder)
                del _FORWARDERS[service_id]
            else:
                old_gateway = forwarder["policy"].get("gateway") or forwarder["config"].get("gateway") or {}
                new_gateway = policy.get("gateway") or config.get("gateway") or {}
                if (old_gateway.get("endpoint") != new_gateway.get("endpoint")
                        or old_gateway.get("host_public_key") != new_gateway.get("host_public_key")):
                    _close_forwarder(forwarder)
                    del _FORWARDERS[service_id]
                    continue
                forwarder["policy"] = policy
                forwarder["service"] = novo[1]

        for service_id, (port, service) in desejados.items():
            if service_id in _FORWARDERS:
                continue
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
                listener.listen(64)
                listener.settimeout(1.0)
            except OSError as erro:
                listener.close()
                print(f"Não foi possível abrir 127.0.0.1:{port}: {erro}", file=sys.stderr, flush=True)
                continue
            forwarder = {
                "service_id": service_id, "port": port, "service": service,
                "config": config, "policy": policy, "listener": listener,
                "stop": threading.Event(), "connections": set(),
                "connections_lock": threading.Lock(),
            }
            _FORWARDERS[service_id] = forwarder
            threading.Thread(target=_listener_loop, args=(forwarder,), daemon=True).start()
            print(f"Serviço {service.get('name', service_id)} disponível em 127.0.0.1:{port}.", flush=True)


def _stop_forwarders():
    with _FORWARDERS_LOCK:
        forwarders = list(_FORWARDERS.values())
        _FORWARDERS.clear()
    for forwarder in forwarders:
        _close_forwarder(forwarder)


def _wait_cycle(stop_event, pause_event, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if stop_event.wait(min(1, max(0, deadline - time.monotonic()))):
            return True
        if pause_event and pause_event.is_set():
            return False
    return stop_event.is_set()


def run(args, stop_event=None, pause_event=None):
    stop_event = stop_event or threading.Event()
    config_path = Path(args.config)
    if os.name == "nt":
        log_path = config_path.parent / "agent.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists() and log_path.stat().st_size > 5 * 1024 * 1024:
            previous_log = log_path.with_suffix(".log.1")
            previous_log.unlink(missing_ok=True)
            log_path.replace(previous_log)
        log_stream = log_path.open("a", encoding="utf-8", buffering=1)
        sys.stdout = log_stream
        sys.stderr = log_stream
    config, _ = _identity(config_path)
    last_success = 0
    pausado_reportado = False
    try:
        while not stop_event.is_set():
            if pause_event and pause_event.is_set():
                _stop_forwarders()
                if not pausado_reportado:
                    print("Agente pausado pelo usuário.", flush=True)
                    pausado_reportado = True
                if stop_event.wait(1):
                    break
                continue
            pausado_reportado = False
            try:
                interval = sync_once(config_path)
                policy = json.loads(Path(config["policy_path"]).read_text(encoding="utf-8"))
                _refresh_forwarders(config, policy)
                last_success = time.monotonic()
                print("Política sincronizada.", flush=True)
            except (AgentError, OSError, ValueError, KeyError) as erro:
                print(f"Falha de sincronização: {erro}", file=sys.stderr, flush=True)
                interval = 60
                if last_success and time.monotonic() - last_success > 180:
                    _stop_forwarders()
            if _wait_cycle(stop_event, pause_event, max(30, min(interval, 300))):
                break
    finally:
        _stop_forwarders()


def status(args):
    config, _ = _identity(args.config)
    policy = json.loads(Path(config["policy_path"]).read_text(encoding="utf-8"))
    print(json.dumps({"device_id": config["device_id"], "revision": policy.get("revision"),
                      "services": len(policy.get("services", []))}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(prog="o3central-agent")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    commands = parser.add_subparsers(dest="command", required=True)
    enrollment = commands.add_parser("enroll")
    enrollment.add_argument("--manager", required=True)
    enrollment.add_argument("--ticket")
    enrollment.add_argument("--ticket-stdin", action="store_true")
    enrollment.set_defaults(func=enroll)
    worker = commands.add_parser("run")
    worker.set_defaults(func=run)
    show = commands.add_parser("status")
    show.set_defaults(func=status)
    args = parser.parse_args()
    try:
        args.func(args)
    except (AgentError, OSError, ValueError, KeyError) as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
