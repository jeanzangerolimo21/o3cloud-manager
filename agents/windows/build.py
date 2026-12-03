#!/usr/bin/env python3
"""Build the generic, unsigned O3Cloud Central Windows lab installer ZIP."""

import hashlib
import json
import os
import platform
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
VERSION = "0.2.0"
FILES = ("o3central_agent.py", "windows_service.py", "tray.pyw", "o3cloud-icon.png", "install.ps1", "uninstall.ps1", "requirements.txt", "README.md")


def main():
    DIST.mkdir(parents=True, exist_ok=True)
    contents = {name: (ROOT / name).read_bytes() for name in FILES}
    checksums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in contents.items()
    ).encode("utf-8")
    commit = subprocess.run(
        ["git", "-C", str(ROOT.parent.parent), "rev-parse", "HEAD"],
        text=True, capture_output=True, check=False,
    ).stdout.strip() or "unknown"
    dirty = bool(subprocess.run(
        ["git", "-C", str(ROOT.parent.parent), "status", "--porcelain"],
        text=True, capture_output=True, check=False,
    ).stdout.strip())
    manifest = {
        "name": "o3central-agent-windows",
        "version": VERSION,
        "platform": "windows",
        "architecture": "x86_64",
        "protocol_min": 1,
        "protocol_max": 1,
        "status": "CANDIDATO",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "builder": f"Python {platform.python_version()} on {platform.platform()}",
        "source_commit": commit,
        "source_dirty": dirty,
        "files": sorted(FILES),
    }
    filename = f"o3central-agent-windows-{VERSION}-x86_64.zip"
    target = DIST / filename
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(contents.items()):
            archive.writestr(name, data)
        archive.writestr("SHA256SUMS", checksums)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"{target}\nSHA-256: {digest}\nTamanho: {target.stat().st_size} bytes")


if __name__ == "__main__":
    main()
