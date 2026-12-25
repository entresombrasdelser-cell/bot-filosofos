"""Registro de frases publicadas (published.json).

`published` guarda los borradores ya enviados, en el orden del plan. Los que se mandaron antes de su turno (`bot.py
--adelantar`) esperan en `adelantados` hasta que les toca, porque el orden de los demás depende de cuántos van."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"published": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def entries(state: dict) -> list[dict]:
    """Borradores ya enviados, del más antiguo al más reciente."""
    return state["published"]


def early(state: dict) -> list[dict]:
    """Borradores enviados antes de su turno, que aún no ha llegado."""
    return state.get("adelantados", [])


def last_published_date(state: dict) -> date | None:
    """Día del último borrador diario. Los adelantados (llevan `turno`) no cuentan: son un extra."""
    days = [p["date"] for p in state["published"] if "turno" not in p]
    return date.fromisoformat(days[-1]) if days else None


def record(path: Path, state: dict, quote_id: str, autor: str, day: date, media_id: str, toma: str, seed: int,
           ahead: bool = False) -> None:
    """Apunta un envío. `seed` es su puesto en el plan; `ahead`, si se manda antes de que le toque."""
    entry = {"id": quote_id, "date": day.isoformat(), "autor": autor, "media_id": media_id}
    if toma:
        entry["toma"] = toma
    waiting = early(state)
    if ahead:
        waiting = sorted([*waiting, {**entry, "turno": seed}], key=lambda p: p["turno"])
    else:  # los adelantados a los que ya les tocaba pasan al registro, en su sitio
        state["published"] += [p for p in waiting if p["turno"] < seed] + [entry]
        waiting = [p for p in waiting if p["turno"] >= seed]
    state.pop("adelantados", None)
    if waiting:
        state["adelantados"] = waiting
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")
