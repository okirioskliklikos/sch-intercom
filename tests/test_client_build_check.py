"""tools/client_build_check: λίστα modules, βήματα χωρίς Windows, αναφορά αποτυχημένων imports."""
from pathlib import Path
import sys
import tempfile
import unittest

from tools import client_build_check as cbc


class ClientBuildCheckTests(unittest.TestCase):
    def test_app_modules(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "app"
            for name in ("client/__init__.py", "client/main.py", "client/__main__.py",
                         "shared/ui/theme.py", "shared/ui/__init__.py", "shared/__init__.py"):
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                (app / name).write_text("")
            self.assertEqual(cbc.app_modules(Path(folder)),
                             ["client", "client.main", "shared", "shared.ui", "shared.ui.theme"])

    def test_dependencies_cover_requirements(self):
        names = {name.split(".")[0] for name, _ in cbc.DEPENDENCIES}
        for needed in ("miniaudio", "numpy", "sounddevice", "pycaw", "winrt", "cryptography"):
            self.assertIn(needed, names)
        self.assertIn("PySide6.QtOpenGLWidgets", cbc.QT_MODULES)

    def test_failed_imports(self):
        self.assertEqual(cbc.failed_imports({"numpy": "", "miniaudio": ""}, ""), "")
        self.assertEqual(cbc.failed_imports({"numpy": "ImportError: x"}, ""), "numpy (ImportError: x)")
        self.assertIn("δεν έτρεξε", cbc.failed_imports(None, "boom"))

    def test_probe_with_running_python(self):
        """Το probe τρέχει σε άλλη Python και επιστρέφει JSON (εδώ: η Python των tests)."""
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)
            (tree / "app").mkdir()
            result, _ = cbc.run_probe(Path(sys.executable), cbc.IMPORT_PROBE, tree,
                                      "json", "no_such_module_xyz")
        self.assertEqual(result["json"], "")
        self.assertIn("ModuleNotFoundError", result["no_such_module_xyz"])

    def test_ps1_wrapper_has_bom(self):
        data = (Path(cbc.ROOT) / "tools" / "client_build_check.ps1").read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("client_build_check.py", data.decode("utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
