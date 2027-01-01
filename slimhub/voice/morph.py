"""Падежи русских слов: «про трёх богатырей» должен находить «Три богатыря». Библиотеку pymorphy3 ставит install.sh в
/opt/slimhub-morph; без неё всё работает как раньше, только по похожести букв."""
from __future__ import annotations

import logging
import sys
from functools import lru_cache

LIB = "/opt/slimhub-morph"
log = logging.getLogger(__name__)

NAMES = ("Name", "Surn", "Patr")
CASES = {"про": "accs", "на тему": None, "о": "loct", "об": "loct", "обо": "loct"}


@lru_cache(maxsize=1)
def analyzer():
    """Словарь загружается при первом обращении; None — библиотеки нет."""
    if LIB not in sys.path:
        sys.path.append(LIB)
    try:
        import pymorphy3
        return pymorphy3.MorphAnalyzer()
    except Exception as e:  # noqa: BLE001 — нет библиотеки или словаря
        log.info("морфология недоступна: %s", e)
        return None


@lru_cache(maxsize=50000)
def forms(word: str) -> frozenset:
    """Начальные формы слова: «отца» → {«отец»}. Не русское слово или нет библиотеки — пусто."""
    m = analyzer()
    if m is None or not any("а" <= c <= "я" or c == "ё" for c in word):
        return frozenset()
    return frozenset(p.normal_form.replace("ё", "е") for p in m.parse(word))


def same(a: str, b: str) -> bool:
    return not forms(a).isdisjoint(forms(b))


def _parse(m, word: str, case: str | None):
    """Разбор слова в нужном падеже, иначе самый вероятный."""
    found = m.parse(word)
    return next((p for p in found if case and p.tag.case == case), found[0])


def nominative(query: str, prep: str = "про") -> str:
    """Тема после «про», «о» → как в названии: «трех богатырей» → «три богатыря», «отца солдата» → «отец солдата».
    Меняются только первое существительное со своими определениями и однородные с ним («машу и медведя»): то, что идёт
    дальше («… солдата», «… в черном»), в названии стоит в том же падеже, что и в речи."""
    m = analyzer()
    if m is None:
        return query
    case = CASES.get(prep)
    out, number, head, person = [], None, True, False
    for word in query.split():
        if word == "и":
            out.append(word)
            head, number, person = True, None, False
            continue
        p = _parse(m, word, case)
        name = any(t in p.tag for t in NAMES)
        if not head and not (person and name):
            out.append(word)
            continue
        want = {"nomn"}
        if p.tag.POS == "NUMR":
            number = p.normal_form
        elif p.tag.POS == "PREP" or p.tag.POS is None:
            head = False
            out.append(word)
            continue
        elif number in ("два", "три", "четыре"):       # «три богатыря», «две крепости»
            want = {"sing", "gent"} if p.tag.POS == "NOUN" else {"plur", "gent"}
        elif number:                                   # «семь самураев» — форма уже та
            want = None
        elif p.tag.number:
            want = {"nomn", p.tag.number}
        done = p.inflect(want) if want else None
        out.append(done.word if done else word)
        if p.tag.POS == "NOUN":
            head, person = False, name
    return " ".join(out)
