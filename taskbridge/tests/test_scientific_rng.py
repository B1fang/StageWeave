import random
import types
import unittest

from taskbridge.adapters.dpgen.rng import (bind_dpgen_numpy_rng,
                                  bind_dpgen_scientific_rng,
                                  bind_scientific_rng)
from taskbridge.adapters.scientific_rng import ScientificRNGProvider

try:
    import numpy as np
except ImportError:  # optional on the control-plane developer environment
    np = None


class ScientificRNGTests(unittest.TestCase):
    def test_logical_streams_are_stable_and_independent(self):
        provider = ScientificRNGProvider(42)
        a = provider.get_rng(0, "select", 0)
        b = provider.get_rng(0, "select", 0)
        self.assertEqual([a.randrange(100000) for _ in range(4)],
                         [b.randrange(100000) for _ in range(4)])
        self.assertNotEqual(provider.derive_seed(0, "select", 0),
                            provider.derive_seed(0, "select", 1))

    def test_binding_does_not_consume_process_global_random(self):
        module = types.SimpleNamespace(random=random)
        random.seed(991)
        before = random.getstate()
        provider = ScientificRNGProvider(42)
        with bind_dpgen_scientific_rng(provider, 0, "select", 0,
                                       modules=[module]):
            self.assertIsNot(module.random, random)
            values = [module.random.randrange(1000) for _ in range(3)]
        self.assertEqual(random.getstate(), before)
        expected = provider.get_rng(0, "select", 0)
        self.assertEqual(values, [expected.randrange(1000) for _ in range(3)])
        self.assertIs(module.random, random)

    def test_nested_bindings_restore_outer_stream(self):
        module = types.SimpleNamespace(random=random)
        provider = ScientificRNGProvider("seed")
        with bind_scientific_rng(provider.get_rng(0, "md"), [module]):
            outer = module.random.randrange(1000)
            with bind_scientific_rng(provider.get_rng(0, "select", 1), [module]):
                inner = module.random.randrange(1000)
            after = module.random.randrange(1000)
        outer_expected = provider.get_rng(0, "md")
        self.assertEqual(outer, outer_expected.randrange(1000))
        self.assertEqual(after, outer_expected.randrange(1000))
        self.assertEqual(inner, provider.get_rng(0, "select", 1).randrange(1000))

    @unittest.skipUnless(np is not None, "NumPy is optional for control-plane tests")
    def test_numpy_binding_is_module_local(self):
        module = types.SimpleNamespace(np=np)
        original = np.random.default_rng
        generator = np.random.default_rng(77)
        with bind_dpgen_numpy_rng(generator, [module]):
            values = module.np.random.normal(size=3)
            self.assertIs(module.np.random.default_rng(), generator)
        self.assertIs(np.random.default_rng, original)
        expected = np.random.default_rng(77).normal(size=3)
        self.assertTrue(np.array_equal(values, expected))


if __name__ == "__main__":
    unittest.main()
