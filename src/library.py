"""Biblioteca de tomas: planos continuos de ~10 s ya generados, listos para ponerles la frase.

Están en dos sitios:
  - assets/tomas/ del repositorio: unas pocas, revisadas a mano; siempre disponibles.
  - la publicación (release) `tomas` de GitHub: las que genera cada día el workflow `clips.yml`. Ahí no engordan el
    repositorio y se descarga solo la que hace falta.
Junto a cada toma (<nombre>.mp4) se guarda su fotograma inicial (<nombre>.jpg); un .jpg sin .mp4 es una toma a medias:
falta animarla.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from .scenes import AFINES, parse

ROOT = Path(__file__).resolve().parent.parent
LOCAL_DIR = ROOT / "assets" / "tomas"
NEW_DIR = ROOT / "output" / "nuevas"  # recién generadas aquí: GitHub tarda un minuto en listar lo que se le sube
CACHE_DIR = ROOT / "output" / "tomas"
RELEASE = "tomas"
RECENT = 30  # una toma no se repite hasta pasados tantos borradores (si hay otra opción)


def repo() -> str | None:
    """"dueño/repositorio" en GitHub: lo da Actions; en local se lee del remoto de git."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    try:
        url = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"], capture_output=True, text=True,
                             check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return m[1] if m else None


def remote_files() -> dict[str, dict]:
    """Archivos de la publicación `tomas`: nombre -> {"url", "size", "created"}. Vacío si no existe o no hay conexión."""
    slug = repo()
    if not slug:
        return {}
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    api = f"https://api.github.com/repos/{slug}/releases"
    files: dict[str, dict] = {}
    try:
        rel = requests.get(f"{api}/tags/{RELEASE}", headers=headers, timeout=30)
        if rel.status_code == 404:
            return {}
        rel.raise_for_status()
        page = 1
        while True:
            r = requests.get(f"{api}/{rel.json()['id']}/assets", params={"per_page": 100, "page": page},
                             headers=headers, timeout=30)
            r.raise_for_status()
            for a in r.json():
                if a["state"] == "uploaded":
                    files[a["name"]] = {"url": a["browser_download_url"], "size": a["size"],
                                        "created": datetime.fromisoformat(a["created_at"].replace("Z", "+00:00"))}
            if len(r.json()) < 100:
                return files
            page += 1
    except requests.RequestException as e:
        print(f"Aviso: no se pudo leer la biblioteca de GitHub ({type(e).__name__}); uso solo las tomas locales.")
        return files


class Library:
    """Foto del estado de la biblioteca (local + GitHub)."""

    def __init__(self) -> None:
        self.remote = remote_files()
        self.local = {p.name: p for folder in (NEW_DIR, LOCAL_DIR) for p in folder.glob("*.*")}

    def _names(self, ext: str) -> set[str]:
        files = [*self.remote, *self.local]
        return {f[:-len(ext)] for f in files if f.endswith(ext) and parse(f[:-len(ext)])}

    def made_since(self, hours: float) -> int:
        """Tomas generadas en las últimas horas, también las descartadas (`descartada-<nombre>.mp4`)."""
        limit = datetime.now(timezone.utc) - timedelta(hours=hours)
        return sum(f.endswith(".mp4") and a["created"] > limit for f, a in self.remote.items())

    def takes(self) -> set[str]:
        return self._names(".mp4")

    def stills(self) -> set[str]:
        return self._names(".jpg")

    def fetch(self, filename: str) -> Path:
        """Ruta local del archivo; si está en GitHub, lo descarga (y comprueba que llegó entero)."""
        if filename in self.local:
            return self.local[filename]
        info, out = self.remote[filename], CACHE_DIR / filename
        if out.exists() and out.stat().st_size == info["size"]:
            return out
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        part, err = out.with_name(out.name + ".part"), None
        for _ in range(3):
            try:
                with requests.get(info["url"], stream=True, timeout=60) as r, open(part, "wb") as f:
                    r.raise_for_status()
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                if part.stat().st_size == info["size"]:
                    part.replace(out)
                    return out
                err = "llegó incompleto"
            except requests.RequestException as e:
                err = type(e).__name__
        raise RuntimeError(f"No se pudo descargar {filename} de la biblioteca ({err}).")


def rank(name: str, personaje: str, escena: str, monster: bool = False) -> tuple[int, bool, bool]:
    """Cuánto se aleja una toma de lo que pide la frase. Lo que más pesa es la escena; luego, quién aparece y, por último,
    si lleva la lata de Monster."""
    t = parse(name)
    scenes = (escena, *AFINES[escena])
    return (scenes.index(t.escena) if t.escena in scenes else len(scenes), t.personaje != personaje, t.monster != monster)


def choose(takes: Iterable[str], used: list[str], personaje: str, escena: str, monster: bool = False) -> str | None:
    """La mejor toma para una frase: que no haya salido hace poco, que sea de su escena y, a igualdad, la que nunca
    se ha usado (o hace más tiempo)."""
    last = {name: i for i, name in enumerate(used)}
    recent = set(used[-RECENT:])
    return min(takes, key=lambda n: (n in recent, rank(n, personaje, escena, monster), last.get(n, -1), n), default=None)
