"""Protected storage and runtime loading for O3Cloud Central settings."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class O3CentralSettingsError(ValueError):
    pass


class O3CentralSettingsService:
    KEYS = (
        "O3CENTRAL_PKI_PATH",
        "O3CENTRAL_IDEMPOTENCY_KEY",
        "O3CENTRAL_BUILD_ENCRYPTION_KEY",
        "O3CENTRAL_BUILD_WORKER_TOKEN",
        "O3CENTRAL_WINDOWS_BUILDER_ENABLED",
        "O3CENTRAL_WINDOWS_AGENT_VERSION",
    )
    SECRET_KEYS = frozenset((
        "O3CENTRAL_IDEMPOTENCY_KEY",
        "O3CENTRAL_BUILD_ENCRYPTION_KEY",
        "O3CENTRAL_BUILD_WORKER_TOKEN",
    ))
    VERSION_RE = re.compile(r"^\d+(?:\.\d+){2}$")

    @classmethod
    def arquivo(cls, config):
        return Path(config["STORAGE_PATH"]) / "o3central" / "runtime-settings.enc"

    @classmethod
    def _fernet(cls, config):
        master = str(config.get("SECRET_KEY") or "").encode("utf-8")
        if len(master) < 32:
            raise O3CentralSettingsError("SECRET_KEY precisa ter ao menos 32 caracteres para proteger as configurações do O3Central.")
        derived = hmac.new(master, b"o3central-runtime-settings-v1", hashlib.sha256).digest()
        return Fernet(base64.urlsafe_b64encode(derived))

    @classmethod
    def _load_saved(cls, config):
        path = cls.arquivo(config)
        if not path.exists():
            return {}
        if path.is_symlink() or not path.is_file():
            raise O3CentralSettingsError("Arquivo de configurações do O3Central inválido.")
        try:
            payload = cls._fernet(config).decrypt(path.read_bytes())
            values = json.loads(payload.decode("utf-8"))
        except (InvalidToken, UnicodeError, json.JSONDecodeError) as erro:
            raise O3CentralSettingsError("Não foi possível descriptografar as configurações. Confira a SECRET_KEY do Manager.") from erro
        if not isinstance(values, dict):
            raise O3CentralSettingsError("Arquivo de configurações do O3Central inválido.")
        return {key: values[key] for key in cls.KEYS if key in values}

    @classmethod
    def apply(cls, config):
        values = cls._load_saved(config)
        for key, value in values.items():
            if key == "O3CENTRAL_PKI_PATH":
                value = Path(value)
            elif key == "O3CENTRAL_WINDOWS_BUILDER_ENABLED":
                value = bool(value)
            config[key] = value

    @classmethod
    def current_values(cls, config):
        cls.apply(config)
        return {key: str(config.get(key) or "") for key in cls.KEYS}

    @classmethod
    def configured_secrets(cls, config):
        cls.apply(config)
        return {key: bool(config.get(key)) for key in cls.SECRET_KEYS}

    @classmethod
    def validate(cls, values, current):
        pki = Path(values["O3CENTRAL_PKI_PATH"])
        if not pki.is_absolute():
            raise O3CentralSettingsError("O caminho da CA precisa ser absoluto.")
        old_pki = Path(current["O3CENTRAL_PKI_PATH"]).resolve()
        new_pki = pki.resolve()
        if new_pki != old_pki:
            if not new_pki.is_relative_to((Path(current["STORAGE_PATH"]) / "o3central").resolve()):
                raise O3CentralSettingsError("O caminho da CA deve permanecer dentro de storage/o3central.")
            if (old_pki / "ca.key").exists() or (old_pki / "ca.crt").exists():
                raise O3CentralSettingsError("A CA já foi inicializada nesse caminho. Não altere o caminho após criar a CA.")
            if pki.is_symlink():
                raise O3CentralSettingsError("O caminho da CA não pode ser um link simbólico.")

        idem = values["O3CENTRAL_IDEMPOTENCY_KEY"]
        if idem:
            try:
                Fernet(idem.encode("ascii"))
            except (ValueError, UnicodeError) as erro:
                raise O3CentralSettingsError("A chave de idempotência precisa ser uma chave Fernet válida.") from erro
        encryption = values["O3CENTRAL_BUILD_ENCRYPTION_KEY"]
        if encryption:
            try:
                Fernet(encryption.encode("ascii"))
            except (ValueError, UnicodeError) as erro:
                raise O3CentralSettingsError("A chave Fernet do build é inválida.") from erro
        worker = values["O3CENTRAL_BUILD_WORKER_TOKEN"]
        if worker and len(worker) < 40:
            raise O3CentralSettingsError("O token do worker precisa ter ao menos 40 caracteres.")
        version = values["O3CENTRAL_WINDOWS_AGENT_VERSION"]
        if version and not cls.VERSION_RE.fullmatch(version):
            raise O3CentralSettingsError("A versão do agente Windows deve seguir o formato 0.0.0.")
        if values["O3CENTRAL_WINDOWS_BUILDER_ENABLED"] and (not encryption or not worker or not version):
            raise O3CentralSettingsError("Para habilitar o build Windows, configure a chave Fernet, o token do worker e a versão do agente.")
        return {**values, "O3CENTRAL_PKI_PATH": str(pki),
                "O3CENTRAL_WINDOWS_BUILDER_ENABLED": bool(values["O3CENTRAL_WINDOWS_BUILDER_ENABLED"])}

    @classmethod
    def save(cls, config, submitted):
        current = cls.current_values(config)
        values = dict(current)
        for key in cls.SECRET_KEYS:
            new_value = str(submitted.get(key) or "").strip()
            if new_value:
                values[key] = new_value
        values["O3CENTRAL_PKI_PATH"] = str(submitted.get("O3CENTRAL_PKI_PATH") or current["O3CENTRAL_PKI_PATH"]).strip()
        values["O3CENTRAL_WINDOWS_BUILDER_ENABLED"] = bool(submitted.get("O3CENTRAL_WINDOWS_BUILDER_ENABLED"))
        values["O3CENTRAL_WINDOWS_AGENT_VERSION"] = str(submitted.get("O3CENTRAL_WINDOWS_AGENT_VERSION") or "").strip()
        values = cls.validate(values, config)

        path = cls.arquivo(config)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        encrypted = cls._fernet(config).encrypt(json.dumps(values, separators=(",", ":")).encode("utf-8"))
        fd, temporary = tempfile.mkstemp(prefix=".o3central-settings-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(encrypted)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise

        for key, value in values.items():
            if key == "O3CENTRAL_PKI_PATH":
                value = Path(value)
            config[key] = value
        return values

    @classmethod
    def gerar_valor(cls, key):
        if key == "O3CENTRAL_IDEMPOTENCY_KEY":
            return Fernet.generate_key().decode("ascii")
        if key == "O3CENTRAL_BUILD_ENCRYPTION_KEY":
            return Fernet.generate_key().decode("ascii")
        if key == "O3CENTRAL_BUILD_WORKER_TOKEN":
            return secrets.token_urlsafe(48)
        raise O3CentralSettingsError("Campo não pode ser gerado automaticamente.")
