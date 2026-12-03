#!/bin/sh
set -eu
umask 077

fail() { echo "[o3central-runtime] ERRO: $*" >&2; exit 1; }
case "$(uname -s):$(uname -m):$(uname -r)" in
    FreeBSD:amd64:14.*) ;;
    *) fail "execute somente em uma VM FreeBSD 14 amd64 descartável." ;;
esac
[ "$(id -u)" -eq 0 ] || fail "execute como root na VM de build descartável."
command -v pkg >/dev/null 2>&1 || fail "pkg ainda não está instalado."
command -v ldd >/dev/null 2>&1 || fail "ldd não está disponível."
command -v file >/dev/null 2>&1 || fail "file não está disponível."

OUTPUT=${1:-/root/o3central-pfsense-runtime}
OUTPUT_PARENT=$(dirname "$OUTPUT")
mkdir -p "$OUTPUT_PARENT"
OUTPUT_PARENT=$(CDPATH= cd -- "$OUTPUT_PARENT" && pwd -P)
OUTPUT="$OUTPUT_PARENT/$(basename "$OUTPUT")"
[ ! -e "$OUTPUT" ] && [ ! -L "$OUTPUT" ] || fail "o destino já existe: $OUTPUT"

pkg install -y python312 py312-cryptography
mkdir -p /usr/local/etc/pkg/repos
cat > /usr/local/etc/pkg/repos/FreeBSD15.conf <<'EOF'
FreeBSD15: {
  url: "pkg+https://pkg.FreeBSD.org/FreeBSD:15:amd64/quarterly",
  mirror_type: "srv",
  signature_type: "fingerprints",
  fingerprints: "/usr/share/keys/pkg",
  enabled: yes
}
EOF

# Use the signed FreeBSD 15 quarterly catalog to fetch the ABI 14 compatibility
# package without installing it into this FreeBSD 14 builder.
pkg -o ABI=FreeBSD:15:amd64 -o OSVERSION=1501000 update -r FreeBSD15
pkg -o ABI=FreeBSD:15:amd64 -o OSVERSION=1501000 fetch -r FreeBSD15 -y compat14x-amd64
COMPAT_PKG=
for candidate in /var/cache/pkg/compat14x-amd64-*.pkg; do
    case "$candidate" in *'~'*) continue ;; esac
    COMPAT_PKG=$candidate
    break
done
[ -n "$COMPAT_PKG" ] && [ -f "$COMPAT_PKG" ] || fail "pacote compat14x-amd64 assinado não encontrado no cache."
COMPAT_VERSION=${COMPAT_PKG##*/compat14x-amd64-}
COMPAT_VERSION=${COMPAT_VERSION%.pkg}
COMPAT_SHA=$(sha256 -q "$COMPAT_PKG")

WORK=$(mktemp -d /tmp/o3central-runtime.XXXXXX)
trap 'rm -rf "$WORK"' EXIT HUP INT TERM
RUNTIME="$WORK/runtime"
mkdir -p "$RUNTIME/bin" "$RUNTIME/lib/python3.12" "$RUNTIME/lib" \
    "$RUNTIME/licenses"
install -m 0755 /usr/local/bin/python3.12 "$RUNTIME/bin/python3.12"
cp -Rp /usr/local/lib/python3.12/. "$RUNTIME/lib/python3.12/"
for library in /usr/local/lib/libpython3.12.so*; do
    [ -e "$library" ] || continue
    cp -p "$library" "$RUNTIME/lib/"
done

for library in libcrypto.so.30 libssl.so.30 libmd.so.6 libutil.so.9; do
    member="/usr/local/lib/compat/$library"
    tar -xOf "$COMPAT_PKG" "$member" > "$RUNTIME/lib/$library" \
        || fail "biblioteca ausente em compat14x: $library"
    chmod 0755 "$RUNTIME/lib/$library"
done

# Copy dynamic dependencies shipped under /usr/local into the private runtime.
# Base system libraries remain provided by FreeBSD; compat14x supplies the ABI
# 14 libraries that later FreeBSD majors no longer provide under those names.
for pass in 1 2 3; do
    objects="$RUNTIME/bin/python3.12 $(find "$RUNTIME/lib" -type f -name '*.so*' -print)"
    for object in $objects; do
        file -b "$object" | grep -q 'ELF' || continue
        dependencies=$(env LD_LIBRARY_PATH="$RUNTIME/lib" ldd "$object" | \
            awk '$2 == "=>" && $3 ~ /^\/usr\/local\// {print $3}')
        for dependency in $dependencies; do
            [ -f "$dependency" ] || fail "dependência FreeBSD não encontrada: $dependency"
            destination="$RUNTIME/lib/$(basename "$dependency")"
            if [ -e "$destination" ]; then
                [ "$(sha256 -q "$dependency")" = "$(sha256 -q "$destination")" ] \
                    || fail "colisão de biblioteca no runtime: $(basename "$dependency")"
            else
                cp -pL "$dependency" "$destination"
            fi
        done
    done
done

packages="python312 py312-cryptography py312-cffi py312-pycparser expat gettext-runtime indexinfo libffi mpdecimal readline"
for license_file in $(pkg info -l $packages | awk '/\/share\/licenses\// {print $1}'); do
    [ -f "$license_file" ] || continue
    relative=${license_file#*/usr/local/share/licenses/}
    mkdir -p "$RUNTIME/licenses/$(dirname "$relative")"
    cp -pL "$license_file" "$RUNTIME/licenses/$relative"
done
[ -n "$(find "$RUNTIME/licenses" -type f -print -quit)" ] \
    || fail "não foram encontradas licenças dos pacotes do runtime."

env PYTHONHOME="$RUNTIME" \
    PYTHONPATH="$RUNTIME/lib/python3.12/site-packages" \
    LD_LIBRARY_PATH="$RUNTIME/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    "$RUNTIME/bin/python3.12" -B -c \
    'import ssl, cryptography, cffi; from cryptography.hazmat.primitives.asymmetric import ec; ec.generate_private_key(ec.SECP256R1()); print("Python", __import__("sys").version.split()[0], "OpenSSL", ssl.OPENSSL_VERSION, "cryptography", cryptography.__version__, "cffi", cffi.__version__)' \
    || fail "runtime isolado falhou no teste Python/TLS/cryptography."

pkg query '%n %v %o' $packages > "$WORK/freebsd-packages.txt"
COMPAT_VERSION="$COMPAT_VERSION" COMPAT_SHA="$COMPAT_SHA" \
    PACKAGE_LIST="$WORK/freebsd-packages.txt" RUNTIME="$RUNTIME" \
    /usr/local/bin/python3.12 -B - <<'PY'
import json
import os
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

runtime = Path(os.environ["RUNTIME"])
packages = Path(os.environ["PACKAGE_LIST"]).read_text(encoding="utf-8").splitlines()
provenance = {
    "schema": 1,
    "product": "O3Cloud Central Gateway",
    "abi": "FreeBSD:14:amd64",
    "python": "3.12",
    "python_version": platform.python_version(),
    "cryptography_version": subprocess.check_output(
        [str(runtime / "bin/python3.12"), "-B", "-c", "import cryptography; print(cryptography.__version__)"],
        env={**os.environ, "PYTHONHOME": str(runtime),
             "PYTHONPATH": str(runtime / "lib/python3.12/site-packages"),
             "LD_LIBRARY_PATH": str(runtime / "lib"), "PYTHONNOUSERSITE": "1"},
        text=True,
    ).strip(),
    "freebsd_packages": packages,
    "compatibility_package": {
        "name": "compat14x-amd64",
        "version": os.environ["COMPAT_VERSION"],
        "sha256": os.environ["COMPAT_SHA"],
        "repository": "https://pkg.freebsd.org/FreeBSD:15:amd64/quarterly",
        "signature_verified_by_pkg": True,
    },
    "supported_freebsd_majors_target": [14, 15, 16],
    "tested_freebsd_majors": [14],
    "built_at": datetime.now(timezone.utc).isoformat(),
}
(runtime / "provenance.json").write_text(
    json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
PY

mv "$RUNTIME" "$OUTPUT"
rm -f "$WORK/freebsd-packages.txt"
rmdir "$WORK"
trap - EXIT HUP INT TERM
echo "[o3central-runtime] Runtime criado: $OUTPUT"
echo "[o3central-runtime] Compat14x SHA-256: $COMPAT_SHA"
du -sh "$OUTPUT"
