import platform
import unittest
from pathlib import Path

from sym_model import CANDIDATES, REFERENCE, SEED


class SetupTest(unittest.TestCase):
    def test_python(self) -> None:
        pin = Path(__file__).resolve().parents[1] / ".python-version"
        self.assertEqual(platform.python_version(), pin.read_text().strip())

    def test_candidates(self) -> None:
        self.assertEqual(REFERENCE, "fastino/gliner2-multi-v1")
        self.assertEqual(
            {key: (value["family"], value["window"]) for key, value in CANDIDATES.items()},
            {
                REFERENCE: ("gliner2", 512),
                "fastino/gliner2-base-v1": ("gliner2", 512),
                "answerdotai/ModernBERT-base": ("tagger", 8192),
                "jhu-clsp/ettin-encoder-150m": ("tagger", 8192),
                "microsoft/deberta-v3-base": ("tagger", 512),
            },
        )
        for name, spec in CANDIDATES.items():
            with self.subTest(name=name):
                self.assertRegex(spec["revision"], r"^[0-9a-f]{40}$")

    def test_seed(self) -> None:
        self.assertIs(type(SEED), int)
        self.assertIn(SEED, range(2**32))
