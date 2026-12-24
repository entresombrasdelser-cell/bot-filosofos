"""Lectura de frases.csv y elección de una frase no publicada."""
from __future__ import annotations

import csv
import hashlib
import random
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Quote:
    id: str
    frase: str
    autor: str
    fuente: str
    tema: str = "reflexion"
    escena: str = "camino"


def quote_id(frase: str) -> str:
    norm = " ".join(frase.lower().split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def load_quotes(path: Path) -> list[Quote]:
    """Lee el CSV (columnas frase, autor, fuente, tema, escena). Descarta vacías y duplicadas."""
    quotes: list[Quote] = []
    seen: set[str] = set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            frase = row.get("frase", "")
            if not frase:
                continue
            qid = quote_id(frase)
            if qid in seen:
                continue
            seen.add(qid)
            tema = row.get("tema", "") or "reflexion"
            escena = row.get("escena", "") or "camino"
            quotes.append(Quote(qid, frase, row.get("autor", ""), row.get("fuente", ""), tema, escena))
    return quotes


def pick_quote(quotes: list[Quote], used: list[str], seed: int) -> Quote:
    """Una frase al azar (fija por semilla) entre las que aún no han salido. Si ya salieron todas, empieza otra
    vuelta sin repetir las 60 más recientes."""
    done, recent = set(used), set(used[-60:])
    pending = [q for q in quotes if q.id not in done] or [q for q in quotes if q.id not in recent] or quotes
    if not pending:
        raise RuntimeError("frases.csv no tiene ninguna frase.")
    return random.Random(seed).choice(pending)
