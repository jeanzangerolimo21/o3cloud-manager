"""Small Windows notification-area controller for the O3Cloud Central service."""

import pystray
from pathlib import Path
from PIL import Image

from windows_service import CONTROL_START, CONTROL_STATUS, CONTROL_STOP, send_control


def make_image():
    image_path = Path(__file__).with_name("o3cloud-icon.png")
    return Image.open(image_path).convert("RGBA")


def notify(icon, message):
    try:
        icon.notify(message, "O3Cloud Central")
    except Exception:
        pass


def control(icon, command):
    try:
        response = send_control(command)
        labels = {"RUNNING": "Agente iniciado.", "PAUSED": "Agente parado.", "STOPPING": "Serviço encerrando."}
        notify(icon, labels.get(response, f"Resposta do serviço: {response}"))
    except Exception as error:
        notify(icon, f"Não foi possível controlar o serviço: {error}")


def show_status(icon, _item):
    try:
        response = send_control(CONTROL_STATUS)
        labels = {"RUNNING": "Agente em execução.", "PAUSED": "Agente parado pelo usuário."}
        notify(icon, labels.get(response, f"Resposta do serviço: {response}"))
    except Exception as error:
        notify(icon, f"Serviço indisponível: {error}")


def exit_tray(icon, _item):
    icon.stop()


def main():
    menu = pystray.Menu(
        pystray.MenuItem("Iniciar agente", lambda icon, _item: control(icon, CONTROL_START)),
        pystray.MenuItem("Parar agente", lambda icon, _item: control(icon, CONTROL_STOP)),
        pystray.MenuItem("Ver estado", show_status),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair do systray", exit_tray),
    )
    icon = pystray.Icon("o3cloud-central", make_image(), "O3Cloud Central Agent", menu)
    icon.run()


if __name__ == "__main__":
    main()
