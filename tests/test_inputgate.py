"""Правило проекта (AGENTS.md): во всех страницах с полями ввода подключён web/inputgate.js — ввод включается только по OK."""
import re
import unittest
from pathlib import Path

from slimhub.osk.im import FieldState

ROOT = Path(__file__).resolve().parent.parent


class TestInputGate(unittest.TestCase):
    def test_pages_with_inputs_load_gate(self):
        pages = [p for p in (ROOT / "slimhub").rglob("*.html") if "node_modules" not in p.parts]
        self.assertTrue(pages)
        for page in pages:
            text = page.read_text(encoding="utf-8")
            scripts = [(page.parent / m).resolve() for m in re.findall(r'<script[^>]+src="([^"]+)"', text)]
            code = text + "".join(s.read_text(encoding="utf-8") for s in scripts if s.suffix == ".js" and s.exists() and s.is_relative_to(ROOT))
            if re.search(r"<input|<textarea|createElement\(['\"](?:input|textarea)", code):
                self.assertIn("inputgate.js", text, f"{page.relative_to(ROOT)}: поля ввода без inputgate.js")

    def test_gate_locks_fields_on_arrival(self):
        js = (ROOT / "slimhub/web/inputgate.js").read_text(encoding="utf-8")
        self.assertIn("MutationObserver", js)         # поле заперто с момента появления, а не только по focusin
        self.assertIn("HTMLElement.prototype.focus.call", js)   # и до фокуса из кода

    def test_locked_mark_is_known_to_keyboard(self):
        js = (ROOT / "slimhub/web/inputgate.js").read_text(encoding="utf-8")
        self.assertIn("MARK = { autocapitalize: 'characters', spellcheck: 'false' }", js)
        # то, что WebKitGTK передаёт методу ввода для такой метки: обычное поле и пароль
        self.assertTrue(FieldState(active=True, hints=0x10).locked)
        self.assertTrue(FieldState(active=True, hints=0xd0, purpose="password").locked)
        for hints in (0x0, 0x2, 0x12, 0xc0, 0xd2):
            self.assertFalse(FieldState(active=True, hints=hints).locked, hex(hints))


if __name__ == "__main__":
    unittest.main()
