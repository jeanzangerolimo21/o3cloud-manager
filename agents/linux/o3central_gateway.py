#!/usr/bin/env python3
"""Linux laboratory gateway for the O3Central direct TCP tunnel."""

import argparse
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import re
import select
import socket
import socketserver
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


DEFAULT_CONFIG = Path(os.getenv(
    "O3CENTRAL_GATEWAY_CONFIG", "/etc/o3cloud-central-gateway/gateway.json"
))
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_CONNECTIONS = threading.BoundedSemaphore(128)
POLICY_LOCK = threading.RLock()
CURRENT_POLICY = None
POLICY_UPDATED_AT = 0.0
ACTIVE_CONNECTIONS = set()
ACTIVE_LOCK = threading.Lock()


class GatewayError(RuntimeError):
    pass


def _atomic_write(path, content, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as output:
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


def _https_json(url, payload, bearer=None, idempotency_key=None, timeout=15, ca_file=None):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "o3central-gateway-linux/0.1.0"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        context = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise GatewayError("Resposta do Manager excedeu 4 MiB.")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise GatewayError("Resposta inválida do Manager.")
        return data
    except urllib.error.HTTPError as erro:
        try:
            data = json.loads(erro.read(64 * 1024).decode("utf-8"))
            code = data.get("error", {}).get("code", "ERRO_HTTP")
        except Exception:
            code = "ERRO_HTTP"
        raise GatewayError(f"Manager recusou a solicitação ({erro.code}, {code}).") from None
    except (urllib.error.URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError) as erro:
        raise GatewayError(f"Falha de comunicação com o Manager ({type(erro).__name__}).") from None


def _verify_enrollment(result, private_key):
    cert = x509.load_pem_x509_certificate(result["certificate"].encode("ascii"))
    ca_cert = x509.load_pem_x509_certificate(result["ca_certificate"].encode("ascii"))
    ca_cert.public_key().verify(ca_cert.signature, ca_cert.tbs_certificate_bytes,
                                ec.ECDSA(ca_cert.signature_hash_algorithm))
    if cert.issuer != ca_cert.subject:
        raise GatewayError("Certificado do gateway não foi emitido pela CA recebida.")
    ca_cert.public_key().verify(cert.signature, cert.tbs_certificate_bytes,
                                ec.ECDSA(cert.signature_hash_algorithm))
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if x509.oid.ExtendedKeyUsageOID.SERVER_AUTH not in eku:
        raise GatewayError("Certificado do gateway não autoriza uso como servidor TLS.")
    if cert.public_key().public_numbers() != private_key.public_key().public_numbers():
        raise GatewayError("Certificado emitido não corresponde à chave privada local.")


def enroll(args):
    bundle = None
    if args.bundle:
        try:
            raw_bundle = Path(args.bundle).read_bytes()
            if len(raw_bundle) > 128 * 1024:
                raise GatewayError("Bundle de enrollment excede 128 KiB.")
            bundle = json.loads(raw_bundle.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as erro:
            raise GatewayError("Não foi possível ler o bundle de enrollment.") from erro
        if not isinstance(bundle, dict) or bundle.get("kind") != "gateway":
            raise GatewayError("Bundle não é do tipo gateway.")
    manager = str((bundle or {}).get("manager_url") or args.manager or "").rstrip("/")
    if not manager.startswith("https://"):
        raise GatewayError("O endpoint do Manager deve usar HTTPS.")
    config_path = Path(args.config)
    expected_gateway_id = str((bundle or {}).get("gateway_id") or "")
    if config_path.exists():
        if not args.replace or not expected_gateway_id:
            raise GatewayError("Este gateway já possui identidade; use o comando de substituição gerado pelo Manager.")
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as erro:
            raise GatewayError("Configuração existente inválida; identidade preservada.") from erro
        if existing.get("gateway_id") != expected_gateway_id:
            raise GatewayError("UUID existente não corresponde ao gateway alvo; configuração preservada.")
    elif args.replace:
        raise GatewayError("O comando de substituição requer a identidade que será substituída.")
    key_path = config_path.with_suffix(".key")
    if key_path.exists():
        private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    else:
        private_key = ec.generate_private_key(ec.SECP256R1())
        private_pem = private_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        _atomic_write(key_path, private_pem)
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
        raise GatewayError("A chave local do gateway deve usar ECDSA P-256.")
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    idempotency_path = config_path.with_suffix(".idempotency")
    idem = idempotency_path.read_text("ascii").strip() if idempotency_path.exists() else str(uuid.uuid4()) + str(uuid.uuid4())
    if not idempotency_path.exists():
        _atomic_write(idempotency_path, idem.encode("ascii"))
    ticket = (bundle or {}).get("ticket") or args.ticket or getpass.getpass("Ticket temporário do gateway: ")
    if not isinstance(ticket, str) or not ticket:
        raise GatewayError("Ticket de enrollment obrigatório.")
    manager_ca = (bundle or {}).get("manager_ca_certificate")
    manager_ca_path = None
    if manager_ca:
        try:
            manager_ca_cert = x509.load_pem_x509_certificate(manager_ca.encode("ascii"))
            constraints = manager_ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
            if not constraints.ca:
                raise GatewayError("O certificado TLS do Manager informado não é uma CA.")
            manager_ca_cert.public_key().verify(
                manager_ca_cert.signature, manager_ca_cert.tbs_certificate_bytes,
                ec.ECDSA(manager_ca_cert.signature_hash_algorithm),
            )
        except GatewayError:
            raise
        except Exception as erro:
            raise GatewayError("Certificado de confiança HTTPS do Manager inválido.") from erro
        manager_ca_path = str(config_path.with_suffix(".manager-ca.crt"))
        _atomic_write(manager_ca_path, manager_ca.encode("ascii"), 0o600)
    response = _https_json(manager + "/api/o3central/v1/enroll/gateway", {
        "ticket": ticket, "public_key": public_pem, "agent_version": "0.1.0",
        "hostname": socket.gethostname()[:253],
    }, idempotency_key=idem, ca_file=manager_ca_path)
    required = ("gateway_id", "token", "certificate", "ca_certificate", "sync_url", "listen_address")
    if any(field not in response for field in required):
        raise GatewayError("Resposta de enrollment incompleta.")
    if expected_gateway_id and response["gateway_id"] != expected_gateway_id:
        raise GatewayError("O ticket retornou outro gateway; identidade local preservada.")
    expected_listen = (bundle or {}).get("listen_address")
    if expected_listen and response["listen_address"] != expected_listen:
        raise GatewayError("Endereço de escuta diverge do bundle; identidade local preservada.")
    _verify_enrollment(response, private_key)
    cert_path = config_path.with_suffix(".crt")
    ca_path = config_path.with_suffix(".ca.crt")
    policy_path = config_path.with_suffix(".policy.json")
    _atomic_write(cert_path, response["certificate"].encode("ascii"), 0o644)
    _atomic_write(ca_path, response["ca_certificate"].encode("ascii"), 0o644)
    config = {
        "gateway_id": response["gateway_id"], "token": response["token"],
        "manager_url": manager, "sync_url": response["sync_url"],
        "endpoint": response.get("endpoint"), "listen_address": response["listen_address"],
        "private_key_path": str(key_path), "certificate_path": str(cert_path),
        "ca_certificate_path": str(ca_path), "policy_path": str(policy_path),
        "agent_version": "0.1.0",
    }
    if manager_ca_path:
        config["manager_ca_certificate_path"] = manager_ca_path
    _atomic_write(config_path, json.dumps(config, separators=(",", ":")).encode())
    idempotency_path.unlink(missing_ok=True)
    print(f"Enrollment do gateway concluído: {config['gateway_id']}")


def _validate_policy(response, current_revision):
    if (response.get("schema_version") != 1
            or not isinstance(response.get("services"), list)
            or not isinstance(response.get("terminals"), list)
            or not isinstance(response.get("networks"), list)):
        raise GatewayError("Política do gateway em formato inválido.")
    revision = int(response.get("revision", -1))
    if revision < current_revision:
        raise GatewayError("A revisão recebida é anterior ao snapshot atual.")
    services = {}
    for service in response["services"]:
        service_id = str(uuid.UUID(str(service["id"])))
        if service.get("protocol", "TCP").upper() != "TCP":
            raise GatewayError("A política contém protocolo não suportado.")
        destination = str(ipaddress.ip_address(service["destination_ip"]))
        port = int(service["destination_port"])
        if not 1 <= port <= 65535:
            raise GatewayError("A política contém porta de destino inválida.")
        services[service_id] = {**service, "destination_ip": destination, "destination_port": port}
    terminals = {}
    for terminal in response["terminals"]:
        terminal_id = str(uuid.UUID(str(terminal["id"])))
        fingerprint = str(terminal["certificate_fingerprint"]).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise GatewayError("A política contém fingerprint de certificado inválido.")
        allowed = {str(uuid.UUID(str(item))) for item in terminal.get("services", [])}
        terminals[terminal_id] = {"fingerprint": fingerprint, "services": allowed & services.keys()}
    networks = [ipaddress.ip_network(item["cidr"], strict=False) for item in response["networks"]]
    normalized = {**response, "revision": revision, "services_map": services,
                  "terminals_map": terminals, "networks_parsed": networks}
    for service in services.values():
        ip = ipaddress.ip_address(service["destination_ip"])
        if not any(ip.version == network.version and ip in network for network in networks):
            raise GatewayError("A política aponta para destino fora das redes autorizadas.")
    return normalized


def _sync_once(config):
    global CURRENT_POLICY, POLICY_UPDATED_AT
    try:
        previous = _load_policy(config)
        current_revision = int((previous or {}).get("revision", 0))
        response = _https_json(config["sync_url"], {
            "policy_revision": current_revision,
            "agent_version": config["agent_version"], "status": "OK",
            "terminals_total": len((previous or {}).get("terminals", [])),
            "sessions_total": len(ACTIVE_CONNECTIONS),
        }, bearer=config["token"], ca_file=config.get("manager_ca_certificate_path"))
        policy = _validate_policy(response, current_revision)
        _atomic_write(config["policy_path"], json.dumps(response, separators=(",", ":")).encode())
        with POLICY_LOCK:
            CURRENT_POLICY = policy
            POLICY_UPDATED_AT = time.monotonic()
        return int(response.get("sync_interval_seconds", 60)) + int(response.get("jitter_seconds", 0))
    except Exception:
        # A transient control-plane failure keeps the last valid snapshot, but it expires fail-closed.
        with POLICY_LOCK:
            if CURRENT_POLICY is None:
                raise
        raise


def _load_policy(config):
    try:
        response = json.loads(Path(config["policy_path"]).read_text(encoding="utf-8"))
        return _validate_policy(response, -1)
    except FileNotFoundError:
        return None


def _read_exact(connection, length):
    result = bytearray()
    while len(result) < length:
        chunk = connection.recv(length - len(result))
        if not chunk:
            raise GatewayError("Handshake do túnel incompleto.")
        result.extend(chunk)
    return bytes(result)


def _current_policy():
    with POLICY_LOCK:
        policy = CURRENT_POLICY
        updated = POLICY_UPDATED_AT
    if policy is None or time.monotonic() - updated > 180:
        return None
    return policy


def _identity_from_certificate(cert_der):
    cert = x509.load_der_x509_certificate(cert_der)
    extension = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    uris = extension.get_values_for_type(x509.UniformResourceIdentifier)
    identity = next((uri.removeprefix("urn:o3central:agent:") for uri in uris
                     if uri.startswith("urn:o3central:agent:")), None)
    if not identity:
        raise GatewayError("O certificado do terminal não contém identidade válida.")
    return str(uuid.UUID(identity)), cert.fingerprint(hashes.SHA256()).hex()


def _is_network_allowed(policy, ip):
    address = ipaddress.ip_address(ip)
    return any(address.version == network.version and address in network
               for network in policy["networks_parsed"])


def _relay(left, right, allowed):
    last_activity = time.monotonic()
    while time.monotonic() - last_activity < 900:
        if not allowed():
            return
        try:
            pendente_tls = isinstance(left, ssl.SSLSocket) and left.pending() > 0
            readable, _, exceptional = select.select(
                (left, right), (), (left, right), 0 if pendente_tls else 1.0
            )
            if pendente_tls:
                readable = list(readable) + [left]
        except (OSError, ValueError):
            return
        if exceptional:
            return
        for source in readable:
            target = right if source is left else left
            try:
                data = source.recv(65536)
                if not data:
                    return
                target.sendall(data)
                last_activity = time.monotonic()
            except (OSError, ssl.SSLError):
                return


class TunnelHandler(socketserver.BaseRequestHandler):
    def handle(self):
        terminal_socket = self.request
        dest = None
        try:
            terminal_socket.settimeout(10)
            hello = _read_exact(terminal_socket, 40)
            if hello[:4] != b"O3C1":
                raise GatewayError("Protocolo de túnel desconhecido.")
            service_id = str(uuid.UUID(hello[4:].decode("ascii")))
            terminal_id, fingerprint = _identity_from_certificate(
                terminal_socket.getpeercert(binary_form=True)
            )
            policy = _current_policy()
            terminal = (policy or {}).get("terminals_map", {}).get(terminal_id)
            if (not terminal or not hmac.compare_digest(terminal["fingerprint"], fingerprint)
                    or service_id not in terminal["services"]):
                terminal_socket.sendall(b"\x01")
                return
            service = policy["services_map"].get(service_id)
            if not service or not _is_network_allowed(policy, service["destination_ip"]):
                terminal_socket.sendall(b"\x01")
                return
            dest = socket.create_connection(
                (service["destination_ip"], service["destination_port"]), timeout=8
            )
            terminal_socket.sendall(b"\x00")
            terminal_socket.settimeout(None)
            dest.settimeout(None)
            connection_key = (terminal_id, service_id, id(terminal_socket))
            with ACTIVE_LOCK:
                ACTIVE_CONNECTIONS.add(connection_key)

            def still_allowed():
                latest = _current_policy()
                authorized = (latest or {}).get("terminals_map", {}).get(terminal_id)
                current_service = (latest or {}).get("services_map", {}).get(service_id)
                return bool(authorized and hmac.compare_digest(authorized["fingerprint"], fingerprint)
                            and service_id in authorized["services"]
                            and current_service
                            and current_service["destination_ip"] == service["destination_ip"]
                            and current_service["destination_port"] == service["destination_port"])

            _relay(terminal_socket, dest, still_allowed)
        except (GatewayError, OSError, ValueError, KeyError, ssl.SSLError):
            try:
                terminal_socket.sendall(b"\x01")
            except OSError:
                pass
        finally:
            with ACTIVE_LOCK:
                try:
                    ACTIVE_CONNECTIONS.discard(connection_key)
                except UnboundLocalError:
                    pass
            if dest:
                dest.close()


class TLSThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, address, handler, context):
        self.tls_context = context
        self.connection_slots = MAX_CONNECTIONS
        super().__init__(address, handler, bind_and_activate=True)

    def process_request(self, request, client_address):
        if not self.connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        secure = None
        try:
            request.settimeout(10)
            secure = self.tls_context.wrap_socket(request, server_side=True)
            secure.settimeout(10)
            self.finish_request(secure, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(secure or request)
            self.connection_slots.release()


def _listen_address(value):
    parsed = urlsplit("//" + str(value))
    if not parsed.hostname or not parsed.port:
        raise GatewayError("Endereço de escuta inválido; informe IP e porta TCP.")
    ip = ipaddress.ip_address(parsed.hostname)
    return (str(ip), parsed.port), socket.AF_INET6 if ip.version == 6 else socket.AF_INET


def run(args):
    global CURRENT_POLICY, POLICY_UPDATED_AT
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if not Path(config["private_key_path"]).is_file():
        raise GatewayError("Chave privada do gateway ausente.")
    interval = _sync_once(config)
    address, family = _listen_address(config["listen_address"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config["certificate_path"], config["private_key_path"])
    context.load_verify_locations(cafile=config["ca_certificate_path"])
    context.verify_mode = ssl.CERT_REQUIRED
    server_class = TLSThreadingServerV6 if family == socket.AF_INET6 else TLSThreadingServer
    server = server_class(address, TunnelHandler, context)
    print(f"Gateway TLS ativo em {address[0]}:{address[1]}.", flush=True)

    def synchronize():
        delay = interval
        while True:
            time.sleep(max(30, min(delay, 300)))
            try:
                delay = _sync_once(config)
                print("Política do gateway sincronizada.", flush=True)
            except Exception as erro:
                print(f"Falha no sync do gateway: {erro}", file=sys.stderr, flush=True)
                delay = 60

    threading.Thread(target=synchronize, daemon=True).start()
    try:
        server.serve_forever(poll_interval=1)
    finally:
        server.server_close()


class TLSThreadingServerV6(TLSThreadingServer):
    address_family = socket.AF_INET6


def status(args):
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    policy = _load_policy(config)
    print(json.dumps({"gateway_id": config["gateway_id"],
                      "revision": (policy or {}).get("revision"),
                      "services": len((policy or {}).get("services", [])),
                      "terminals": len((policy or {}).get("terminals", []))}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(prog="o3central-gateway")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    commands = parser.add_subparsers(dest="command", required=True)
    enrollment = commands.add_parser("enroll")
    enrollment.add_argument("--manager")
    enrollment.add_argument("--ticket")
    enrollment.add_argument("--bundle")
    enrollment.add_argument("--replace", action="store_true")
    enrollment.set_defaults(func=enroll)
    worker = commands.add_parser("run")
    worker.set_defaults(func=run)
    show = commands.add_parser("status")
    show.set_defaults(func=status)
    args = parser.parse_args()
    try:
        args.func(args)
    except (GatewayError, OSError, ValueError, KeyError) as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
