import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import SimpleNamespace


class O3CentralArtifactError(ValueError):
    pass


class O3CentralArtifactService:
    MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
    MAX_EXPANDED_BYTES = 300 * 1024 * 1024
    MAX_FILES = 200
    CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
    BUILT_PACKAGE_PATTERN = re.compile(r"^o3central-agent-linux-(\d+(?:\.\d+){2})-[A-Za-z0-9_]+\.tar\.gz$")

    @classmethod
    def pacote_distribuicao(cls):
        raiz_projeto = Path(__file__).resolve().parents[2]
        diretorio = raiz_projeto / "agents" / "linux" / "dist"
        candidatos = []
        for caminho in diretorio.glob("o3central-agent-linux-*.tar.gz"):
            versao = cls.BUILT_PACKAGE_PATTERN.fullmatch(caminho.name)
            if not versao or caminho.is_symlink() or not caminho.is_file():
                continue
            chave_versao = tuple(int(parte) for parte in versao.group(1).split("."))
            candidatos.append((chave_versao, caminho, versao.group(1)))
        if not candidatos:
            return None
        _, caminho, versao = max(candidatos, key=lambda item: item[0])
        digest = hashlib.sha256()
        with caminho.open("rb") as pacote:
            for bloco in iter(lambda: pacote.read(1024 * 1024), b""):
                digest.update(bloco)
        return {"path": caminho, "name": caminho.name, "version": versao,
                "size_bytes": caminho.stat().st_size, "sha256": digest.hexdigest()}

    @classmethod
    def registrar_pacote_distribuicao(cls, diretorio, usuario_email):
        pacote = cls.pacote_distribuicao()
        if not pacote:
            raise O3CentralArtifactError("O pacote Linux incluído não está disponível nesta versão do Manager.")
        existente = next((item for item in cls.listar(diretorio)
                          if item.get("sha256") == pacote["sha256"]), None)
        if existente:
            return existente, False
        with pacote["path"].open("rb") as stream:
            upload = SimpleNamespace(filename=pacote["name"], stream=stream)
            manifesto = cls.registrar_upload(upload, diretorio, usuario_email)
        return manifesto, True

    @classmethod
    def criar_instalador_personalizado(cls, pacote_path, diretorio, ticket_uuid, manager_url, token):
        """Create a ticket-bound Linux archive; its bearer token is never written to the DB or logs."""
        if not manager_url.startswith("https://") or not token or "\n" in token or "\r" in token:
            raise O3CentralArtifactError("URL HTTPS ou token de enrollment inválido para o instalador Linux.")
        pasta = Path(diretorio)
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(pasta, 0o700)
        config = json.dumps({"manager_url": manager_url.rstrip("/"), "ticket": token},
                            ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        members = {}
        try:
            with tarfile.open(pacote_path, "r:gz") as source:
                for member in source.getmembers():
                    name = member.name.removeprefix("./")
                    if member.isfile():
                        stream = source.extractfile(member)
                        if stream is None:
                            raise O3CentralArtifactError("Não foi possível ler um arquivo do pacote Linux.")
                        members[name] = (stream.read(), member.mode & 0o777)
            project_root = Path(__file__).resolve().parents[2]
            linux_sources = project_root / "agents" / "linux"
            for name in ("install.sh", "o3central_agent.py"):
                source_file = linux_sources / name
                if not source_file.is_file() or source_file.is_symlink():
                    raise O3CentralArtifactError("Fontes atualizadas do agente Linux não estão disponíveis.")
                members[name] = (source_file.read_bytes(), 0o755)
            manifest = json.loads(members["manifest.json"][0].decode("utf-8"))
            version_match = re.search(rb'^AGENT_VERSION\s*=\s*"([0-9.]+)"', members["o3central_agent.py"][0], re.MULTILINE)
            if version_match:
                manifest["version"] = version_match.group(1).decode("ascii")
            members[".o3central-enrollment.json"] = (config, 0o600)
            files = sorted(name for name in members if name not in ("manifest.json", "SHA256SUMS"))
            manifest["files"] = files
            members["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8") + b"\n", 0o644)
            sums = "".join(f"{hashlib.sha256(members[name][0]).hexdigest()}  {name}\n" for name in files)
            members["SHA256SUMS"] = (sums.encode("ascii"), 0o644)
        except (OSError, tarfile.TarError, KeyError, ValueError, UnicodeError) as erro:
            if isinstance(erro, O3CentralArtifactError):
                raise
            raise O3CentralArtifactError("Não foi possível preparar o pacote Linux deste ticket.") from erro

        final_path = pasta / f"o3central-agent-linux-{ticket_uuid}.tar.gz"
        fd, temp_path = tempfile.mkstemp(prefix=".linux-ticket-", suffix=".tar.gz", dir=pasta)
        try:
            with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as output:
                for name, (data, mode) in members.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    info.mode = mode
                    output.addfile(info, io.BytesIO(data))
            os.chmod(temp_path, 0o600)
            os.replace(temp_path, final_path)
        except Exception:
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass
            raise
        digest = hashlib.sha256(final_path.read_bytes()).hexdigest()
        return {"path": final_path, "name": final_path.name, "sha256": digest,
                "size_bytes": final_path.stat().st_size, "version": manifest.get("version")}

    @classmethod
    def listar(cls, diretorio):
        pasta = Path(diretorio)
        if not pasta.exists():
            return []
        itens = []
        for manifesto_path in sorted(pasta.glob("*.artifact.json"), reverse=True):
            try:
                manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
                stored_name = manifesto["stored_name"]
                arquivo = pasta / stored_name
                if (Path(stored_name).name == stored_name
                        and arquivo.is_file() and not arquivo.is_symlink()):
                    itens.append({**manifesto, "exists": True})
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        return itens

    @classmethod
    def registrar_upload(cls, file_storage, diretorio, usuario_email):
        nome_original = Path(file_storage.filename or "").name
        if not nome_original.lower().endswith(".tar.gz"):
            raise O3CentralArtifactError("Envie um pacote .tar.gz do agente Linux.")
        pasta = Path(diretorio)
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(pasta, 0o700)
        descritor, temp_name = tempfile.mkstemp(prefix=".upload-", suffix=".tar.gz", dir=pasta)
        digest = hashlib.sha256()
        tamanho = 0
        try:
            with os.fdopen(descritor, "wb") as output:
                while True:
                    bloco = file_storage.stream.read(1024 * 1024)
                    if not bloco:
                        break
                    tamanho += len(bloco)
                    if tamanho > cls.MAX_ARCHIVE_BYTES:
                        raise O3CentralArtifactError("O pacote excede o limite de 100 MiB.")
                    digest.update(bloco)
                    output.write(bloco)
                output.flush()
                os.fsync(output.fileno())
            if not tamanho:
                raise O3CentralArtifactError("O arquivo enviado está vazio.")
            metadados = cls._validar_arquivo(Path(temp_name))
            for existente in cls.listar(pasta):
                if (existente.get("version") == metadados["version"]
                        and existente.get("sha256") != digest.hexdigest()):
                    raise O3CentralArtifactError(
                        "Esta versão já está registrada com outro SHA-256. Gere uma nova versão para substituir o pacote."
                    )
            safe_version = re.sub(r"[^A-Za-z0-9._-]", "_", metadados["version"])
            nome_armazenado = f"o3central-agent-linux-{safe_version}-{digest.hexdigest()[:12]}.tar.gz"
            destino = pasta / nome_armazenado
            if destino.exists():
                os.unlink(temp_name)
            else:
                os.replace(temp_name, destino)
                os.chmod(destino, 0o640)
            manifesto = {
                **metadados,
                "status": "CANDIDATO",
                "original_name": nome_original[:255],
                "stored_name": nome_armazenado,
                "sha256": digest.hexdigest(),
                "size_bytes": tamanho,
                "uploaded_by": usuario_email,
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            }
            caminho_manifesto = pasta / f"{nome_armazenado}.artifact.json"
            cls._atomic_json(caminho_manifesto, manifesto)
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
            with tarfile.open(arquivo, "r:gz") as pacote:
                membros = pacote.getmembers()
                if len(membros) > cls.MAX_FILES:
                    raise O3CentralArtifactError("O pacote contém arquivos demais.")
                total = 0
                por_nome = {}
                for membro in membros:
                    caminho = PurePosixPath(membro.name)
                    if caminho.is_absolute() or ".." in caminho.parts or membro.issym() or membro.islnk() or membro.isdev():
                        raise O3CentralArtifactError("O pacote contém um caminho ou tipo de arquivo inseguro.")
                    if membro.isfile():
                        total += membro.size
                        nome_normalizado = membro.name.removeprefix("./")
                        if nome_normalizado in por_nome:
                            raise O3CentralArtifactError("O pacote contém nomes de arquivo duplicados.")
                        por_nome[nome_normalizado] = membro
                    elif not membro.isdir():
                        raise O3CentralArtifactError("O pacote contém um tipo de arquivo não permitido.")
                if total > cls.MAX_EXPANDED_BYTES:
                    raise O3CentralArtifactError("O conteúdo descompactado excede 300 MiB.")
                manifest_member = por_nome.get("manifest.json")
                checks_member = por_nome.get("SHA256SUMS")
                if not manifest_member or not checks_member:
                    raise O3CentralArtifactError("O pacote precisa conter manifest.json e SHA256SUMS.")
                manifest = json.load(pacote.extractfile(manifest_member))
                if (manifest.get("name") != "o3central-agent-linux"
                        or manifest.get("platform") != "linux"
                        or manifest.get("status") != "CANDIDATO"):
                    raise O3CentralArtifactError("O manifesto não identifica um agente Linux CANDIDATO.")
                sums_data = pacote.extractfile(checks_member).read(1024 * 64).decode("utf-8")
                checksums = {}
                for linha in sums_data.splitlines():
                    achou = cls.CHECKSUM_LINE.fullmatch(linha)
                    if not achou:
                        raise O3CentralArtifactError("SHA256SUMS possui formato inválido.")
                    checksums[achou.group(2).removeprefix("./")] = achou.group(1)
                if not checksums or len(checksums) > cls.MAX_FILES:
                    raise O3CentralArtifactError("SHA256SUMS está vazio ou contém itens demais.")
                arquivos_empacotados = set(por_nome) - {"manifest.json", "SHA256SUMS"}
                if set(checksums) != arquivos_empacotados:
                    raise O3CentralArtifactError("SHA256SUMS não cobre exatamente os arquivos do pacote.")
                arquivos_manifesto = manifest.get("files")
                if not isinstance(arquivos_manifesto, list) or set(arquivos_manifesto) != set(checksums):
                    raise O3CentralArtifactError("A lista de arquivos do manifesto diverge de SHA256SUMS.")
                for nome, checksum in checksums.items():
                    caminho = PurePosixPath(nome)
                    if caminho.is_absolute() or ".." in caminho.parts:
                        raise O3CentralArtifactError("SHA256SUMS contém caminho inseguro.")
                    membro = por_nome.get(nome)
                    if not membro:
                        raise O3CentralArtifactError("SHA256SUMS aponta para arquivo ausente.")
                    hash_arquivo = hashlib.sha256()
                    with pacote.extractfile(membro) as conteudo:
                        for bloco in iter(lambda: conteudo.read(1024 * 1024), b""):
                            hash_arquivo.update(bloco)
                    if hash_arquivo.hexdigest() != checksum:
                        raise O3CentralArtifactError(f"Checksum inválido para {nome}.")
                return {
                    "name": manifest["name"], "version": str(manifest["version"]),
                    "platform": "linux", "architecture": str(manifest["architecture"]),
                    "source_commit": str(manifest.get("source_commit", "unknown"))[:80],
                    "protocol_min": int(manifest.get("protocol_min", 1)),
                    "protocol_max": int(manifest.get("protocol_max", 1)),
                }
        except (tarfile.TarError, OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as erro:
            if isinstance(erro, O3CentralArtifactError):
                raise
            raise O3CentralArtifactError("Arquivo tar.gz ou manifesto inválido.") from erro

    @staticmethod
    def _atomic_json(path, data):
        descritor, temporario = tempfile.mkstemp(prefix=".manifest-", dir=path.parent)
        try:
            with os.fdopen(descritor, "w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporario, 0o640)
            os.replace(temporario, path)
        except Exception:
            try:
                os.unlink(temporario)
            except FileNotFoundError:
                pass
            raise
