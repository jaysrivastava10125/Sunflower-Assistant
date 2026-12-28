"""Windows system-tray icon providing a one-click Sunflower emergency Kill Switch."""

from __future__ import annotations

import webbrowser
from typing import Any

from PIL import Image, ImageDraw

from sunflower_protocol.safety import KillSwitch


def build_sunflower_icon_image(size: int = 64, kill_engaged: bool = False) -> Image.Image:
    """Render a crisp Sunflower tray icon (golden when active, red when halted)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(2, size // 16)
    outer = (226, 85, 76, 255) if kill_engaged else (245, 179, 1, 255)
    inner = (64, 16, 14, 255) if kill_engaged else (62, 39, 12, 255)
    ring = (255, 196, 190, 255) if kill_engaged else (255, 224, 122, 255)

    draw.ellipse((pad, pad, size - pad, size - pad), fill=outer, outline=ring, width=max(1, size // 24))
    inner_pad = size // 4
    draw.ellipse((inner_pad, inner_pad, size - inner_pad, size - inner_pad), fill=inner)
    return img


def run_tray_icon(
    kill_switch: KillSwitch,
    console_url: str = "http://127.0.0.1:8000/ui",
) -> Any:
    """Launch blocking pystray loop (run on a dedicated thread on Windows)."""
    import pystray

    def on_open(_icon, _item):
        webbrowser.open(console_url)

    def on_kill(icon, _item):
        kill_switch.trigger("system tray kill switch")
        icon.icon = build_sunflower_icon_image(kill_engaged=True)

    def on_reset(icon, _item):
        kill_switch.reset()
        icon.icon = build_sunflower_icon_image(kill_engaged=False)

    def on_quit(icon, _item):
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Open Sunflower Console", on_open, default=True),
        pystray.MenuItem("ENGAGE KILL SWITCH", on_kill),
        pystray.MenuItem("Reset Kill Switch", on_reset),
        pystray.MenuItem("Quit Tray Icon", on_quit),
    )
    icon = pystray.Icon(
        "Sunflower",
        build_sunflower_icon_image(kill_engaged=kill_switch.is_engaged),
        "Sunflower Local Agent",
        menu,
    )
    icon.run()
    return icon
