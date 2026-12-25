"""Alarga una toma hasta los 20 s sin que se note dónde vuelve a empezar.

Los generadores gratuitos dan ~10 s por toma con esta calidad. Según lo que se vea en ella, la toma va:
  - de ida y vuelta: al llegar al final se recorre hacia atrás. No hay ningún salto y, con los personajes quietos en su
    sitio, no se nota. Es lo habitual;
  - repetida, siempre hacia delante: si los personajes caminan (al revés andarían de espaldas) o si acaba igual que
    empieza. Se busca dónde se parecen más el final y el principio (en el mismo paso) y, en la unión, el uno se transforma
    en el otro siguiendo el movimiento de cada zona de la imagen (flujo óptico).
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np

from .media import ffmpeg_exe, gray_frames, probe

JOIN = 22  # fotogramas que dura cada unión (~1 s)
REACH = 30  # cuántos fotogramas se pueden recortar de cada extremo para que coincida el paso
SAME = 0.03  # si nada se ha movido más que esto (en anchos de imagen), acaba igual que empieza
MIN_FPS, MAX_FPS = 23.0, 24.0  # se ajusta el ritmo en este margen (no se aprecia) para clavar la duración


# ------------------------------------------------------------------ unión

def _planes(data: bytes, w: int, h: int) -> list[np.ndarray]:
    a, n = np.frombuffer(data, np.uint8), w * h
    return [a[:n].reshape(h, w), a[n:n + n // 4].reshape(h // 2, w // 2), a[n + n // 4:].reshape(h // 2, w // 2)]


def _sample(img: np.ndarray, flow: np.ndarray, amount: float, how: int) -> np.ndarray:
    """La imagen leída a `amount` veces el movimiento de distancia de cada punto."""
    x, y = np.meshgrid(np.arange(img.shape[1], dtype=np.float32), np.arange(img.shape[0], dtype=np.float32))
    return cv2.remap(img, x + flow[..., 0] * amount, y + flow[..., 1] * amount, how, borderMode=cv2.BORDER_REPLICATE)


def _warp(plane: np.ndarray, flow: np.ndarray, amount: float) -> np.ndarray:
    """Desplaza cada zona `amount` veces su movimiento. `flow` está a la mitad de tamaño que la imagen."""
    h, w = plane.shape
    k, f = w / flow.shape[1], flow if flow.shape[1] == w else cv2.resize(flow, (w, h), interpolation=cv2.INTER_LINEAR)
    return _sample(plane, f, -k * amount, cv2.INTER_CUBIC)


def _flows(a: list[np.ndarray], b: list[np.ndarray]) -> np.ndarray:
    """Movimiento de cada zona entre las parejas de imágenes, suavizado en el tiempo para que no tiemble."""
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    dis.setFinestScale(1)
    out = []
    for p, q in zip(a, b):
        small = [cv2.createCLAHE(2.0, (8, 8)).apply(cv2.resize(i, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
                 for i in (p, q)]
        out.append(cv2.GaussianBlur(dis.calc(small[0], small[1], None), (0, 0), 3))
    t = np.arange(len(out))
    weights = np.exp(-((t[:, None] - t[None]) / 3.0) ** 2).astype(np.float32)
    weights /= weights.sum(1, keepdims=True)
    return np.einsum("ij,jhwc->ihwc", weights, np.stack(out))


def _agreed(there: np.ndarray, back: np.ndarray) -> np.ndarray:
    """Quita el movimiento donde la ida y la vuelta se contradicen (un fondo que ya es otro): ahí basta con fundir."""
    gap = np.hypot(*np.moveaxis(there + _sample(back, there, 1, cv2.INTER_LINEAR), 2, 0))
    return there * cv2.GaussianBlur(np.exp(-(gap / 4) ** 2), (0, 0), 6)[..., None]


def _smooth(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)


def join(end: list[bytes], start: list[bytes], w: int, h: int) -> Iterator[bytes]:
    """La unión: los fotogramas `end` se transforman en `start`, que tienen la misma cantidad."""
    a, b = ([_planes(f, w, h) for f in side] for side in (end, start))
    there, back = _flows([p[0] for p in a], [p[0] for p in b]), _flows([p[0] for p in b], [p[0] for p in a])
    for i, (p, q) in enumerate(zip(a, b)):
        t = (i + 1) / (len(end) + 1)
        move, mix = _smooth(t), _smooth((t - 0.2) / 0.6)  # las formas viajan todo el rato; la mezcla, solo en el centro
        go, come = _agreed(there[i], back[i]), _agreed(back[i], there[i])
        planes = [(1 - mix) * _warp(x, go, move).astype(np.float32) + mix * _warp(y, come, 1 - move)
                  for x, y in zip(p, q)]
        yield b"".join(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes() for x in planes)


# ------------------------------------------------------------------ orden de los fotogramas

def _moved(end: bytes, start: bytes, w: int, h: int) -> float:
    """Cuánto se ha movido, entre el final y el principio, lo que más se ha movido (en anchos de imagen)."""
    flow = _flows([_planes(end, w, h)[0]], [_planes(start, w, h)[0]])[0]
    return float(np.percentile(np.hypot(flow[..., 0], flow[..., 1]), 98) * 2 / w)


def _best_cut(take: Path) -> tuple[int, int]:
    """El tramo [principio, final) de la toma que mejor empalma consigo mismo; a igualdad, el más largo."""
    g = gray_frames(take, 90, 160)[:, 64:].astype(np.float32)  # la parte de abajo, donde están los personajes
    n, reach = len(g), min(REACH, len(g) // 6)
    cuts = [(np.abs(g[e - JOIN:e] - g[s:s + JOIN]).mean() * (1 + 0.004 * (n - e + s)), s, e)
            for s in range(reach + 1) for e in range(n - reach, n + 1)]
    return min(cuts)[1:]


def _there_and_back(count: int, total: int) -> list[int]:
    lap = 2 * count - 2
    return [min(i % lap, lap - i % lap) for i in range(total)]


def _repeated(start: int, end: int, need: float) -> list[int]:
    """El tramo repetido hasta tener `need` fotogramas. Los negativos son los de la unión: -1, -2, …"""
    order = list(range(start, end - JOIN))
    while len(order) + JOIN < need:
        order += [*range(-1, -JOIN - 1, -1), *range(start + JOIN, end - JOIN)]
    return order + list(range(end - JOIN, end))


# ------------------------------------------------------------------ video

def _tags(take: Path) -> list[str]:
    """Las etiquetas de color de la toma, para que la copia de trabajo se interprete igual."""
    err = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(take)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stderr
    m = re.search(r"Video:.*?yuv\w+\((?:tv|pc), (?:(\w+)/(\w+)/(\w+)|(bt709|smpte170m|bt470bg))", err)
    if not m:
        return []
    space, primaries, trc = (m[1], m[2], m[3]) if m[1] else (m[4],) * 3
    pairs = (("-colorspace", space), ("-color_primaries", primaries), ("-color_trc", trc))
    return [x for flag, value in pairs if value != "unknown" for x in (flag, value)]


def extend(take: Path, seconds: float, out: Path, one_way: bool = False) -> str:
    """Escribe en `out` la toma alargada hasta `seconds` (copia de trabajo sin pérdida) y devuelve cómo lo ha hecho.
    `one_way`: lo que se ve no puede ir hacia atrás."""
    info = probe(take)
    k = min(1.0, max(1080 / info.width, 1920 / info.height))  # más grande que el Reel no hace falta
    w, h = (round(x * k / 2) * 2 for x in (info.width, info.height))
    size, raw = w * h * 3 // 2, out.with_suffix(".yuv")  # sin comprimir y en disco: en memoria no cabe en cualquier PC
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(take), "-vf",
                    f"scale={w}:{h}:flags=lanczos+accurate_rnd", "-f", "rawvideo", "-pix_fmt", "yuv420p", str(raw)],
                   check=True)
    count = raw.stat().st_size // size
    if count < 3 * JOIN:
        raise RuntimeError(f"{take.name} es demasiado corta para alargarla ({count} fotogramas)")

    with open(raw, "rb") as f:
        def frame(i: int) -> bytes:
            f.seek(i * size)
            return f.read(size)

        if one_way or _moved(frame(count - 1), frame(0), w, h) <= SAME:
            start, end = _best_cut(take)
            order = _repeated(start, end, seconds * MIN_FPS)
            fps = min(max(len(order) / seconds, MIN_FPS), MAX_FPS)
            order = order[:round(seconds * fps)]
            seam = list(join([frame(i) for i in range(end - JOIN, end)], [frame(i) for i in range(start, start + JOIN)],
                             w, h))
            how = f"repetida (del fotograma {start} al {end} de {count})"
        else:
            fps, seam, how = MAX_FPS, [], "de ida y vuelta"
            order = _there_and_back(count, round(seconds * fps))
        cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r",
               f"{fps:.6g}", "-i", "-", "-c:v", "libx264", "-qp", "0", "-preset", "ultrafast", *_tags(take), str(out)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            for i in order:
                proc.stdin.write(frame(i) if i >= 0 else seam[-1 - i])
            proc.stdin.close()
    raw.unlink()
    if proc.returncode:
        raise RuntimeError(f"ffmpeg terminó con código {proc.returncode}")
    return f"{how}, {len(order) / fps:.1f} s a {fps:g} fps"
