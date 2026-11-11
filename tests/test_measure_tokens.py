"""S1-08: Claude oturum kayıtlarından yalnızca sayıları çıkaran araç (sentetik JSONL)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import measure_tokens as mt

SECRET = "SUPER-SECRET-PROMPT-TEXT-AIzaFAKE"


def line(obj):
    return json.dumps(obj, ensure_ascii=False)


def assistant(mid, usage, tools=()):
    content = [{"type": "text", "text": SECRET}]
    content += [{"type": "tool_use", "id": tid, "name": name, "input": {"cmd": SECRET}} for tid, name in tools]
    return {"type": "assistant", "requestId": "r" + mid,
            "message": {"id": mid, "role": "assistant", "usage": usage, "content": content}}


def tool_result(tid, text):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": text}]}}


class MeasureTokensTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name) / "proj"
        d.mkdir()
        rows = [
            {"type": "user", "message": {"role": "user", "content": SECRET}},
            assistant("m1", {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                             "cache_creation_input_tokens": 20}, tools=[("t1", "Read"), ("t2", "Grep")]),
            tool_result("t1", "x" * 300),
            tool_result("t2", [{"type": "text", "text": "y" * 50}]),
            # aynı mesajın akış tekrarı: ikinci kez sayılmamalı
            assistant("m1", {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                             "cache_creation_input_tokens": 20}),
            assistant("m2", {"input_tokens": 1, "output_tokens": 2}, tools=[("t3", "Read")]),
            tool_result("t3", "z" * 10),
            # tek API mesajı birden çok satıra bölünmüş: kullanım bir kez (alan başına en büyük),
            # araç bloğu sonraki satırda olsa da sayılmalı
            assistant("m3", {"input_tokens": 4, "output_tokens": 1}),
            assistant("m3", {"input_tokens": 4, "output_tokens": 9}, tools=[("t4", "Grep")]),
            tool_result("t4", "w" * 7),
        ]
        text = "\n".join(line(r) for r in rows) + "\nBU-SATIR-BOZUK{{{\n\n"
        (d / "a.jsonl").write_text(text, encoding="utf-8")
        (d / "empty.jsonl").write_text("", encoding="utf-8")

    def test_counts(self):
        r = mt.measure(Path(self.tmp.name))
        self.assertEqual(r["sessions"], 2)
        self.assertEqual(r["assistant_messages"], 3)
        self.assertEqual(r["usage"], {"input_tokens": 15, "output_tokens": 16,
                                      "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20})
        self.assertEqual(r["tools"]["Read"], {"calls": 2, "result_chars": 310})
        self.assertEqual(r["tools"]["Grep"], {"calls": 2, "result_chars": 57})
        self.assertEqual(r["skipped_bad_lines"], 1)

    def test_output_has_no_content(self):
        r = mt.measure(Path(self.tmp.name))
        blob = json.dumps(r, ensure_ascii=False) + mt.render(r)
        self.assertNotIn("SECRET", blob)
        self.assertNotIn("AIza", blob)
        self.assertNotIn("BOZUK", blob)

    def test_read_only_and_cli(self):
        before = {p: p.read_bytes() for p in Path(self.tmp.name).rglob("*.jsonl")}
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "measure_tokens.py"),
                              "--root", self.tmp.name, "--json"], capture_output=True, text=True, encoding="utf-8",
                             timeout=60, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["assistant_messages"], 3)
        self.assertNotIn("SECRET", out.stdout + out.stderr)
        self.assertEqual(before, {p: p.read_bytes() for p in Path(self.tmp.name).rglob("*.jsonl")})

    def test_missing_root_is_clean_error(self):
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "measure_tokens.py"),
                              "--root", str(Path(self.tmp.name) / "yok")], capture_output=True, text=True, encoding="utf-8",
                             timeout=60, check=False)
        self.assertEqual(out.returncode, 2)


if __name__ == "__main__":
    unittest.main()
