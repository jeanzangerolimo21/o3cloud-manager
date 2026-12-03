import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


class O3CentralPkiError(RuntimeError):
    pass


class O3CentralPkiService:
    CA_VALID_DAYS = 5 * 365
    IDENTITY_VALID_DAYS = 180

    @classmethod
    def inicializar_ca(cls, diretorio):
        pasta = Path(diretorio)
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(pasta, 0o700)
        key_path = pasta / "ca.key"
        cert_path = pasta / "ca.crt"
        if key_path.exists() or cert_path.exists():
            raise O3CentralPkiError("A CA O3Central já existe; a inicialização não sobrescreve arquivos.")

        chave = ec.generate_private_key(ec.SECP256R1())
        agora = datetime.now(timezone.utc)
        nome = x509.Name([
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "O3Cloud"),
            x509.NameAttribute(NameOID.COMMON_NAME, "O3Central Operational Root CA"),
        ])
        certificado = (
            x509.CertificateBuilder()
            .subject_name(nome)
            .issuer_name(nome)
            .public_key(chave.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(agora - timedelta(minutes=5))
            .not_valid_after(agora + timedelta(days=cls.CA_VALID_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(chave.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(chave.public_key()), critical=False)
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True,
                crl_sign=True, encipher_only=None, decipher_only=None,
            ), critical=True)
            .sign(chave, hashes.SHA256())
        )
        chave_pem = chave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cert_pem = certificado.public_bytes(serialization.Encoding.PEM)
        chave_criada = False
        try:
            cls._gravar_novo(key_path, chave_pem, 0o600)
            chave_criada = True
            cls._gravar_novo(cert_path, cert_pem, 0o644)
        except Exception:
            if chave_criada and not cert_path.exists():
                key_path.unlink(missing_ok=True)
            raise
        return cls._metadados_certificado(certificado)

    @classmethod
    def carregar_ca(cls, diretorio):
        pasta = Path(diretorio)
        key_path = pasta / "ca.key"
        cert_path = pasta / "ca.crt"
        if not key_path.is_file() or not cert_path.is_file():
            raise O3CentralPkiError("CA O3Central não inicializada.")
        modo = stat.S_IMODE(key_path.stat().st_mode)
        if modo & 0o077:
            raise O3CentralPkiError("A chave da CA deve possuir permissão 0600.")
        try:
            chave = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            certificado = x509.load_pem_x509_certificate(cert_path.read_bytes())
        except (ValueError, TypeError) as erro:
            raise O3CentralPkiError("Material da CA O3Central inválido.") from erro
        if not isinstance(chave, ec.EllipticCurvePrivateKey) or not isinstance(chave.curve, ec.SECP256R1):
            raise O3CentralPkiError("A chave da CA deve usar ECDSA P-256.")
        if chave.public_key().public_numbers() != certificado.public_key().public_numbers():
            raise O3CentralPkiError("A chave privada não corresponde ao certificado da CA.")
        if certificado.not_valid_after_utc <= datetime.now(timezone.utc):
            raise O3CentralPkiError("O certificado da CA está expirado.")
        return chave, certificado

    @classmethod
    def emitir_identidade(cls, diretorio, public_key_pem, identidade_uuid, tipo):
        if tipo not in ("gateway", "agent"):
            raise O3CentralPkiError("Tipo de identidade inválido.")
        try:
            public_key = serialization.load_pem_public_key(str(public_key_pem or "").encode("utf-8"))
        except (ValueError, TypeError) as erro:
            raise O3CentralPkiError("Chave pública inválida.") from erro
        if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.SECP256R1):
            raise O3CentralPkiError("A chave pública deve usar ECDSA P-256.")
        ca_key, ca_cert = cls.carregar_ca(diretorio)
        agora = datetime.now(timezone.utc)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"o3central-{tipo}-{identidade_uuid}")])
        certificado = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(ca_cert.subject)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(agora - timedelta(minutes=5))
            .not_valid_after(agora + timedelta(days=cls.IDENTITY_VALID_DAYS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:o3central:{tipo}:{identidade_uuid}")
            ]), critical=False)
            .add_extension(
                x509.ExtendedKeyUsage(
                    [ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]
                    if tipo == "gateway" else [ExtendedKeyUsageOID.CLIENT_AUTH]
                ),
                critical=False,
            )
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=None, decipher_only=None,
            ), critical=True)
            .sign(ca_key, hashes.SHA256())
        )
        return {
            **cls._metadados_certificado(certificado),
            "public_key_fingerprint": cls._fingerprint_public_key(public_key),
            "certificate_pem": certificado.public_bytes(serialization.Encoding.PEM).decode("ascii"),
            "ca_certificate_pem": ca_cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        }

    @staticmethod
    def criptografar_resposta(chave_fernet, conteudo):
        if not chave_fernet:
            raise O3CentralPkiError("O3CENTRAL_IDEMPOTENCY_KEY não configurada.")
        try:
            return Fernet(chave_fernet.encode("ascii")).encrypt(conteudo)
        except (ValueError, TypeError) as erro:
            raise O3CentralPkiError("O3CENTRAL_IDEMPOTENCY_KEY inválida.") from erro

    @staticmethod
    def descriptografar_resposta(chave_fernet, conteudo):
        if not chave_fernet:
            raise O3CentralPkiError("O3CENTRAL_IDEMPOTENCY_KEY não configurada.")
        try:
            return Fernet(chave_fernet.encode("ascii")).decrypt(conteudo)
        except (InvalidToken, ValueError, TypeError) as erro:
            raise O3CentralPkiError("Resposta idempotente inválida ou chave incorreta.") from erro

    @staticmethod
    def _metadados_certificado(certificado):
        return {
            "fingerprint": certificado.fingerprint(hashes.SHA256()).hex(),
            "serial": str(certificado.serial_number),
            "not_valid_after": certificado.not_valid_after_utc,
        }

    @staticmethod
    def _fingerprint_public_key(public_key):
        der = public_key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        digest = hashes.Hash(hashes.SHA256())
        digest.update(der)
        return digest.finalize().hex()

    @staticmethod
    def _gravar_novo(caminho, conteudo, modo):
        descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modo)
        try:
            with os.fdopen(descritor, "wb") as arquivo:
                arquivo.write(conteudo)
                arquivo.flush()
                os.fsync(arquivo.fileno())
        except Exception:
            Path(caminho).unlink(missing_ok=True)
            raise
