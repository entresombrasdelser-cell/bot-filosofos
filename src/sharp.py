"""Más nitidez sin inventar nada: combina cada fotograma con sus vecinos y lo amplía al tamaño del Reel.

El generador entrega 832x1472, algo blando y con ruido de compresión. Los fotogramas de al lado enseñan lo mismo con otro
ruido: alineados siguiendo el movimiento (flujo óptico) y promediados dejan una imagen limpia, que admite mucho más realce
sin grano, halos ni caras enceradas.
"""
from __future__ import annotations

import os
import subprocess
import threading
from collections import deque
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .media import color_tags, ffmpeg_exe, probe

SIDE = 4  # vecinos que se combinan a cada lado
_local = threading.local()


class _Frame:
    """Un fotograma: luz y color por separado, y una versión pequeña y contrastada para medir el movimiento."""

    def __init__(self, data: bytes, w: int, h: int):
        a, n = np.frombuffer(data, np.uint8), w * h
        self.y = a[:n].reshape(h, w)
        self.uv = np.dstack([a[n:n + n // 4].reshape(h // 2, w // 2), a[n + n // 4:].reshape(h // 2, w // 2)])
        small = cv2.resize(self.y, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
        self.small = cv2.createCLAHE(2.0, (8, 8)).apply(small)
        self.soft = cv2.GaussianBlur(self.y.astype(np.float32), (0, 0), 1.2)


def _frames(video: Path, w: int, h: int) -> Iterator[_Frame]:
    size = w * h * 3 // 2
    with subprocess.Popen([ffmpeg_exe(), "-loglevel", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "yuv420p",
                           "-"], stdout=subprocess.PIPE, bufsize=size) as proc:
        while len(data := proc.stdout.read(size)) == size:
            yield _Frame(data, w, h)


def _grid(w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    return np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))


def _merge(now: _Frame, others: list[tuple[int, _Frame]]) -> tuple[np.ndarray, np.ndarray]:
    """El fotograma promediado con sus vecinos allí donde enseñan lo mismo. Devuelve luz y color."""
    if not hasattr(_local, "dis"):  # no se puede compartir entre hilos
        _local.dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    h, w = now.y.shape
    (x, y), (x2, y2) = _grid(w, h), _grid(w // 2, h // 2)
    light, color = now.y.astype(np.float32), now.uv.astype(np.float32)
    total, total2 = np.ones((h, w), np.float32), np.ones((h // 2, w // 2, 1), np.float32)
    for far, other in others:
        flow = cv2.GaussianBlur(_local.dis.calc(now.small, other.small, None), (0, 0), 1.5)
        big = cv2.resize(flow, (w, h), interpolation=cv2.INTER_LINEAR) * 2
        moved = cv2.remap(other.y, x + big[..., 0], y + big[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        moved = moved.astype(np.float32)
        gap = cv2.GaussianBlur(moved, (0, 0), 1.2) - now.soft
        trust = np.exp(-(gap / 7) ** 2 - (far / 3.5) ** 2)
        light += moved * trust
        total += trust
        trust2 = cv2.resize(trust, (w // 2, h // 2), interpolation=cv2.INTER_AREA)[..., None]
        color += trust2 * cv2.remap(other.uv, x2 + flow[..., 0], y2 + flow[..., 1], cv2.INTER_LINEAR,
                                    borderMode=cv2.BORDER_REPLICATE)
        total2 += trust2
    return light / total, color / total2


def _fit(img: np.ndarray, w: int, h: int) -> np.ndarray:
    """Amplía la imagen hasta llenar w x h, centrada."""
    k = max(w / img.shape[1], h / img.shape[0])
    m = np.float32([[k, 0, (w - k * img.shape[1]) / 2 + k / 2 - 0.5], [0, k, (h - k * img.shape[0]) / 2 + k / 2 - 0.5]])
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)


def _crisp(y: np.ndarray, k: float) -> np.ndarray:
    """Realza el detalle fino y el medio (`k`: cuánto se ha ampliado), sin tocar lo casi liso ni pasarse en los bordes."""
    fine = cv2.GaussianBlur(y, (0, 0), 0.89 * k)
    d1, d2 = y - fine, fine - cv2.GaussianBlur(y, (0, 0), 2.5 * k)
    out = y + 1.45 * d1 ** 3 / (d1 ** 2 + 0.8) + 0.5 * d2 ** 3 / (d2 ** 2 + 1.4)
    near = np.ones((5, 5), np.uint8)
    return np.clip(out, cv2.erode(y, near) - 5, cv2.dilate(y, near) + 7)


def enhance(take: Path, out: Path, w: int, h: int) -> None:
    """Escribe en `out` la toma limpia, nítida y a w x h (copia de trabajo sin pérdida)."""
    info = probe(take)
    k = max(w / info.width, h / info.height)

    def work(window: list[_Frame], i: int) -> bytes:
        near = [(j - i, f) for j, f in enumerate(window) if j != i]
        light, color = _merge(window[i], near)
        light, color = _crisp(_fit(light, w, h), k), _fit(color, w // 2, h // 2)
        return b"".join(np.clip(p + 0.5, 0, 255).astype(np.uint8).tobytes() for p in (light, color[..., 0], color[..., 1]))

    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r",
           f"{info.fps:.6g}", "-i", "-", "-c:v", "libx264", "-qp", "0", "-preset", "ultrafast",
           *color_tags(take), str(out)]
    threads = min(os.cpu_count() or 4, 4)  # cada hilo necesita ~150 MB
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc, ThreadPoolExecutor(threads) as pool:
        window, jobs = deque(maxlen=2 * SIDE + 1), deque()

        def drain(limit: int) -> None:
            while len(jobs) > limit:
                proc.stdin.write(jobs.popleft().result())

        count = 0
        for count, frame in enumerate(_frames(take, info.width, info.height), 1):
            window.append(frame)
            if count > SIDE:  # ya están los vecinos de después
                jobs.append(pool.submit(work, list(window), len(window) - 1 - SIDE))
            drain(threads + 1)
        for i in range(max(len(window) - SIDE, 0), len(window)):  # los últimos, con los vecinos que quedan
            jobs.append(pool.submit(work, list(window)[max(i - SIDE, 0):], min(i, SIDE)))
        drain(0)
        proc.stdin.close()
    if proc.returncode or not count:
        raise RuntimeError(f"no se pudo mejorar {take.name}")
