"""Envío del borrador (video + descripción) a un chat de Telegram con la API de bots (gratis).

Instagram no permite que una app deje borradores en la cuenta, así que el bot manda el video al
teléfono: desde Telegram se comparte a Instagram, se añade la música y se pega la descripción.
"""
from __future__ import annotations

import html
import tempfile
from pathlib import Path

import requests
from PIL import Image

from .video import render_poster

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    pass


def _call(token: str, method: str, **kwargs) -> dict:
    try:
        resp = requests.post(API.format(token=token, method=method), timeout=300, **kwargs)
    except requests.RequestException as e:  # el mensaje incluye la URL, que lleva el token
        raise TelegramError(f"Telegram {method}: {str(e).replace(token, '***')}") from None
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if not data.get("ok"):
        desc = data.get("description", resp.text[:300]).replace(token, "***")
        raise TelegramError(f"Telegram {method} falló ({resp.status_code}): {desc}")
    return data["result"]


def send_draft(token: str, chat_id: str, video: Path, title: str, caption: str, duration: int,
               silent: bool = False) -> int:
    """Manda el video (con miniatura de un fotograma con la frase) y, aparte, la descripción en un
    bloque que se copia con un toque. Devuelve el número de mensaje que Telegram le dio al video."""
    with tempfile.TemporaryDirectory() as tmp:
        thumb = Path(tmp) / "thumb.jpg"
        render_poster(video, thumb, at=duration * 0.7)  # con la frase ya completa
        Image.open(thumb).resize((180, 320), Image.LANCZOS).save(thumb, quality=90)
        with open(video, "rb") as v, open(thumb, "rb") as t:
            sent = _call(token, "sendVideo",
                         data={"chat_id": chat_id, "caption": title, "duration": duration,
                               "width": 1080, "height": 1920, "supports_streaming": "true",
                               "disable_notification": "true" if silent else "false"},
                         files={"video": (video.name, v, "video/mp4"), "thumbnail": ("thumb.jpg", t, "image/jpeg")})
    _call(token, "sendMessage",
          json={"chat_id": chat_id, "parse_mode": "HTML", "text": f"<pre>{html.escape(caption)}</pre>",
                "disable_notification": True})  # el aviso ya lo da el video
    return sent["message_id"]
