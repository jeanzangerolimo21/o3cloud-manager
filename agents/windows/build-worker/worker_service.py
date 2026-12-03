"""Windows service that claims O3Cloud Central installer build jobs."""

import base64
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from logging.handlers import RotatingFileHandler
from pathlib import Path, PurePosixPath

import requests
import servicemanager
import win32service
import win32serviceutil


SERVICE_NAME = "O3CloudCentralBuildWorker"
WORKER_VERSION = "0.1.4"
CONFIG_PATH = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "O3Cloud Central Build Worker" / "worker.json"
ALLOWED_SOURCE_FILES = {
    "build-installer.ps1", "installer.iss", "install.ps1", "uninstall.ps1",
    "o3central_agent.py", "windows_service.py", "tray.pyw", "o3cloud-icon.png", "o3cloud-icon.ico",
    "requirements.txt", "README.md",
}
API_PATH = "/api/o3central/v1/build-worker"


def _logger(config):
    path = Path(config["log_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("o3central_build_worker")
    if not logger.handlers:
        handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=4, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def _load_config():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    if not str(config.get("manager_url", "")).startswith("https://"):
        raise ValueError("manager_url must use HTTPS")
    if len(str(config.get("worker_token", ""))) < 40:
        raise ValueError("worker_token is missing or too short")
    if not config.get("worker_id") or not config.get("iscc_path"):
        raise ValueError("worker_id and iscc_path are required")
    if not Path(config["iscc_path"]).is_file():
        raise ValueError("ISCC.exe was not found")
    config.setdefault("poll_seconds", 8)
    config.setdefault("work_path", str(CONFIG_PATH.parent / "work"))
    config.setdefault("log_path", str(CONFIG_PATH.parent / "worker.log"))
    config.setdefault("ca_bundle", None)
    return config


def _source_files(zip_path, target):
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        names = set()
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            mode = entry.external_attr >> 16
            if (path.is_absolute() or ".." in path.parts or len(path.parts) != 1
                    or path.name not in ALLOWED_SOURCE_FILES or path.name in names
                    or (mode & 0o170000) == 0o120000):
                raise ValueError("unsafe or unexpected build source archive")
            names.add(path.name)
        if names != ALLOWED_SOURCE_FILES:
            raise ValueError("build source archive is incomplete")
        archive.extractall(target)


class BuildWorker:
    def __init__(self, stop_event):
        self.stop_event = stop_event
        self.config = _load_config()
        self.log = _logger(self.config)
        self.api_root = self.config["manager_url"].rstrip("/") + API_PATH
        self.session = requests.Session()
        self.session.headers.update({"Authorization": "Bearer " + self.config["worker_token"]})
        self.verify = self.config["ca_bundle"] or True

    def run(self):
        self.log.info("Worker iniciado: %s versão %s", self.config["worker_id"], WORKER_VERSION)
        while not self.stop_event.is_set():
            try:
                response = self.session.post(
                    self.api_root + "/jobs/claim",
                    json={"worker_id": self.config["worker_id"]},
                    timeout=(10, 60), verify=self.verify,
                )
                response.raise_for_status()
                job = response.json().get("job")
                if job:
                    self._build(job)
                    continue
            except requests.RequestException as error:
                self.log.warning("Manager indisponível (%s). Nova tentativa em breve.", type(error).__name__)
            except Exception as error:
                self.log.exception("Falha no ciclo do worker (%s).", type(error).__name__)
            self.stop_event.wait(int(self.config["poll_seconds"]))
        self.log.info("Worker encerrado.")

    def _build(self, job):
        job_id = int(job["job_id"])
        job_uuid = str(job["job_uuid"])
        work_root = Path(self.config["work_path"])
        work_root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="job-", dir=work_root))
        code = "BUILD_FAILED"
        try:
            source_zip = work / "source.zip"
            source_zip.write_bytes(base64.b64decode(job["source_bundle"], validate=True))
            source = work / "source"
            _source_files(source_zip, source)
            source_zip.unlink()
            suffix = "-job-" + job_uuid.replace("-", "")[:12]
            command = [
                "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", str(source / "build-installer.ps1"),
                "-Version", str(job["version"]),
                "-ManagerUrl", str(job["manager_url"]),
                "-EnrollmentTicket", str(job["ticket"]),
                "-OutputSuffix", suffix,
                "-InnoCompiler", str(self.config["iscc_path"]),
            ]
            result = subprocess.run(
                command, cwd=source, capture_output=True, text=True, timeout=900,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode != 0:
                code = "COMPILER_FAILED"
                compiler_output = "\n".join((result.stdout + "\n" + result.stderr).splitlines()[-12:])
                compiler_output = compiler_output.replace(str(job.get("ticket", "")), "[REDACTED]")
                compiler_output = compiler_output.replace(str(job.get("manager_url", "")), "[MANAGER_URL]")
                self.log.error("Saída do Inno Setup no job %s:\n%s", job_uuid, compiler_output[:4000])
                raise RuntimeError("ISCC build failed")
            dist = source / "dist"
            manifest_files = list(dist.glob("o3central-agent-windows-setup-*.exe.manifest.json"))
            if len(manifest_files) != 1:
                code = "BUILD_OUTPUT_INVALID"
                raise RuntimeError("expected exactly one installer manifest")
            manifest_path = manifest_files[0]
            installer = Path(str(manifest_path).removesuffix(".manifest.json"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            if not installer.is_file():
                code = "BUILD_OUTPUT_INVALID"
                raise RuntimeError("installer output missing")
            with installer.open("rb") as stream:
                response = self.session.post(
                    f"{self.api_root}/jobs/{job_id}/complete",
                    data={"worker_id": self.config["worker_id"],
                          "manifest": json.dumps(manifest, separators=(",", ":"))},
                    files={"file": (installer.name, stream, "application/octet-stream")},
                    timeout=(15, 300), verify=self.verify,
                )
            response.raise_for_status()
            self.log.info("Build concluído: job=%s sha256=%s", job_uuid, manifest.get("sha256", "")[:16])
        except Exception as error:
            self.log.warning("Build falhou: job=%s código=%s tipo=%s", job_uuid, code, type(error).__name__)
            try:
                self.session.post(
                    f"{self.api_root}/jobs/{job_id}/fail",
                    json={"worker_id": self.config["worker_id"], "error_code": code},
                    timeout=(10, 30), verify=self.verify,
                ).raise_for_status()
            except Exception:
                self.log.error("Não foi possível reportar a falha do job %s.", job_uuid)
        finally:
            # Remove the plaintext ticket and all temporary build inputs/outputs.
            shutil.rmtree(work, ignore_errors=True)


class O3CloudCentralBuildWorkerService(win32serviceutil.ServiceFramework):
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = "O3Cloud Central Windows Build Worker"
    _svc_description_ = "Compila instaladores Windows personalizados solicitados pelo O3Cloud Manager."
    # Keep the pywin32 host inside the venv's Scripts directory. Putting it at
    # sys.prefix (the venv root) makes embedded Python resolve site-packages one
    # directory too high and fail to import servicemanager.
    _exe_name_ = str(Path(sys.prefix) / "Scripts" / "pythonservice.exe")

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = threading.Event()

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.stop_event.set()

    def SvcDoRun(self):
        servicemanager.LogInfoMsg("O3Cloud Central Build Worker iniciado.")
        try:
            BuildWorker(self.stop_event).run()
        except Exception as error:
            try:
                _logger(_load_config()).exception("Serviço finalizado com erro (%s).", type(error).__name__)
            except Exception:
                servicemanager.LogErrorMsg("O3Cloud Central Build Worker não carregou a configuração.")


if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(O3CloudCentralBuildWorkerService)
