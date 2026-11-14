"""P1-5: core/providers.py is documented as not wired and is not presented as usable."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def sources(*patterns):
    for pattern in patterns:
        yield from ROOT.glob(pattern)


class ProvidersStatusTests(unittest.TestCase):
    def test_runtime_does_not_import_the_provider_router(self):
        files = list(sources("main.py", "core/runtime.py", "hud/*.py", "tools/*.py"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("import providers", text)
                self.assertNotIn("ProviderRouter", text)
                if path.name == "page_data.py":
                    # HUD V2.1 only READS the static provider catalogue so the
                    # AI Core page can say "Not implemented"; no routing.
                    self.assertEqual(
                        text.count("core.providers"),
                        text.count("from core.providers import KNOWN_PROVIDERS"),
                    )
                else:
                    self.assertNotIn("core.providers", text)

    def test_the_agent_is_not_told_providers_exist(self):
        prompt = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
        lowered = prompt.lower()
        for word in ("providerrouter", "providers.py", "ollama", "groq"):
            self.assertNotIn(word, lowered)

    def test_module_and_doc_state_it_is_not_wired(self):
        module = (ROOT / "core" / "providers.py").read_text(encoding="utf-8")
        self.assertIn("NOT wired into the runtime", module)
        doc = (ROOT / "docs" / "development" / "providers-status.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("bağlı DEĞİL", doc)

    def test_only_gemini_is_marked_implemented(self):
        from core.providers import KNOWN_PROVIDERS

        implemented = [p.name for p in KNOWN_PROVIDERS if p.implemented]
        self.assertEqual(implemented, ["gemini"])


if __name__ == "__main__":
    unittest.main()
