import hashlib
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from app.o3central.artifact_service import O3CentralArtifactService


class O3CentralWindowsArtifactError(ValueError):
    pass


class O3CentralWindowsArtifactService:
    MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
    MAX_EXPANDED_BYTES = 300 * 1024 * 1024
    MAX_FILES = 300
    CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
    BUILT_PACKAGE_PATTERN = re.compile(
        r"^o3central-agent-windows-setup-(\d+(?:\.\d+){2})-x86_64\.exe$"
    )

    @classmethod
    def pacote_distribuicao(cls):
        diretorio = Path(__file__).resolve().parents[2] / "agents" / "windows" / "dist"
        candidatos = []
        for caminho in diretorio.glob("o3central-agent-windows-setup-*.exe"):
            versao = cls.BUILT_PACKAGE_PATTERN.fullmatch(caminho.name)
            if not versao or caminho.is_symlink() or not caminho.is_file():
                continue
            manifest_path = Path(f"{caminho}.manifest.json")
            if manifest_path.is_symlink() or not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if (manifest.get("name") != "o3central-agent-windows-setup"
                    or manifest.get("platform") != "windows"
                    or manifest.get("architecture") != "x86_64"
                    or manifest.get("format") != "exe"
                    or manifest.get("version") != versao.group(1)
                    or manifest.get("original_name") != caminho.name
                    or manifest.get("status") != "CANDIDATO"):
                continue
            chave = tuple(int(parte) for parte in versao.group(1).split("."))
            candidatos.append((chave, caminho, versao.group(1), manifest))
        if not candidatos:
            return None
        _, caminho, versao, manifest = max(candidatos, key=lambda item: item[0])
        digest = hashlib.sha256()
        with caminho.open("rb") as stream:
            dos_header = stream.read(64)
            if len(dos_header) != 64 or dos_header[:2] != b"MZ":
                return None
            pe_offset = int.from_bytes(dos_header[0x3C:0x40], "little")
            if pe_offset < 64 or pe_offset > caminho.stat().st_size - 4:
                return None
            stream.seek(pe_offset)
            if stream.read(4) != b"PE\0\0":
                return None
            stream.seek(0)
            for bloco in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(bloco)
        if manifest.get("sha256") != digest.hexdigest() or manifest.get("size_bytes") != caminho.stat().st_size:
            return None
        return {"path": caminho, "name": caminho.name, "version": versao,
                "size_bytes": caminho.stat().st_size, "sha256": digest.hexdigest(),
                "manifest": manifest}

    @classmethod
    def listar_candidatos_registrados(cls, diretorio):
        candidatos = [
            item for item in O3CentralArtifactService.listar(diretorio)
            if item.get("name") == "o3central-agent-windows-setup"
            and item.get("platform") == "windows"
            and item.get("format") == "exe"
            and item.get("status") == "CANDIDATO"
            and re.fullmatch(r"\d+(?:\.\d+){2}", str(item.get("version", "")))
        ]
        return sorted(
            candidatos,
            key=lambda item: tuple(int(parte) for parte in item["version"].split(".")),
            reverse=True,
        )

    @classmethod
    def registrar_pacote_distribuicao(cls, diretorio, usuario_email):
        pacote = cls.pacote_distribuicao()
        if not pacote:
            raise O3CentralWindowsArtifactError("O pacote Windows não está incluído nesta versão do Manager.")
        artefatos_existentes = [
            item for item in O3CentralArtifactService.listar(diretorio)
            if item.get("name") == "o3central-agent-windows-setup"
        ]
        existente = next((item for item in artefatos_existentes
                          if item.get("sha256") == pacote["sha256"]), None)
        if existente:
            return existente, False
        if any(item.get("version") == pacote["version"] for item in artefatos_existentes):
            raise O3CentralWindowsArtifactError(
                "Esta versão do instalador já está registrada com outro SHA-256. Gere uma nova versão."
            )
        return cls._registrar_exe_distribuicao(pacote, diretorio, usuario_email), True

    @classmethod
    def _registrar_exe_distribuicao(cls, pacote, diretorio, usuario_email):
        folder = Path(diretorio)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
        digest = hashlib.sha256()
        fd, temp_name = tempfile.mkstemp(prefix=".windows-setup-", suffix=".exe", dir=folder)
        size = 0
        try:
            with os.fdopen(fd, "wb") as output, pacote["path"].open("rb") as source:
                while True:
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    size += len(block)
                    if size > cls.MAX_ARCHIVE_BYTES:
                        raise O3CentralWindowsArtifactError("O instalador Windows excede 100 MiB.")
                    digest.update(block)
                    output.write(block)
                output.flush()
                os.fsync(output.fileno())
            sha = digest.hexdigest()
            if sha != pacote["sha256"]:
                raise O3CentralWindowsArtifactError("O SHA-256 do instalador Windows mudou durante o registro.")
            manifest = pacote["manifest"]
            stored_name = f"o3central-agent-windows-setup-{pacote['version']}-{sha[:12]}.exe"
            target = folder / stored_name
            if target.exists():
                os.unlink(temp_name)
            else:
                os.replace(temp_name, target)
                os.chmod(target, 0o640)
            metadata = {
                "name": "o3central-agent-windows-setup", "version": pacote["version"],
                "platform": "windows", "format": "exe", "architecture": "x86_64",
                "status": "CANDIDATO", "stored_name": stored_name,
                "original_name": pacote["name"], "sha256": sha, "size_bytes": size,
                "source_commit": str(manifest.get("source_commit", "unknown"))[:80],
                "protocol_min": int(manifest.get("protocol_min", 1)),
                "protocol_max": int(manifest.get("protocol_max", 1)),
                "uploaded_by": usuario_email, "uploaded_at": datetime.now(timezone.utc).isoformat(),
            }
            O3CentralArtifactService._atomic_json(folder / f"{stored_name}.artifact.json", metadata)
            return metadata
        except Exception:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    @classmethod
    def registrar_upload(cls, file_storage, diretorio, usuario_email):
        original = Path(file_storage.filename or "").name
        if not original.lower().endswith(".zip"):
            raise O3CentralWindowsArtifactError("Envie o instalador Windows em formato .zip.")
        folder = Path(diretorio)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
        fd, temp_name = tempfile.mkstemp(prefix=".windows-", suffix=".zip", dir=folder)
        digest, tamanho = hashlib.sha256(), 0
        try:
            with os.fdopen(fd, "wb") as output:
                while True:
                    bloco = file_storage.stream.read(1024 * 1024)
                    if not bloco:
                        break
                    tamanho += len(bloco)
                    if tamanho > cls.MAX_ARCHIVE_BYTES:
                        raise O3CentralWindowsArtifactError("O pacote Windows excede 100 MiB.")
                    digest.update(bloco)
                    output.write(bloco)
                output.flush()
                os.fsync(output.fileno())
            if not tamanho:
                raise O3CentralWindowsArtifactError("O pacote Windows está vazio.")
            metadados = cls._validar_arquivo(Path(temp_name))
            sha = digest.hexdigest()
            for existente in O3CentralArtifactService.listar(folder):
                if existente.get("platform") == "windows" and existente.get("version") == metadados["version"] and existente.get("sha256") != sha:
                    raise O3CentralWindowsArtifactError(
                        "Esta versão já está registrada com outro SHA-256. Gere uma nova versão para substituir o pacote."
                    )
            safe_version = re.sub(r"[^A-Za-z0-9._-]", "_", metadados["version"])
            stored_name = f"o3central-agent-windows-{safe_version}-{sha[:12]}.zip"
            target = folder / stored_name
            if target.exists():
                os.unlink(temp_name)
            else:
                os.replace(temp_name, target)
                os.chmod(target, 0o640)
            manifesto = {
                **metadados, "status": "CANDIDATO", "original_name": original[:255],
                "stored_name": stored_name, "sha256": sha, "size_bytes": tamanho,
                "uploaded_by": usuario_email, "uploaded_at": datetime.now(timezone.utc).isoformat(),
            }
            O3CentralArtifactService._atomic_json(folder / f"{stored_name}.artifact.json", manifesto)
            return manifesto
        except Exception:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    @classmethod
    def _validar_arquivo(cls, arquivo):
        try:
            with zipfile.ZipFile(arquivo, "r") as pacote:
                infos = pacote.infolist()
                if len(infos) > cls.MAX_FILES:
                    raise O3CentralWindowsArtifactError("O pacote contém arquivos demais.")
                membros = {}
                total = 0
                for info in infos:
                    caminho = PurePosixPath(info.filename)
                    modo = info.external_attr >> 16
                    tipo = modo & 0o170000
                    if (caminho.is_absolute() or ".." in caminho.parts or "\\" in info.filename
                            or any(":" in parte for parte in caminho.parts)
                            or (tipo not in (0, 0o100000, 0o040000))):
                        raise O3CentralWindowsArtifactError("O ZIP contém caminho ou tipo de arquivo inseguro.")
                    if info.is_dir():
                        continue
                    nome = info.filename.removeprefix("./")
                    if nome in membros:
                        raise O3CentralWindowsArtifactError("O ZIP contém arquivos duplicados.")
                    total += info.file_size
                    membros[nome] = info
                if total > cls.MAX_EXPANDED_BYTES:
                    raise O3CentralWindowsArtifactError("O conteúdo descompactado excede 300 MiB.")
                manifest_info = membros.get("manifest.json")
                sums_info = membros.get("SHA256SUMS")
                if not manifest_info or not sums_info:
                    raise O3CentralWindowsArtifactError("O ZIP precisa conter manifest.json e SHA256SUMS.")
                manifest = json.loads(pacote.read(manifest_info).decode("utf-8"))
                if (manifest.get("name") != "o3central-agent-windows"
                        or manifest.get("platform") != "windows"
                        or manifest.get("status") != "CANDIDATO"):
                    raise O3CentralWindowsArtifactError("O manifesto não identifica um agente Windows CANDIDATO.")
                lines = pacote.read(sums_info).decode("utf-8").splitlines()
                checksums = {}
                for line in lines:
                    match = cls.CHECKSUM_LINE.fullmatch(line)
                    if not match:
                        raise O3CentralWindowsArtifactError("SHA256SUMS possui formato inválido.")
                    checksums[match.group(2).removeprefix("./")] = match.group(1)
                packed_files = set(membros) - {"manifest.json", "SHA256SUMS"}
                if (not checksums or set(checksums) != packed_files
                        or not isinstance(manifest.get("files"), list)
                        or set(manifest["files"]) != set(checksums)):
                    raise O3CentralWindowsArtifactError("Manifesto e SHA256SUMS não cobrem os arquivos do pacote.")
                for nome, expected in checksums.items():
                    if hashlib.sha256(pacote.read(membros[nome])).hexdigest() != expected:
                        raise O3CentralWindowsArtifactError(f"Checksum inválido para {nome}.")
                return {
                    "name": manifest["name"], "version": str(manifest["version"]),
                    "platform": "windows", "architecture": str(manifest["architecture"]),
                    "source_commit": str(manifest.get("source_commit", "unknown"))[:80],
                    "protocol_min": int(manifest.get("protocol_min", 1)),
                    "protocol_max": int(manifest.get("protocol_max", 1)),
                }
        except (zipfile.BadZipFile, OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as erro:
            if isinstance(erro, O3CentralWindowsArtifactError):
                raise
            raise O3CentralWindowsArtifactError("Arquivo ZIP ou manifesto Windows inválido.") from erro
