"""Step 2 tests: embedding / similarity / decay (spec 10, 3.2, 4).

Acceptance items locked here: 12, 13, 18 (and the fail-closed rule of 10).
"""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from embedding import EmbeddingClient, EmbeddingUnavailableError, cosine  # noqa: E402
from similarity import (combined_similarity, comparable_fields,  # noqa: E402
                        classify, is_empty)
from decay import activity, is_inactive  # noqa: E402
from helpers import fake_client, load_config, unit  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class TestEmbedding(unittest.TestCase):
    def test_cosine_known_values(self):
        self.assertAlmostEqual(cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(cosine([1, 0], [-1, 0]), -1.0)

    def test_empty_config_fails_closed(self):
        # Isolate from the machine's env: on a configured server the
        # embedding env file would otherwise make this client configured.
        import embedding as emb
        from unittest import mock
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("SELF_STATE_FEELING_EMBEDDING")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(emb, "ENV_FILE", "/nonexistent/radius.env"):
            client = EmbeddingClient(model="", provider="", url="", api_key="")
            with self.assertRaises(EmbeddingUnavailableError) as ctx:
                client.embed(["hello"])
        self.assertIn("not configured", str(ctx.exception))

    def test_failed_call_fails_closed_no_lexical_fallback(self):
        def boom(texts):
            raise ConnectionError("down")
        client = EmbeddingClient(model="m", provider="p", url="http://x",
                                 api_key="k", vector_fn=boom)
        with self.assertRaises(EmbeddingUnavailableError):
            client.field_similarity("a", "b")
        # No lexical fallback implementation exists in the module.
        # (The docstring names the banned methods to prohibit them; strip
        # docstrings and comments before scanning.)
        import ast
        import embedding as emb
        tree = ast.parse(open(emb.__file__, encoding="utf-8").read())
        code_names = {n.name for n in ast.walk(tree)
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for banned in ("tfidf", "levenshtein"):
            self.assertNotIn(banned, code_names)
        src_lines = [ln for ln in open(emb.__file__, encoding="utf-8")
                     if not ln.strip().startswith("#")]
        joined = "\n".join(src_lines)
        self.assertNotIn("def tfidf", joined)
        self.assertNotIn("def levenshtein", joined)

    def test_fixture_vectors_cosine(self):
        reg = {"a": unit([1, 0, 0]), "b": unit([0.9, 0.4359, 0])}
        client = fake_client(reg)
        self.assertAlmostEqual(client.field_similarity("a", "b"), 0.9, places=2)


class TestSimilarity(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_empty_vs_empty_is_not_a_match(self):
        # Acceptance 13: two records with cause/meaning both empty must not
        # collect cause/meaning weight for "agreeing on empty".
        a = {"cause": None, "meaning": "", "feeling": "累"}
        b = {"cause": "", "meaning": None, "feeling": "累"}
        comp = comparable_fields(a, b)
        self.assertEqual(comp, ["feeling"])

    def test_feeling_only_capped(self):
        # Acceptance 12a: cause+meaning empty, feeling nearly identical.
        reg = {"累死了": unit([1, 0, 0]), "累死了啊": unit([0.999, 0.0447, 0])}
        client = fake_client(reg)
        sim = client.field_similarity("累死了", "累死了啊")
        self.assertGreater(sim, 0.99)
        score, capped = combined_similarity(
            {"feeling": sim}, ["feeling"], self.cfg)
        self.assertTrue(capped)
        self.assertLessEqual(score, 0.74)
        # 0.74 is below the log threshold 0.75: capped, never a prompt,
        # never even a log entry as a duplicate.
        self.assertEqual(classify(score, self.cfg), "ignore")

    def test_partial_fields_renormalise(self):
        # Acceptance 12b: meaning empty on one side, cause+feeling comparable.
        # cause sim 0.9, feeling sim 0.5 -> (0.9*0.4 + 0.5*0.2) / 0.6 = 0.7667
        score, capped = combined_similarity(
            {"cause": 0.9, "feeling": 0.5}, ["cause", "feeling"], self.cfg)
        self.assertFalse(capped)
        self.assertAlmostEqual(score, (0.36 + 0.10) / 0.6, places=4)

    def test_empty_comparable_set_scores_zero(self):
        score, _ = combined_similarity({}, [], self.cfg)
        self.assertEqual(score, 0.0)

    def test_thresholds_from_config(self):
        self.assertEqual(classify(0.92, self.cfg), "prompt")
        self.assertEqual(classify(0.919, self.cfg), "log")
        self.assertEqual(classify(0.75, self.cfg), "log")
        self.assertEqual(classify(0.749, self.cfg), "ignore")


class TestDecay(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def _ep(self, days_ago):
        base = NOW - timedelta(days=days_ago)
        return {"updated_at": base.isoformat(), "decay_base_at": base.isoformat()}

    def test_decay_values(self):
        # Acceptance 18: 0 / 14 / 28 days -> ~1.0 / 0.5 / 0.25
        self.assertAlmostEqual(activity(self._ep(0), NOW, self.cfg), 1.0)
        self.assertAlmostEqual(activity(self._ep(14), NOW, self.cfg), 0.5)
        self.assertAlmostEqual(activity(self._ep(28), NOW, self.cfg), 0.25)

    def test_inactive_threshold_is_015_not_null(self):
        self.assertEqual(self.cfg["decay"]["inactive_threshold"], 0.15)
        # 0.5^(d/14) < 0.15 at ~38.3 days
        self.assertTrue(is_inactive(self._ep(40), NOW, self.cfg))
        self.assertFalse(is_inactive(self._ep(28), NOW, self.cfg))


if __name__ == "__main__":
    unittest.main(verbosity=2)
