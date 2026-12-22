"""Regression checks for symbols lost during Word-to-text conversion."""
from pathlib import Path
import re
import json
import subprocess
import unittest


class SimulationSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "references/style-samples-simulation.md"
        cls.body = path.read_text(encoding="utf-8").split("## Cleaned Bilingual Sample", 1)[1]

    def test_numbers_and_bilingual_cross_reference(self):
        self.assertEqual(re.findall(r"\\tag\{9-(\d+)\}", self.body), [str(n) for n in range(1, 17)])
        self.assertIn("颗粒所受的外力在式（9-6）", self.body)
        self.assertIn("The external forces acting on the particle in Equation (9-6)", self.body)
        self.assertIn(r"m\mathbf{a} = \mathbf{F}\tag{9-7}", self.body)

    def test_variables_in_both_languages(self):
        for symbol in [r"\phi", r"\mathbf{T}", "I", r"\delta", r"\gamma", r"\varepsilon_{g}", r"d_{p}"]:
            self.assertGreaterEqual(self.body.count("$" + symbol + "$"), 2, symbol)
        for broken in ("denoted as ,", "where is the torque", "where and represent", "应力张量，，"):
            self.assertNotIn(broken, self.body)

    def test_math_is_recognized_by_pandoc(self):
        content = json.loads(subprocess.check_output(
            ["pandoc", "-f", "markdown+tex_math_dollars", "-t", "json"],
            input=self.body, text=True))
        def math(obj):
            if isinstance(obj, dict):
                if obj.get("t") == "Math":
                    yield obj["c"]
                for v in obj.values():
                    yield from math(v)
            elif isinstance(obj, list):
                for v in obj:
                    yield from math(v)
        items = list(math(content))
        self.assertEqual(sum(kind["t"] == "DisplayMath" for kind, _ in items), 16)
        self.assertGreaterEqual(sum(kind["t"] == "InlineMath" for kind, _ in items), 42)
        for _, formula in items:
            self.assertEqual(formula.count("{"), formula.count("}"))
            self.assertNotRegex(formula, r"(?<!\\)\b(?:mathbf|overline|varepsilon|nabla|frac|phi|gamma|lambda)\b")
