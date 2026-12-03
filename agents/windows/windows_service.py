"""Windows Service host for the O3Cloud Central agent and tray controls."""

import argparse
import os
import sys
import threading
import time

# Services run with a reduced environment and may not inherit the Python
# installation's DLL search path. Keep these handles alive for extension-module
# imports (cryptography's Rust/OpenSSL bindings and pywin32).
_DLL_DIRECTORY_HANDLES = []
if os.name == "nt" and hasattr(os, "add_dll_directory"):
    _SITE_PACKAGES = os.path.join(sys.prefix, "Lib", "site-packages")
    for _dll_directory in (
        sys.base_prefix,
        os.path.join(sys.base_prefix, "DLLs"),
        os.path.join(sys.prefix, "Scripts"),
        os.path.join(_SITE_PACKAGES, "cryptography.libs"),
        os.path.join(_SITE_PACKAGES, "pywin32_system32"),
    ):
        if os.path.isdir(_dll_directory):
            _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(_dll_directory))

import pywintypes
import servicemanager
import win32file
import win32pipe
import win32security
import win32service
import win32serviceutil

import o3central_agent


PIPE_NAME = r"\\.\pipe\O3CloudCentralAgentControl"
CONTROL_STOP = "STOP"
CONTROL_START = "START"
CONTROL_STATUS = "STATUS"


class O3CloudCentralAgentService(win32serviceutil.ServiceFramework):
    _svc_name_ = "O3CloudCentralAgent"
    _svc_display_name_ = "O3Cloud Central Agent"
    _svc_description_ = "Conecta este computador aos serviços autorizados no O3Cloud Central."
    # Keep pywin32's service host inside the venv. The default places it at
    # sys.prefix, where Python may fail to resolve the venv's site-packages.
    _exe_name_ = os.path.join(sys.prefix, "Scripts", "pythonservice.exe")

    def __init__(self, args):
        super().__init__(args)
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.stop_event.set()

    def SvcDoRun(self):
        self.ReportServiceStatus(win32service.SERVICE_RUNNING)
        servicemanager.LogInfoMsg("O3Cloud Central Agent iniciado.")
        threading.Thread(target=self._control_pipe, daemon=True).start()
        args = argparse.Namespace(config=os.path.join(
            os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
            "O3Cloud Central", "agent.json",
        ))
        o3central_agent.run(args, self.stop_event, self.pause_event)
        servicemanager.LogInfoMsg("O3Cloud Central Agent encerrado.")

    def _control_pipe(self):
        sddl = "D:(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGW;;;IU)S:(ML;;NW;;;ME)"
        descriptor = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            sddl, win32security.SDDL_REVISION_1
        )
        security = pywintypes.SECURITY_ATTRIBUTES()
        security.SECURITY_DESCRIPTOR = descriptor
        while not self.stop_event.is_set():
            pipe = None
            try:
                pipe = win32pipe.CreateNamedPipe(
                    PIPE_NAME,
                    win32pipe.PIPE_ACCESS_DUPLEX,
                    win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE
                    | win32pipe.PIPE_WAIT | win32pipe.PIPE_REJECT_REMOTE_CLIENTS,
                    1, 1024, 1024, 1000, security,
                )
                try:
                    win32pipe.ConnectNamedPipe(pipe, None)
                except pywintypes.error as error:
                    if error.winerror != 535:  # ERROR_PIPE_CONNECTED
                        raise
                _, raw = win32file.ReadFile(pipe, 128)
                command = raw.decode("ascii", errors="ignore").strip().upper()
                if command == CONTROL_STOP:
                    self.pause_event.set()
                    response = "PAUSED"
                elif command == CONTROL_START:
                    self.pause_event.clear()
                    response = "RUNNING"
                elif command == CONTROL_STATUS:
                    response = "PAUSED" if self.pause_event.is_set() else "RUNNING"
                else:
                    response = "INVALID_COMMAND"
                win32file.WriteFile(pipe, response.encode("ascii"))
                win32pipe.DisconnectNamedPipe(pipe)
            except Exception as error:
                if not self.stop_event.is_set():
                    servicemanager.LogErrorMsg(f"Controle do systray: {error}")
                    time.sleep(1)
            finally:
                if pipe:
                    win32file.CloseHandle(pipe)


def send_control(command):
    handle = win32file.CreateFile(
        PIPE_NAME,
        win32file.GENERIC_READ | win32file.GENERIC_WRITE,
        0, None, win32file.OPEN_EXISTING, 0, None,
    )
    try:
        win32file.WriteFile(handle, command.encode("ascii"))
        _, response = win32file.ReadFile(handle, 128)
        return response.decode("ascii", errors="replace").strip()
    finally:
        win32file.CloseHandle(handle)


if __name__ == "__main__":
    win32serviceutil.HandleCommandLine(O3CloudCentralAgentService)
