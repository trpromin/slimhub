"""Строка над клавишами: текст поля ввода с курсором.

Программа присылает текст вокруг курсора после каждого изменения. WebKitGTK (лаунчер) присылает его
с опозданием на одно изменение: после нажатия «q» приходит ещё прежний текст. Поэтому после своей правки
показываем ожидаемый результат, пока программа присылает текст «до правки»; любой другой текст
(человек правил поле сам, фокус в другом поле) сразу заменяет ожидание.
"""
from __future__ import annotations


def byte_to_char(text: str, cursor: int) -> int:
    raw = text.encode("utf-8")
    cursor = max(0, min(cursor, len(raw)))
    return len(raw[:cursor].decode("utf-8", "ignore"))


class Mirror:
    def __init__(self):
        self.pred: tuple[str, int] | None = None   # ожидаемые текст и позиция курсора (в символах)
        self.stale: set[str] = set()                # тексты «до наших правок»

    def reset(self) -> None:
        self.pred = None
        self.stale.clear()

    def show(self, text: str | None, cursor_bytes: int) -> tuple[str, int] | None:
        """Что показать для пришедшего от программы текста (None — программа текст не сообщает)."""
        if text is None:
            self.reset()
            return None
        actual = (text, byte_to_char(text, cursor_bytes))
        if self.pred is None:
            return actual
        if actual[0] == self.pred[0] or text not in self.stale:
            self.reset()
            return actual
        return self.pred

    def edit(self, text: str | None, cursor_bytes: int, op: str, arg: str = "") -> None:
        """Наша правка: insert (arg — текст), back, left, right."""
        base = self.pred or (None if text is None else (text, byte_to_char(text, cursor_bytes)))
        if base is None:
            return
        t, c = base
        self.stale.add(t)
        if op == "insert":
            t, c = t[:c] + arg + t[c:], c + len(arg)
        elif op == "back" and c > 0:
            t, c = t[:c - 1] + t[c:], c - 1
        elif op == "left":
            c = max(0, c - 1)
        elif op == "right":
            c = min(len(t), c + 1)
        self.pred = (t, c)
