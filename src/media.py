"""Utilidades de video con ffmpeg: datos de un archivo y control de calidad de las tomas generadas."""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


@cache
def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("No se encontró ffmpeg (instala ffmpeg o `pip install imageio-ffmpeg`).") from e


@dataclass(frozen=True)
class Info:
    width: int
    height: int
    fps: float
    seconds: float

    def __str__(self) -> str:
        return f"{self.width}x{self.height}, {self.fps:g} fps, {self.seconds:.1f} s"


def probe(video: Path) -> Info:
    err = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stderr
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    size = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", err)
    fps = re.search(r"([\d.]+) fps", err)
    if not (dur and size and fps):
        raise RuntimeError(f"No se pudo leer {Path(video).name}")
    h, m, s = dur.groups()
    return Info(int(size[1]), int(size[2]), float(fps[1]), int(h) * 3600 + int(m) * 60 + float(s))


def color_tags(video: Path) -> list[str]:
    """Las etiquetas de color del video, para que sus copias de trabajo se interpreten igual."""
    err = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stderr
    m = re.search(r"Video:.*?yuv\w+\((?:tv|pc), (?:(\w+)/(\w+)/(\w+)|(bt709|smpte170m|bt470bg))", err)
    if not m:
        return []
    space, primaries, trc = (m[1], m[2], m[3]) if m[1] else (m[4],) * 3
    pairs = (("-colorspace", space), ("-color_primaries", primaries), ("-color_trc", trc))
    return [x for flag, value in pairs if value != "unknown" for x in (flag, value)]


def gray_frames(video: Path, w: int = 90, h: int = 160) -> np.ndarray:
    """Todos los fotogramas en miniatura y en gris: (n, h, w), valores 0-255."""
    raw = subprocess.run([ffmpeg_exe(), "-loglevel", "error", "-i", str(video), "-vf", f"scale={w}:{h}:flags=area",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    n = len(raw) // (w * h)
    return np.frombuffer(raw[:n * w * h], np.uint8).reshape(n, h, w).astype(np.float32)


def subject_tops(video: Path, every: float = 2.0) -> list[float]:
    """Altura (0 = arriba, 1 = abajo) a la que empiezan los personajes, cada `every` segundos (o la de una imagen).

    Lo enfocado tiene detalle fino y el cielo, la niebla y los fondos desenfocados no: se sube desde los personajes
    mientras haya filas con claramente más detalle que el cielo, hasta topar con una franja lisa. Las nubes que haya
    más arriba no cuentan."""
    step = 1 if Path(video).suffix == ".jpg" else max(1, round(every * probe(video).fps))
    raw = subprocess.run([ffmpeg_exe(), "-loglevel", "error", "-i", str(video), "-vf",
                          f"select=not(mod(n\\,{step})),scale=720:1280:flags=lanczos,format=gray", "-fps_mode",
                          "passthrough", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    tops = []
    for g in np.frombuffer(raw, np.uint8).reshape(-1, 1280, 720).astype(np.float32):
        fine = np.zeros_like(g)
        fine[1:-1, 1:-1] = np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:])
        grid = fine.reshape(160, 8, 90, 8).mean((1, 3))[:, 18:72]
        rows = np.convolve(np.sort(grid, axis=1)[:, -12:].mean(1), np.ones(3) / 3, "same")
        sky, body = np.median(rows[8:40]), rows[64:136].mean()
        above = rows >= sky + 0.2 * (body - sky)
        solid = np.zeros(160, bool)
        for i in range(16, 100):  # una fila suelta es ruido: tienen que ser cuatro seguidas
            if above[i:i + 4].all():
                solid[i:i + 4] = True
        top = 100
        while top > 16 and solid[top - 8:top].any():
            top -= 1
        if top == 100 or solid[16:top].mean() > 0.4:  # sin un cielo liso encima la medida no es fiable: la más alta
            top = next(iter(np.flatnonzero(solid)), 80)
        tops.append(int(top) / 160)
    return tops


def zoom(first: np.ndarray, last: np.ndarray) -> float:
    """Cuánto se ha acercado la cámara de un fotograma a otro (1.0 = nada, 1.5 = mucho): prueba ampliaciones del
    primero hasta dar con la que mejor encaja con el último, aunque esté algo desplazado."""
    h, w = first.shape

    def prepare(g: np.ndarray) -> np.ndarray:  # solo contornos: así no influyen los cambios de luz
        im = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8))
        edges = np.asarray(im, np.float32) - np.asarray(im.filter(ImageFilter.GaussianBlur(4)), np.float32)
        return (edges - edges.mean()) / (edges.std() + 1e-6) * np.outer(np.hanning(h), np.hanning(w))

    target = np.conj(np.fft.rfft2(prepare(last)))
    source = Image.fromarray(np.clip(first, 0, 255).astype(np.uint8))
    best = (-1.0, 1.0)
    for z in np.arange(0.9, 1.42, 0.02):
        cw, ch = w / z, h / z
        box = ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2)
        moved = np.asarray(source.transform((w, h), Image.EXTENT, box, Image.BICUBIC), np.float32)
        match = np.fft.irfft2(np.fft.rfft2(prepare(moved)) * target, (h, w)).max()
        best = max(best, (float(match), float(z)))
    return round(best[1], 2)


def camera_zoom(frames: np.ndarray) -> float:
    """Acercamiento de la cámara en toda la toma. Se mide por tramos y de golpe: cuando un personaje se mueve mucho, una
    de las dos medidas puede engañarse, así que vale la menor (un zoom enorme, en cambio, solo se ve por tramos)."""
    marks = np.linspace(0, len(frames) - 1, 6).astype(int)
    steps = float(np.prod([zoom(frames[i], frames[j]) for i, j in zip(marks, marks[1:])]))
    return steps if steps > 1.4 else min(steps, zoom(frames[0], frames[-1]))


def check_take(video: Path, min_seconds: float, still_camera: bool = False) -> str | None:
    """Motivo para descartar una toma recién generada, o None si es válida."""
    info = probe(video)
    if info.seconds < min_seconds - 0.2:
        return f"dura solo {info.seconds:.1f} s"
    if info.width > info.height:
        return "no es vertical"
    g = gray_frames(video, 180, 320)
    if g.mean() < 3:
        return "está casi en negro"
    step = np.abs(np.diff(g, axis=0)).mean(axis=(1, 2))  # cuánto cambia cada fotograma respecto al anterior
    if np.median(step) < 0.08:
        return "está congelada"
    if step.max() > 9 and step.max() > 6 * np.median(step):
        return f"tiene un corte de plano (a los {step.argmax() / info.fps:.1f} s)"
    if still_camera and camera_zoom(g) > 1.3:
        return f"la cámara se acerca demasiado (x{camera_zoom(g):.2f})"
    tops = subject_tops(video)
    if min(tops) < 0.2 and min(tops) < tops[0] - 0.08:
        return f"los personajes crecen hasta el {min(tops):.0%} de la altura y no dejan sitio a la frase"
    return None
