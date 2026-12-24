"""Cuándo toca el borrador: uno al día, a las 22:00 de BOT_TZ.

GitHub lanza las tareas programadas cuando puede, a menudo con muchas horas de retraso. Por eso `daily.yml` no se fía de
la hora a la que arranca: en cuanto despierta, pregunta aquí cuánto falta para las 22:00 y deja puesto un temporizador
(los entornos `espera-1h`…`espera-23h` del repositorio), que no ocupa ninguna máquina y sí es puntual.

Solo usa la biblioteca estándar: se ejecuta antes de instalar nada.
    python -m src.schedule   # imprime horas=<N>, horas2=<N> y dia=<AAAA-MM-DD> para el workflow
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import state as st

SEND_AT = time(22, 0)
LATE_UNTIL = time(2, 0)  # si a las 22:00 falló, aún se manda hasta esta hora de la madrugada
MARGIN = 15 * 60  # el bot despierta al menos estos segundos antes de la hora, para generar (si falta) y montar


@dataclass(frozen=True)
class Turn:
    day: date  # día al que corresponde el borrador
    wait: int  # segundos que faltan para mandarlo


def local_now() -> datetime:
    return datetime.now(ZoneInfo(os.environ.get("BOT_TZ") or "America/Santiago"))


def next_turn(now: datetime, last: date | None) -> Turn:
    """El próximo borrador, dado el día del último enviado."""
    today = now.date()
    yesterday = today - timedelta(days=1)
    if now.time() < LATE_UNTIL and last is not None and last < yesterday:
        return Turn(yesterday, 0)
    day = today if last is None or last < today else last + timedelta(days=1)
    target = datetime.combine(day, SEND_AT, tzinfo=now.tzinfo).astimezone(timezone.utc)
    return Turn(day, max(0, round((target - now.astimezone(timezone.utc)).total_seconds())))


def timer_hours(turn: Turn) -> tuple[int, int]:
    """Horas enteras de temporizador, repartidas en dos seguidos de 23 h como mucho: tras un envío manual por la mañana
    faltan más de 24 h para el siguiente. El resto (hasta ~1 h) lo espera el bot con el video ya montado."""
    total = max(0, turn.wait - MARGIN) // 3600
    first = min(total, 23)
    return first, min(total - first, 23)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    turn_ = next_turn(local_now(), st.last_published_date(st.load_state(root / "published.json")))
    print("horas={}\nhoras2={}".format(*timer_hours(turn_)))
    print(f"dia={turn_.day.isoformat()}")
