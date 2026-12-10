"""An engine may add services of its own (PROVIDERS); it never replaces a built-in one, and run() knows them before the profile check."""
import os
import sys
import types
import unittest

from leadforge import plugins
from leadforge.providers import ALL


class EngineProviders(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("LEADFORGE_ENGINE")

    def tearDown(self):
        ALL.pop("fake_people", None)
        sys.modules.pop("fake_engine_mod", None)
        if self.old is None:
            os.environ.pop("LEADFORGE_ENGINE", None)
        else:
            os.environ["LEADFORGE_ENGINE"] = self.old

    def _engine(self, *provs):
        mod = types.ModuleType("fake_engine_mod")
        mod.PROVIDERS = provs
        sys.modules["fake_engine_mod"] = mod
        os.environ["LEADFORGE_ENGINE"] = "fake_engine_mod"

    def test_added(self):
        p = types.SimpleNamespace(NAME="fake_people", CAPABILITIES=("people",))
        self._engine(p)
        plugins.load()
        self.assertIs(ALL["fake_people"], p)

    def test_built_in_never_replaced(self):
        before = ALL["serpapi"]
        self._engine(types.SimpleNamespace(NAME="serpapi", CAPABILITIES=("people",)))
        plugins.load()
        self.assertIs(ALL["serpapi"], before)


if __name__ == "__main__":
    unittest.main()
