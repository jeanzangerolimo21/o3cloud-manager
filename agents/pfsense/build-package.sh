#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
RUNTIME_INPUT=${1:-}
OUTPUT_DIR=${2:-"$ROOT/dist"}
VERSION=${O3CENTRAL_PFSENSE_VERSION:-0.1.0}

fail() { echo "[o3central-pkg] ERRO: $*" >&2; exit 1; }

[ "$(uname -s)" = FreeBSD ] || fail "execute em um builder FreeBSD descartável; este host não é FreeBSD."
[ "$(uname -m)" = amd64 ] || fail "o builder deve ser amd64."
case "$(uname -r)" in 14.*) ;; *) fail "prepare o runtime em uma VM descartável FreeBSD 14 amd64." ;; esac
[ "$(id -u)" -ne 0 ] || fail "execute como usuário sem privilégios em uma VM de build isolada."
[ -n "$RUNTIME_INPUT" ] || fail "informe o diretório do runtime FreeBSD privado como primeiro argumento."
[ -d "$RUNTIME_INPUT" ] || fail "diretório do runtime não encontrado."
command -v pkg >/dev/null 2>&1 || fail "pkg não está instalado no builder."
case "$VERSION" in *[!A-Za-z0-9._+-]*|'') fail "versão do pacote inválida." ;; esac

RUNTIME_INPUT=$(realpath "$RUNTIME_INPUT")
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR=$(CDPATH= cd -- "$OUTPUT_DIR" && pwd -P)
PYTHON="$RUNTIME_INPUT/bin/python3.12"
SITE="$RUNTIME_INPUT/lib/python3.12/site-packages"
[ -x "$PYTHON" ] || fail "runtime/bin/python3.12 ausente ou não executável."
[ -f "$RUNTIME_INPUT/lib/python3.12/os.py" ] || fail "stdlib privada do Python 3.12 ausente."
[ -d "$SITE/cryptography" ] || fail "cryptography não está no runtime privado."
[ -d "$SITE/cffi" ] && [ -d "$SITE/pycparser" ] || fail "dependências privadas do cryptography incompletas."
[ -f "$RUNTIME_INPUT/provenance.json" ] || fail "provenance.json do runtime é obrigatório."
[ -d "$RUNTIME_INPUT/licenses" ] || fail "diretório de licenças/notices do runtime é obrigatório."

env PYTHONHOME="$RUNTIME_INPUT" PYTHONPATH="$SITE" \
    LD_LIBRARY_PATH="$RUNTIME_INPUT/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    "$PYTHON" -B -c 'import ssl, cryptography, cffi; from cryptography.hazmat.primitives.asymmetric import ec; ec.generate_private_key(ec.SECP256R1()); print("runtime Python/TLS/cryptography OK", ssl.OPENSSL_VERSION, cryptography.__version__)' \
    || fail "o runtime privado não executa ou falhou no teste criptográfico."

WORK=$(mktemp -d "${TMPDIR:-/tmp}/o3central-pkg.XXXXXX")
trap 'rm -rf "$WORK"' EXIT HUP INT TERM
STAGE="$WORK/root"
META="$WORK/meta"
PREFIX="$STAGE/usr/local"
mkdir -p "$PREFIX/libexec/o3cloudcentral/runtime" \
    "$PREFIX/libexec/o3cloudcentral/app" "$PREFIX/sbin" \
    "$PREFIX/etc/rc.d" "$PREFIX/pkg" \
    "$PREFIX/share/pfSense-pkg-O3CloudCentral" \
    "$PREFIX/share/licenses/O3CloudCentral" "$PREFIX/www" "$META"

cp -Rp "$RUNTIME_INPUT"/. "$PREFIX/libexec/o3cloudcentral/runtime/"
cp -Rp "$RUNTIME_INPUT/licenses"/. "$PREFIX/share/licenses/O3CloudCentral/"
install -m 0755 "$ROOT/../linux/o3central_gateway.py" \
    "$PREFIX/libexec/o3cloudcentral/app/o3central_gateway.py"
env PYTHONHOME="$RUNTIME_INPUT" \
    PYTHONPATH="$PREFIX/libexec/o3cloudcentral/app:$SITE" \
    LD_LIBRARY_PATH="$RUNTIME_INPUT/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    "$PYTHON" -B -c 'import o3central_gateway; print("O3Central gateway module import OK")' \
    || fail "o módulo do gateway não importa no runtime privado."
install -m 0755 "$ROOT/o3central-gateway-wrapper.sh" \
    "$PREFIX/sbin/o3central-gateway"
install -m 0755 "$ROOT/o3central-gateway.rc" \
    "$PREFIX/etc/rc.d/o3central_gateway"
install -m 0644 "$ROOT/o3central-gateway.inc" "$PREFIX/pkg/o3central-gateway.inc"
install -m 0644 "$ROOT/o3central-gateway.xml" "$PREFIX/pkg/o3central-gateway.xml"
install -m 0644 "$ROOT/o3central_gateway_status.php" "$PREFIX/www/o3central_gateway_status.php"
sed "s/%%PKGVERSION%%/$VERSION/g" "$ROOT/info.xml" \
    > "$PREFIX/share/pfSense-pkg-O3CloudCentral/info.xml"

env PYTHONHOME="$RUNTIME_INPUT" PYTHONPATH="$SITE" \
    LD_LIBRARY_PATH="$RUNTIME_INPUT/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    "$PYTHON" -B "$ROOT/build-manifest.py" "$RUNTIME_INPUT" "$PREFIX" "$META" "$VERSION"

pkg create -v -f tzst -m "$META" -p "$META/+PLIST" -r "$STAGE" -o "$OUTPUT_DIR"
PACKAGE="$OUTPUT_DIR/pfSense-pkg-O3CloudCentral-$VERSION.pkg"
[ -f "$PACKAGE" ] || fail "pkg create não produziu o arquivo esperado."
[ "$(dd if="$PACKAGE" bs=4 count=1 2>/dev/null | od -An -tx1 | tr -d ' \n')" = 28b52ffd ] \
    || fail "o pacote gerado não está em formato Zstandard."
echo "[o3central-pkg] Pacote: $PACKAGE"
echo "[o3central-pkg] SHA-256: $(sha256 -q "$PACKAGE")"
echo "[o3central-pkg] Confirme o pacote em VM pfSense de laboratório antes de distribuí-lo."
