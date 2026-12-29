"""Канал по названию, сказанному вслух: «россия один», «первый», «энтэвэ», «zdf»."""
from __future__ import annotations

import re

from slimhub.voice.intent import key, numbers_to_digits, ratio

CLOSE = 0.78      # ниже — это уже другой канал
# Буквы по названиям: модель иногда пишет «эн тэ вэ» вместо «НТВ»
SPELLED = {"эн": "н", "тэ": "т", "вэ": "в", "эс": "с", "эр": "р", "зэт": "z", "дэ": "d", "эф": "f", "бэ": "б", "ка": "к"}


def variants(text: str) -> set[str]:
    """Виды одной фразы для сравнения: как сказано, с числами цифрами, в именительном падеже, с буквами слитно."""
    text = " ".join(str(text).lower().replace("ё", "е").split())
    texts = {text, numbers_to_digits(text)}
    words = text.split()
    if words:
        # «включи Россию», «включи Звезду» — винительный падеж
        texts.add(" ".join(w[:-1] + "я" if w.endswith("ию") else w[:-1] + "а" if len(w) > 3 and w.endswith("у") else w
                           for w in words))
        if len(words) > 1 and all(w in SPELLED for w in words):
            texts.add("".join(SPELLED[w] for w in words))
    texts |= {numbers_to_digits(t) for t in list(texts)}
    return {key(t).replace(" ", "") for t in texts if key(t)}


def digits(k: str) -> str:
    return "".join(re.findall(r"\d", k))


def score(query: set[str], names: list[str]) -> float:
    """0…1. Цифры обязаны совпадать: «Россия 24» — не «Россия 1»."""
    best = 0.0
    for name in names:
        for n in variants(name):
            for q in query:
                if digits(q) != digits(n):
                    continue
                s = 1.0 if q == n else ratio(q, n) if min(len(q), len(n)) >= 4 else 0.0
                best = max(best, s)
    return best


def find(query: str, channels: list[dict], need: float = CLOSE) -> dict | None:
    """Самый похожий канал или None. При равенстве — тот, что выше в списке."""
    q = variants(query)
    if any(digits(v) for v in q):       # названо число: «россия два» — не «Россия», а только канал с двойкой
        q = {v for v in q if digits(v)}
    best, top = None, 0.0
    for c in channels:
        s = score(q, c.get("names") or [c["name"]])
        if s > top:
            best, top = c, s
        if top == 1.0:
            break
    return best if top >= need else None
