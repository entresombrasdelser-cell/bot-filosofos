"""Montaje del Reel: una toma continua (src/library.py) + la frase (src/text.py), con acabado de cine.

1080x1920, 20 s y sin audio (la música se elige en Instagram). Es un solo plano, sin cortes: como las tomas duran ~10 s,
src/loop.py las alarga sin que se note; antes, src/sharp.py las limpia y las amplía con más nitidez. Aquí se corrige el
color, se le da resplandor a las luces y grano fino, y se coloca la frase en el cielo libre sobre los personajes: el
montaje mide dónde empiezan y ajusta el cuerpo de la letra (y, si hace falta, baja un poco la imagen) para no taparlos.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .loop import extend
from .media import ffmpeg_exe, probe, subject_tops
from .scenes import one_way
from .sharp import enhance
from .text import PAD, PALETTES, TextBlock

W, H = 1080, 1920
SECONDS = 20.0  # lo que dura el Reel
TEXT_TOP = 236  # por encima, Instagram pone su cabecera (y la cuadrícula 3:4 del perfil recorta)
SUBJECT_AT = 800  # altura a la que conviene que empiecen los personajes
MAX_SHIFT = 190  # cuánto se puede bajar la imagen (lo que se pierde abajo lo tapa la descripción del Reel)
SEAM = 280  # alto de la transición entre la imagen bajada y su prolongación desenfocada

# color: sombras frías en las dos; las frases espirituales, más azules; el resto, con las luces más cálidas
GRADES = {
    "reflexion": "colorbalance=rs=-0.025:bs=0.035:rm=0.012:bm=-0.012:rh=0.045:bh=-0.045",
    "espiritual": "colorbalance=rs=-0.035:bs=0.055:rm=-0.012:bm=0.02:rh=-0.005:bh=0.02",
}


# ------------------------------------------------------------------ encuadre

def subject_top(video: Path) -> float:
    """Altura (0-1) a la que empiezan los personajes en el momento en que más suben."""
    tops = subject_tops(video)
    usual = float(np.median(tops))
    while tops[0] < usual - 0.12:  # las tomas empiezan en reposo: si solo "suben" al principio, es el fondo (un castillo)
        tops.pop(0)
    real = [t for t in tops if t > 0.2]  # más arriba no hay personajes: son nubes o ramas que engañan al detector
    if len(real) * 4 < len(tops) or not real:
        return 0.45  # posición habitual
    return min(real) if len(real) == len(tops) or max(real) - min(real) < 0.15 else float(np.median(real))


def sky_light(video: Path) -> float:
    """Luz media (0-255) de la zona donde va la frase."""
    raw = subprocess.run([ffmpeg_exe(), "-loglevel", "error", "-i", str(video), "-vf",
                          "select=not(mod(n\\,48)),scale=54:96:flags=area,format=gray", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return float(np.frombuffer(raw, np.uint8).reshape(-1, 96, 54)[:, 10:40, 6:48].mean())


def _save16(path: Path, mask: np.ndarray) -> None:
    """Máscara 0-1 como PNG de 16 bits, para que los degradados oscuros no hagan bandas."""
    Image.fromarray((np.clip(mask, 0, 1) * 65535).astype(np.uint16)).save(path)


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _shade(light: float, bottom: float) -> np.ndarray:
    """Se multiplica por la imagen: oscurece el cielo tras la frase (más cuanto más claro sea) y las esquinas."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    strength = float(np.clip((light - 12) / 90, 0.1, 0.42))
    top = 1 - strength * (1 - _smooth((y - bottom) / 300))
    r = np.hypot((x - W / 2) / (W * 0.72), (y - H * 0.55) / (H * 0.72))
    return top * (1 - 0.38 * np.clip(r - 0.45, 0, 1) ** 1.5)


# ------------------------------------------------------------------ render

def _graph(theme: str, seconds: float, fps: float, shift: int, text_y: int) -> str:
    parts = [
        # escalado de calidad y limpieza: quita bandas de los cielos y devuelve nitidez sin halos (CAS)
        f"[0:v]fps={fps:g},scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos+accurate_rnd+full_chroma_int,"
        f"crop={W}:{H},setsar=1,format=yuv444p10le,deband=1thr=0.006:2thr=0.006:3thr=0.006:range=20,cas=0.45,"
        "format=gbrp10le[clean]"]
    if shift:  # la imagen baja y el hueco de arriba se rellena con ella misma muy desenfocada, sin borde visible
        parts += [
            "[clean]split[m][n]",
            f"[n]scale={W // 8}:{H // 8}:flags=area,gblur=sigma=22,scale={W}:{H}:flags=bicubic,format=gbrp10le[soft]",
            f"[m]crop={W}:{H - shift}:0:0,pad={W}:{H}:0:{shift}[low]",
            "[3:v]format=gbrp10le[seam]", "[soft][low][seam]maskedmerge[clean2]"]
    parts += [
        # contraste suave y color
        f"[{'clean2' if shift else 'clean'}]curves=all='0/0.004 0.12/0.108 0.5/0.52 0.8/0.84 1/0.99',{GRADES[theme]},"
        "split[a][b]",
        # resplandor: solo las luces (luna, fuego, magia), muy difuminadas y sumadas
        f"[b]scale={W // 4}:{H // 4}:flags=area,curves=all='0/0 0.42/0 1/0.9',gblur=sigma=13,"
        f"scale={W}:{H}:flags=bicubic,format=gbrp10le[glow]",
        "[a][glow]blend=all_mode=screen:all_opacity=0.5[lit]",
        "[1:v]format=gbrp10le[shade]",
        "[lit][shade]blend=all_mode=multiply:shortest=1,format=gbrp[bg]",
        f"[bg][2:v]overlay=0:{text_y}:format=gbrp:eof_action=repeat,"
        f"fade=t=in:d=0.35,fade=t=out:st={seconds - 0.6:.3f}:d=0.6,"
        "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p,"
        "noise=c0s=5:c0f=t+u[out]"]
    return ";".join(parts)


def render_video(frase: str, autor: str, fuente: str, theme: str, take: Path, out_path: Path, seed: int = 0,
                 music: bool = False) -> float:
    """Genera el Reel a partir de la toma y devuelve su duración en segundos."""
    theme = theme if theme in PALETTES else "reflexion"
    subject = subject_top(take) * H
    shift = int(np.clip(SUBJECT_AT - subject, 0, MAX_SHIFT)) // 2 * 2
    room = int(np.clip(subject + shift - 24 - TEXT_TOP, 330, 620))
    block = TextBlock(frase, autor, fuente, theme, room)
    text_y = TEXT_TOP + round((room - block.height) * 0.45)
    print(f"  personajes desde el {subject / H:.0%} de la altura (imagen {shift} px más abajo); letra de {block.size} px, "
          f"bloque {text_y}-{text_y + block.height}", flush=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        shade, seam, wav = Path(tmp) / "shade.png", Path(tmp) / "seam.png", Path(tmp) / "music.wav"
        full = take
        if probe(take).width < W:
            full = Path(tmp) / "sharp.mkv"
            enhance(take, full, W, H)
            print("  toma limpia y ampliada con más nitidez", flush=True)
        if probe(full).seconds < SECONDS:
            longer = Path(tmp) / "long.mkv"
            print(f"  toma alargada: {extend(full, SECONDS, longer, one_way(take.stem))}", flush=True)
            full = longer
        info = probe(full)
        seconds, rate = min(int(info.seconds * info.fps + 0.01) / info.fps, SECONDS), f"{info.fps:g}"
        _save16(shade, _shade(sky_light(take), text_y + block.height))
        cw, ch = block.canvas
        cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(full),
               "-loop", "1", "-framerate", rate, "-i", str(shade),
               "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{cw}x{ch}", "-r", rate, "-i", "-"]
        if shift:
            _save16(seam, np.repeat(_smooth((np.arange(H, dtype=np.float32)[:, None] - shift) / SEAM), W, axis=1))
            cmd += ["-loop", "1", "-framerate", rate, "-i", str(seam)]
        if music:
            from .music import make_track
            make_track(theme, seed, wav)
            cmd += ["-i", str(wav)]
        cmd += ["-filter_complex", _graph(theme, seconds, info.fps, shift, text_y - PAD), "-map", "[out]"]
        cmd += ["-map", f"{4 if shift else 3}:a", "-c:a", "aac", "-b:a", "256k"] if music else ["-an"]
        # calidad alta: Instagram recomprime, y cuanto mejor llega, mejor queda (aq-mode 3 cuida lo oscuro). El tope de
        # datos deja 20 s en unos 40 MB: Telegram no admite más de 50
        cmd += ["-t", f"{seconds:.3f}", "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-profile:v", "high",
                "-level", "4.2", "-maxrate", "15M", "-bufsize", "30M", "-x264-params", "aq-mode=3:aq-strength=0.9",
                "-g", str(round(info.fps * 2)), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-color_range", "tv", "-movflags", "+faststart", str(out_path)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        try:
            for frame in block.frames(round(seconds * info.fps), info.fps):
                proc.stdin.write(frame)
        except BrokenPipeError:  # ffmpeg ya terminó (o falló: lo dice su código de salida)
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
            code = proc.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg terminó con código {code}")
    return seconds


def render_poster(video_path: Path, out_path: Path, at: float) -> None:
    """Extrae el fotograma del segundo `at` (con la frase ya completa) como miniatura o portada."""
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video_path),
                    "-frames:v", "1", "-pix_fmt", "yuvj420p", "-q:v", "2", str(out_path)], check=True)
