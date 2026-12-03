import base64
import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken

from app.repositories.o3central_windows_build_repository import O3CentralWindowsBuildRepository


class O3CentralWindowsBuildError(ValueError):
    pass


class O3CentralWindowsBuildService:
    MAX_EXE_BYTES = 100 * 1024 * 1024
    SOURCE_FILES = (
        "build-installer.ps1", "installer.iss", "install.ps1", "uninstall.ps1",
        "o3central_agent.py", "windows_service.py", "tray.pyw", "o3cloud-icon.png", "o3cloud-icon.ico",
        "requirements.txt", "README.md",
    )
    VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
    TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{40,200}$")

    @classmethod
    def _fernet(cls, config):
        key = config.get("O3CENTRAL_BUILD_ENCRYPTION_KEY")
        if not key:
            raise O3CentralWindowsBuildError("Chave de proteção do build Windows não configurada no Manager.")
        try:
            return Fernet(key.encode("ascii") if isinstance(key, str) else key)
        except (ValueError, TypeError, UnicodeError) as erro:
            raise O3CentralWindowsBuildError("Chave de proteção do build Windows inválida.") from erro

    @classmethod
    def validar_preparacao(cls, manager_url, version, config):
        manager_url = str(manager_url or "").rstrip("/")
        parsed_url = urlsplit(manager_url)
        try:
            parsed_url.port
        except ValueError as erro:
            raise O3CentralWindowsBuildError("Porta HTTPS inválida em PUBLIC_BASE_URL.") from erro
        if (parsed_url.scheme != "https" or not parsed_url.hostname or parsed_url.username
                or parsed_url.password or parsed_url.path not in ("", "/")
                or parsed_url.query or parsed_url.fragment
                or any(char in manager_url for char in ("'", '"', " ", "\\", "\r", "\n", "$", ";", "`"))
                or not cls.VERSION_RE.fullmatch(str(version or ""))):
            raise O3CentralWindowsBuildError("PUBLIC_BASE_URL ou versão do instalador inválida.")
        cls._fernet(config)
        return manager_url

    @classmethod
    def enfileirar(cls, ticket, token, manager_url, version, usuario, config):
        manager_url = cls.validar_preparacao(manager_url, version, config)
        if not cls.TOKEN_RE.fullmatch(str(token or "")):
            raise O3CentralWindowsBuildError("Token de enrollment inválido para gerar o instalador.")
        payload = {
            "ticket": token,
            "manager_url": manager_url,
            "version": version,
            "ticket_uuid": ticket["uuid"],
        }
        encrypted = cls._fernet(config).encrypt(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        )
        job_uuid = str(uuid4())
        job_id = O3CentralWindowsBuildRepository.criar_job(
            ticket["id"], job_uuid, version, encrypted, usuario,
        )
        return {"id": job_id, "uuid": job_uuid, "status": "PENDENTE", "version": version}

    @classmethod
    def reivindicar(cls, worker_id, config):
        cls._limpar_instaladores_invalidos(config)
        job = O3CentralWindowsBuildRepository.reivindicar_job(worker_id)
        if not job:
            return None
        try:
            payload = json.loads(cls._fernet(config).decrypt(
                bytes(job["payload_criptografado"])
            ).decode("utf-8"))
        except (InvalidToken, ValueError, UnicodeError, TypeError) as erro:
            O3CentralWindowsBuildRepository.falhar_job(
                job["id"], worker_id, "PAYLOAD_INVALIDO", retry=False,
            )
            raise O3CentralWindowsBuildError("Payload de build protegido inválido.") from erro
        payload.update({
            "job_id": job["id"], "job_uuid": job["uuid"],
            "ticket_id": job["ticket_id"],
            "source_bundle": cls._source_bundle_base64(),
        })
        return payload

    @classmethod
    def _source_bundle_base64(cls):
        root = Path(__file__).resolve().parents[2] / "agents" / "windows"
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name in cls.SOURCE_FILES:
                path = root / name
                if path.is_symlink() or not path.is_file():
                    raise O3CentralWindowsBuildError(f"Fonte de build indisponível: {name}.")
                archive.write(path, arcname=name)
        return base64.b64encode(stream.getvalue()).decode("ascii")

    @classmethod
    def salvar_resultado(cls, job, worker_id, file_storage, manifesto, config):
        if not isinstance(manifesto, dict):
            raise O3CentralWindowsBuildError("Manifesto do build inválido.")
        if (manifesto.get("platform") != "windows" or manifesto.get("format") != "exe"
                or manifesto.get("name") != "o3central-agent-windows-setup"
                or manifesto.get("architecture") != "x86_64"
                or manifesto.get("version") != job.get("versao")
                or manifesto.get("status") != "CANDIDATO"
                or not cls.VERSION_RE.fullmatch(str(manifesto.get("version", "")))):
            raise O3CentralWindowsBuildError("Metadados do instalador personalizado inválidos.")
        folder_root = Path(config["O3CENTRAL_ARTIFACT_PATH"]) / "windows-custom"
        folder_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder_root, 0o700)
        folder = folder_root / str(job["uuid"])
        folder.mkdir(mode=0o700)
        temp_path = folder / ".upload.exe"
        digest = hashlib.sha256()
        size = 0
        try:
            with temp_path.open("xb") as output:
                while True:
                    bloco = file_storage.stream.read(1024 * 1024)
                    if not bloco:
                        break
                    size += len(bloco)
                    if size > cls.MAX_EXE_BYTES:
                        raise O3CentralWindowsBuildError("O instalador gerado excede 100 MiB.")
                    digest.update(bloco)
                    output.write(bloco)
                output.flush()
                os.fsync(output.fileno())
            sha = digest.hexdigest()
            if (size < 1024 or sha != manifesto.get("sha256")
                    or size != manifesto.get("size_bytes")):
                raise O3CentralWindowsBuildError("O SHA-256 ou o tamanho do instalador não confere.")
            with temp_path.open("rb") as stream:
                dos = stream.read(64)
                if len(dos) != 64 or dos[:2] != b"MZ":
                    raise O3CentralWindowsBuildError("O arquivo recebido não é um executável Windows válido.")
                pe_offset = int.from_bytes(dos[0x3C:0x40], "little")
                if pe_offset < 64 or pe_offset > size - 4:
                    raise O3CentralWindowsBuildError("Cabeçalho PE inválido no instalador.")
                stream.seek(pe_offset)
                if stream.read(4) != b"PE\0\0":
                    raise O3CentralWindowsBuildError("Cabeçalho PE inválido no instalador.")
            nome = Path(str(manifesto.get("original_name", ""))).name
            expected_name = (
                f"o3central-agent-windows-setup-{job['versao']}-job-"
                f"{str(job['uuid']).replace('-', '')[:12]}-x86_64.exe"
            )
            if nome != expected_name:
                raise O3CentralWindowsBuildError("Nome do instalador gerado inválido.")
            final_path = folder / nome
            os.replace(temp_path, final_path)
            os.chmod(final_path, 0o600)
            safe_manifest = {
                key: manifesto.get(key) for key in (
                    "name", "version", "platform", "architecture", "format",
                    "protocol_min", "protocol_max", "status", "source_commit",
                    "original_name", "sha256", "size_bytes", "built_at",
                )
            }
            manifest_path = folder / "manifest.json"
            manifest_path.write_text(json.dumps(safe_manifest, ensure_ascii=False), encoding="utf-8")
            os.chmod(manifest_path, 0o600)
            if not O3CentralWindowsBuildRepository.concluir_job(
                    job["id"], worker_id, nome, sha, size,
                    str(final_path.relative_to(Path(config["O3CENTRAL_ARTIFACT_PATH"])))):
                final_path.unlink(missing_ok=True)
                manifest_path.unlink(missing_ok=True)
                raise O3CentralWindowsBuildError("O trabalho não está mais atribuído a este worker.")
            return {"status": "PRONTO", "sha256": sha, "size_bytes": size}
        except Exception:
            temp_path.unlink(missing_ok=True)
            try:
                if folder.exists() and not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                pass
            raise

    @classmethod
    def status_ticket(cls, ticket_id, config=None):
        if config is not None:
            cls._limpar_instaladores_invalidos(config)
        return O3CentralWindowsBuildRepository.buscar_por_ticket(ticket_id)

    @classmethod
    def _limpar_instaladores_invalidos(cls, config):
        root = Path(config["O3CENTRAL_ARTIFACT_PATH"]).resolve()
        for relativo in O3CentralWindowsBuildRepository.limpar_instaladores_invalidos():
            candidate = root / relativo
            if candidate.is_symlink():
                continue
            path = candidate.resolve()
            if root not in path.parents:
                continue
            try:
                path.unlink(missing_ok=True)
                (path.parent / "manifest.json").unlink(missing_ok=True)
                path.parent.rmdir()
            except OSError:
                pass

    @classmethod
    def download_path(cls, job, config):
        from datetime import datetime
        if (not job or job.get("status") != "PRONTO" or not job.get("caminho_artefato")
                or job.get("ticket_status") != "ATIVO"
                or job.get("expires_at") <= datetime.now()
                or job.get("total_instalacoes", 0) >= job.get("max_instalacoes", 0)):
            return None
        root = Path(config["O3CENTRAL_ARTIFACT_PATH"]).resolve()
        path = (root / job["caminho_artefato"]).resolve()
        if root not in path.parents or path.is_symlink() or not path.is_file():
            return None
        return path
