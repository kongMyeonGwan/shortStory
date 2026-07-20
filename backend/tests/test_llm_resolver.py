import unittest

from app.services.llm.resolver import Candidate, Resolver


class TestResolverDefaults(unittest.TestCase):
    def test_thinking_chain_first_is_backward_compatible(self):
        # First candidate must mirror the legacy single thinking_model (gpt-4o) so
        # migrating a call site changes nothing until that model fails.
        chain = Resolver(env={}).resolve("thinking")
        self.assertEqual(chain[0], Candidate("openai", "gpt-4o"))
        self.assertGreaterEqual(len(chain), 2)  # has at least one fallback

    def test_unknown_role_resolves_to_empty(self):
        self.assertEqual(Resolver(env={}).resolve("does-not-exist"), [])

    def test_resolve_returns_a_copy(self):
        r = Resolver(env={})
        a = r.resolve("thinking")
        a.append(Candidate("x", "y"))
        self.assertNotIn(Candidate("x", "y"), r.resolve("thinking"))


class TestResolverDeterminism(unittest.TestCase):
    def test_same_config_same_order(self):
        r1 = Resolver(env={}).resolve("image")
        r2 = Resolver(env={}).resolve("image")
        self.assertEqual(r1, r2)  # no shuffling/randomness


class TestResolverEnvOverride(unittest.TestCase):
    def test_csv_override(self):
        r = Resolver(env={"LLM_ROLE_THINKING": "openai:foo, openai:bar"})
        self.assertEqual(
            r.resolve("thinking"),
            [Candidate("openai", "foo"), Candidate("openai", "bar")],
        )

    def test_json_override(self):
        raw = '[{"provider":"anthropic","model":"claude"},{"provider":"openai","model":"gpt-4o"}]'
        r = Resolver(env={"LLM_ROLE_STRUCTURE": raw})
        self.assertEqual(
            r.resolve("structure"),
            [Candidate("anthropic", "claude"), Candidate("openai", "gpt-4o")],
        )

    def test_blank_override_keeps_default(self):
        r = Resolver(env={"LLM_ROLE_THINKING": "   "})
        self.assertEqual(r.resolve("thinking")[0], Candidate("openai", "gpt-4o"))

    def test_malformed_json_falls_back_to_default(self):
        r = Resolver(env={"LLM_ROLE_THINKING": "[not json"})
        self.assertEqual(r.resolve("thinking")[0], Candidate("openai", "gpt-4o"))

    def test_override_only_affects_named_role(self):
        r = Resolver(env={"LLM_ROLE_THINKING": "openai:only-this"})
        self.assertEqual(r.resolve("thinking"), [Candidate("openai", "only-this")])
        # formatting untouched
        self.assertEqual(r.resolve("formatting")[0], Candidate("openai", "gpt-4o-mini"))


if __name__ == "__main__":
    unittest.main()
