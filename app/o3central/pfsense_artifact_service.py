import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


class O3CentralPfsenseArtifactError(ValueError):
    pass


class O3CentralPfsenseArtifactService:
    MAX_BYTES = 350 * 1024 * 1024
    BUILT_PACKAGE_PATTERN = re.compile(
        r"^pfSense-pkg-O3CloudCentral-(\d+(?:\.\d+){2})\.pkg$"
    )

    @classmethod
    def pacote_distribuicao(cls):
        raiz_projeto = Path(__file__).resolve().parents[2]
        diretorio = raiz_projeto / "agents" / "pfsense" / "dist"
        candidatos = []
        for caminho in diretorio.glob("pfSense-pkg-O3CloudCentral-*.pkg"):
            versao = cls.BUILT_PACKAGE_PATTERN.fullmatch(caminho.name)
            if not versao or caminho.is_symlink() or not caminho.is_file():
                continue
            chave_versao = tuple(int(parte) for parte in versao.group(1).split("."))
            candidatos.append((chave_versao, caminho, versao.group(1)))
        if not candidatos:
            return None
        _, caminho, versao = max(candidatos, key=lambda item: item[0])
        with caminho.open("rb") as pacote:
            if pacote.read(4) != bytes.fromhex("28b52ffd"):
                return None
        digest = hashlib.sha256()
        with caminho.open("rb") as pacote:
            for bloco in iter(lambda: pacote.read(1024 * 1024), b""):
                digest.update(bloco)
        return {
            "path": caminho,
            "name": caminho.name,
            "version": versao,
            "size_bytes": caminho.stat().st_size,
            "sha256": digest.hexdigest(),
        }

    @classmethod
    def registrar_pacote_distribuicao(cls, diretorio, enviado_por):
        pacote = cls.pacote_distribuicao()
        if not pacote:
            raise O3CentralPfsenseArtifactError("O pacote de laboratório não está disponível nesta versão do Manager.")
        existente = cls.buscar_sha(pacote["sha256"], diretorio)
        if existente:
            return existente, False
        with pacote["path"].open("rb") as stream:
            upload = SimpleNamespace(filename=pacote["name"], stream=stream)
            manifesto = cls.registrar_upload(upload, pacote["version"], diretorio, enviado_por)
        return manifesto, True

    @classmethod
    def listar(cls, diretorio):
        pasta = Path(diretorio)
        if not pasta.exists():
            return []
        artifacts = []
        for sidecar in sorted(pasta.glob("*.pfsense.json"), reverse=True):
            try:
                metadata = json.loads(sidecar.read_text(encoding="utf-8"))
                name = metadata["stored_name"]
                archive = pasta / name
                if Path(name).name == name and archive.is_file() and not archive.is_symlink():
                    artifacts.append(metadata)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        return sorted(artifacts, key=lambda item: item.get("uploaded_at", ""), reverse=True)

    @classmethod
    def registrar_upload(cls, file_storage, version, directory, uploaded_by):
        original = Path(file_storage.filename or "").name
        version = str(version or "").strip()
        if not original.lower().endswith(".pkg"):
            raise O3CentralPfsenseArtifactError("Envie o pacote nativo pfSense com extensão .pkg.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,39}", version):
            raise O3CentralPfsenseArtifactError("Versão do pacote inválida.")
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
        fd, temp_name = tempfile.mkstemp(prefix=".pfsense-", suffix=".pkg", dir=folder)
        digest, size, prefix = hashlib.sha256(), 0, b""
        try:
            with os.fdopen(fd, "wb") as output:
                while True:
                    block = file_storage.stream.read(1024 * 1024)
                    if not block:
                        break
                    if len(prefix) < 4:
                        prefix += block[:4 - len(prefix)]
                    size += len(block)
                    if size > cls.MAX_BYTES:
                        raise O3CentralPfsenseArtifactError("Pacote excede o limite de 350 MiB.")
                    digest.update(block)
                    output.write(block)
                output.flush()
                os.fsync(output.fileno())
            if not size:
                raise O3CentralPfsenseArtifactError("O arquivo enviado está vazio.")
            if prefix != bytes.fromhex("28b52ffd"):
                raise O3CentralPfsenseArtifactError("O arquivo não tem o formato compactado Zstandard esperado de um pacote FreeBSD.")
            sha = digest.hexdigest()
            for existente in cls.listar(folder):
                if existente.get("version") == version and existente.get("sha256") != sha:
                    raise O3CentralPfsenseArtifactError(
                        "Esta versão já está registrada com outro SHA-256. Gere uma nova versão para substituir o pacote."
                    )
            stored_name = f"o3central-pfsense-{version}-{sha[:12]}.pkg"
            target = folder / stored_name
            if target.exists():
                os.unlink(temp_name)
            else:
                os.replace(temp_name, target)
                os.chmod(target, 0o640)
            metadata = {
                "name": "o3central-gateway-pfsense", "version": version,
                "platform": "pfsense", "architecture": "amd64",
                "status": "CANDIDATO", "stored_name": stored_name,
                "original_name": original[:255], "sha256": sha,
                "size_bytes": size, "uploaded_by": uploaded_by,
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            }
            cls._atomic_json(folder / f"{stored_name}.pfsense.json", metadata)
            return metadata
        except Exception:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    @classmethod
    def buscar_sha(cls, sha256, directory):
        if not re.fullmatch(r"[0-9a-f]{64}", str(sha256 or "")):
            return None
        return next((item for item in cls.listar(directory) if item.get("sha256") == sha256), None)

    @staticmethod
    def _atomic_json(path, data):
        fd, temporary = tempfile.mkstemp(prefix=".metadata-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o640)
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
