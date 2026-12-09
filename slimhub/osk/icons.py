"""Значки клавиш, которые нарисованы, а не набраны шрифтом. Только cairo — без GTK.

«⇧» в шрифтах узкий и тонкий, на ТВ с дивана его почти не видно. Рисуем широкую стрелку,
как на клавиатурах телефонов, и показываем ею состояние Shift:
  off  — контур;
  once — заливка (следующая буква заглавная);
  lock — заливка и черта под стрелкой (Caps Lock).
Цвет задаёт вызывающий (cr.set_source_rgba) — тот же, что у подписей клавиш.
"""
from __future__ import annotations

# Стрелка в единичном квадрате: остриё вверху, ширина «плеч» — во всю ширину, ножка — 44 %.
_ARROW = ((0.5, 0.0), (1.0, 0.52), (0.72, 0.52), (0.72, 0.92), (0.28, 0.92), (0.28, 0.52), (0.0, 0.52))


def shift_box(w: float, h: float, mode: str) -> tuple[float, float, float, float]:
    """Место значка в клавише w×h: x, y, ширина, высота стрелки (черта Caps Lock — под ней)."""
    s = max(1.0, min(h * 0.46, w * 0.5))
    aw, ah = s * 1.15, s
    total = ah + (s * 0.24 if mode == "lock" else 0)
    return (w - aw) / 2, (h - total) / 2, aw, ah


def draw_shift(cr, w: float, h: float, mode: str = "off") -> None:
    x, y, aw, ah = shift_box(w, h, mode)
    lw = max(1.5, ah * 0.1)
    cr.save()
    cr.set_line_join(1)   # cairo.LINE_JOIN_ROUND
    cr.set_line_width(lw)
    for i, (px, py) in enumerate(_ARROW):
        (cr.move_to if i == 0 else cr.line_to)(x + px * aw, y + py * ah)
    cr.close_path()
    if mode == "off":
        cr.stroke()
    else:
        cr.fill_preserve()
        cr.stroke()
    if mode == "lock":
        by = y + ah + ah * 0.14
        cr.rectangle(x + 0.28 * aw - lw / 2, by, 0.44 * aw + lw, max(1.5, ah * 0.1))
        cr.fill()
    cr.restore()
