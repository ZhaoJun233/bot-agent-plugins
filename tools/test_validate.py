import copy
import hashlib
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from jsonschema import ValidationError
from validate import ROOT, load_json, safe_path, validate_archive, validate_index, validate_manifest


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_json(ROOT / "artifacts/release/manifest.json")

    def reject(self, key, value):
        manifest = copy.deepcopy(self.manifest)
        manifest[key] = value
        with self.assertRaises((ValueError, ValidationError)):
            validate_manifest(manifest)

    def test_valid_manifest(self):
        validate_manifest(self.manifest)

    def test_invalid_pins(self):
        for key, value in [("Version", "latest"), ("Version", "1.0.0+local"),
                           ("Version", "1.0.0-01"), ("Version", "1.0.0-alpha--beta"), ("ApiVersion", 2),
                           ("Sha256", "0" * 64), ("Sha256", "bad"),
                           ("Id", "system.agent"), ("Id", "preset.other.test"), ("Id", "test..bad"),
                           ("Id", "con"), ("TargetFramework", "net9.0"),
                           ("Permissions", ["*"]), ("EntryAssembly", "../Bad.dll"),
                           ("Extra", "unknown")]:
            with self.subTest(key=key, value=value):
                self.reject(key, value)

    def test_official_preset_and_privileged_field_gates(self):
        official = copy.deepcopy(self.manifest)
        official["Id"] = "preset.feature.music"
        official["Version"] = "1.1.0"
        official["TargetFramework"] = "net10.0"
        official["DownloadUrl"] = (
            "https://github.com/ZhaoJun233/bot-agent-plugins/releases/download/"
            "preset.feature.music-1.1.0/preset.feature.music-1.1.0.zip"
        )
        validate_manifest(official)
        forged_url = copy.deepcopy(official)
        forged_url["DownloadUrl"] = (
            "https://github.com/attacker/fork/releases/download/"
            "preset.feature.music-1.1.0/preset.feature.music-1.1.0.zip"
        )
        with self.assertRaisesRegex(ValueError, "Official preset release URL"):
            validate_manifest(forged_url)
        privileged = copy.deepcopy(self.manifest)
        privileged["Control"] = True
        with self.assertRaisesRegex(ValueError, "Privileged host declarations"):
            validate_manifest(privileged)

    def test_release_link(self):
        for url in ["http://example.com/plugin.zip", "https://github.com/a/b/releases/latest/download/plugin.zip",
                    self.manifest["DownloadUrl"] + "?variant=placeholder"]:
            self.reject("DownloadUrl", url)

    def test_settings(self):
        for setting in [{"Key": "token", "Label": "Token", "Type": "secret", "DefaultValue": "placeholder"},
                        {"Key": "choice", "Label": "Choice", "Type": "select", "Choices": []},
                        {"Key": "flag", "Label": "Flag", "Type": "boolean", "DefaultValue": "yes"},
                        {"Key": "count", "Label": "Count", "Type": "number", "DefaultValue": "NaN"}]:
            self.reject("Settings", [setting])

    def test_duplicate_settings(self):
        item = {"Key": "same", "Label": "Same", "Type": "string"}
        self.reject("Settings", [item, item])

    def test_dependencies(self):
        self.reject("Dependencies", [{"Id": self.manifest["Id"], "Version": "1.0.0"}])
        item = {"Id": "community.other", "Version": "1.0.0"}
        self.reject("Dependencies", [item, item])
        other = copy.deepcopy(self.manifest)
        other["Dependencies"] = [item]
        with self.assertRaises(ValueError):
            validate_index({"SchemaVersion": 1, "Plugins": [other]})

    def test_duplicate_release(self):
        with self.assertRaises(ValueError):
            validate_index({"SchemaVersion": 1, "Plugins": [self.manifest, self.manifest]})

    def test_paths(self):
        for name in ["../Bad.dll", "/Bad.dll", "a\\Bad.dll", "con.dll", "x/aux.dll", "x//bad.dll", "x:bad.dll", "x./bad.dll"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_path(name)

    def test_archive_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.zip"
            path.write_bytes(b"not an archive")
            with self.assertRaises(ValueError):
                validate_archive(path, self.manifest)

    def test_forbidden_archive_entries(self):
        for filename in ["install.sh", "Plugin.cs", "BotAgent.Core.dll", "BotAgent.Plugin.Contracts.dll", "../bad.dll"]:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "bad.zip"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr(filename, b"MZfake")
                manifest = copy.deepcopy(self.manifest)
                manifest["Sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                with self.assertRaises(ValueError):
                    validate_archive(path, manifest)

    def test_official_ui_plugins_csp_and_theme_hygiene(self):
        cases = (
            ("personal-todo", "todo-runtime.js"),
            ("scheduler", "scheduler-runtime.js"),
            ("stickers", "stickers-runtime.js"),
            ("token-quota", "token-quota-runtime.js"),
        )
        for folder, runtime_js in cases:
            with self.subTest(plugin=folder):
                pdir = ROOT / "plugins-src" / folder
                manifest = load_json(pdir / "manifest.template.json")
                self.assertEqual("2.0.2", manifest["Version"])
                expected_suffix = f"{manifest['Id']}-2.0.2/{manifest['Id']}-2.0.2.zip"
                self.assertTrue(manifest["DownloadUrl"].endswith(expected_suffix))
                assets = {a["Path"]: a["ContentType"] for a in manifest["Ui"]["Assets"]}
                self.assertEqual("text/html; charset=utf-8", assets.get("web/index.html"))
                self.assertEqual("text/css; charset=utf-8", assets.get("web/style.css"))
                self.assertEqual("text/javascript; charset=utf-8", assets.get(f"web/{runtime_js}"))

                html_text = (pdir / "web/index.html").read_text(encoding="utf-8")
                self.assertIn("./style.css", html_text)
                self.assertIn('id="close-btn"', html_text)
                self.assertIsNone(re.search(r"<style\b", html_text, re.I))
                self.assertIsNone(re.search(r"\bstyle\s*=", html_text, re.I))

                css_text = (pdir / "web/style.css").read_text(encoding="utf-8")
                self.assertIn(":root", css_text)
                self.assertIn(':root[data-theme="dark"]', css_text)
                for token in ("#1D4E89", "#5B9BD5", "#161B22", "[hidden]"):
                    self.assertIn(token, css_text)
                for forbidden in (
                    "transition: all",
                    "0.75rem",
                    "#145a4c",
                    "#4fb39d",
                    "#171a1d",
                    "#1b6599",
                    "#5fb0e5",
                    "#161c24",
                ):
                    self.assertNotIn(forbidden, css_text)

                js_text = (pdir / "web" / runtime_js).read_text(encoding="utf-8")
                for required in ("zba.ui.ready", "zba.ui.resize", "ResizeObserver", "dialog.close"):
                    self.assertIn(required, js_text)
                for forbidden_js in (".style.", "setProperty("):
                    self.assertNotIn(forbidden_js, js_text)


if __name__ == "__main__":
    unittest.main()
