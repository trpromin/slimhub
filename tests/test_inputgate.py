"""Правило проекта (AGENTS.md): во всех страницах с полями ввода подключён web/inputgate.js — ввод включается только по OK."""
import re
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
