#!/usr/bin/env python3
"""Validate the private runtime tree and write FreeBSD pkg metadata."""

import json
import os
from pathlib import Path
import re
import sys


def fail(message):
    raise SystemExit(f"[o3central-pkg] ERRO: {message}")


def validate_links(root):
    root = root.resolve(strict=True)
    for current, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            candidate = Path(current, name)
            if candidate.is_symlink():
                try:
                    resolved = candidate.resolve(strict=True)
                except (OSError, RuntimeError):
                    fail(f"link quebrado ou circular no runtime: {candidate}")
                if not resolved.is_relative_to(root):
                    fail(f"link do runtime escapa do bundle: {candidate}")


def main():
    if len(sys.argv) != 5:
        fail("uso: build-manifest.py RUNTIME PREFIX METADATA VERSION")
    runtime, prefix, metadata = map(Path, sys.argv[1:4])
    version = sys.argv[4]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,39}", version):
        fail("versão do pacote inválida")
    validate_links(runtime)
    try:
        provenance = json.loads((runtime / "provenance.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        fail("provenance.json do runtime é inválido")
    compatibility = provenance.get("compatibility_package", {})
    if not isinstance(compatibility, dict):
        fail("proveniência do compat14x inválida")
    if (provenance.get("abi") != "FreeBSD:14:amd64"
            or provenance.get("python") != "3.12"
            or provenance.get("supported_freebsd_majors_target") != [14, 15, 16]
            or provenance.get("tested_freebsd_majors") != [14]
            or compatibility.get("name") != "compat14x-amd64"
            or not re.fullmatch(r"[0-9a-f]{64}", str(compatibility.get("sha256", "")))):
        fail("runtime não comprova FreeBSD 14/15/16 e compatibilidade ABI 14")
    prefix.mkdir(parents=True, exist_ok=True)
    metadata.mkdir(parents=True, exist_ok=True)
    entries = []
    for path in sorted(prefix.rglob("*")):
        if path.is_symlink() or path.is_file():
            entries.append(path.relative_to(prefix).as_posix())
    if not entries:
        fail("árvore de staging do pacote vazia")

    scripts = {
        "pre-install": (
            'case "${PKG_ROOTDIR:-/}" in ""|/) ;; *) exit 0 ;; esac\n'
            'case "$(uname -s):$(uname -m):$(uname -r)" in '
            'FreeBSD:amd64:14.*|FreeBSD:amd64:15.*|FreeBSD:amd64:16.*) ;; '
            '*) echo "O3Cloud Central requer FreeBSD amd64 14, 15 ou 16." >&2; exit 1 ;; esac\n'
        ),
        "post-install": (
            'case "${PKG_ROOTDIR:-/}" in ""|/) ;; *) exit 0 ;; esac\n'
            'exec /usr/local/bin/php -f /etc/rc.packages '
            'pfSense-pkg-O3CloudCentral POST-INSTALL\n'
        ),
        "pre-deinstall": (
            'case "${PKG_ROOTDIR:-/}" in ""|/) ;; *) exit 0 ;; esac\n'
            'exec /usr/local/bin/php -f /etc/rc.packages '
            'pfSense-pkg-O3CloudCentral DEINSTALL\n'
        ),
        "post-deinstall": (
            'case "${PKG_ROOTDIR:-/}" in ""|/) ;; *) exit 0 ;; esac\n'
            'exec /usr/local/bin/php -f /etc/rc.packages '
            'pfSense-pkg-O3CloudCentral POST-DEINSTALL\n'
        ),
    }
    manifest = {
        "name": "pfSense-pkg-O3CloudCentral",
        "version": version,
        "origin": "net/o3cloudcentral",
        "comment": "O3Cloud Central gateway TCP/TLS",
        "desc": "Gateway privado O3Cloud Central para pfSense CE.",
        "maintainer": "O3Cloud Central <contato@o3cloud.com.br>",
        "www": "https://o3cloud.com.br/",
        "prefix": "/usr/local",
        "arch": "freebsd:*:x86:64",
        "abi": "FreeBSD:*:amd64",
        "categories": ["net"],
        "scripts": scripts,
    }
    (metadata / "+MANIFEST").write_text(
        json.dumps(manifest, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    (metadata / "+PLIST").write_text("\n".join(entries) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
