"""pyproject.toml carries the licence, the Python version, the pins and the test route, and stays in step."""

import json
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PyprojectMatchesPackage(unittest.TestCase):
    def setUp(self):
        self.meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_licence_version_python_and_name(self):
        project = self.meta["project"]
        domain = json.loads((ROOT / "domain.json").read_text(encoding="utf-8"))
        self.assertEqual(project["license"], "MIT")
        self.assertEqual(project["license-files"], ["LICENSE"])
        self.assertEqual(project["version"], domain["version"])
        self.assertEqual(project["requires-python"], ">=3.12")
        self.assertEqual(project["dependencies"], [])

    def test_every_pin_is_exact(self):
        pins = self.meta["build-system"]["requires"] + self.meta["project"]["optional-dependencies"]["test"]
        for pin in pins:
            with self.subTest(pin=pin):
                self.assertRegex(pin, r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*$")
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        for pin in self.meta["project"]["optional-dependencies"]["test"]:
            self.assertIn(pin, requirements)

    def test_modules_listed_are_the_production_modules(self):
        record = json.loads((ROOT / "public-edition.json").read_text(encoding="utf-8"))
        expected = sorted({m for m in record["production_modules"] if "." not in m} | {"public_edition"})
        self.assertEqual(self.meta["tool"]["setuptools"]["py-modules"], expected)
        for module in expected:
            self.assertTrue((ROOT / f"{module}.py").is_file(), module)
        self.assertEqual(self.meta["tool"]["setuptools"]["packages"], ["bindings", "capture"])

    def test_test_route_names_the_runner(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("python public_edition.py run", readme)
        self.assertEqual(self.meta["tool"]["pytest"]["ini_options"]["testpaths"], ["tests", "bindings/conformance"])


if __name__ == "__main__":
    unittest.main()
