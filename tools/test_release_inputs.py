import unittest
from xml.etree import ElementTree

from validate import ROOT, load_json


class ReleaseInputTests(unittest.TestCase):
    def test_release_identities_and_host_minimum(self):
        expected = {"preset.feature." + name for name in (
            "digest", "documents", "knowledge", "music", "personal-todo", "poke", "profiles",
            "scheduler", "stickers", "token-quota", "vibes", "voice", "websearch")}
        official = sorted((ROOT / "plugins-src").glob("*/manifest.template.json"))
        self.assertEqual(expected, {load_json(path)["Id"] for path in official})
        self.assertEqual(13, len(official))
        hello = ROOT / "examples/HelloPlugin-0.1.0/plugin.json"
        echo = ROOT / "examples/PythonEcho-0.1.0.manifest.json"
        self.assertEqual("community.example.hello", load_json(hello)["Id"])
        self.assertEqual("community.example.python-echo", load_json(echo)["Id"])
        for path in [*official, hello, echo]:
            with self.subTest(path=path):
                m = load_json(path)
                self.assertEqual(("0.1.0", "0.1.0"), (m["Version"], m["MinimumHostVersion"]))
                pin = m["Id"] + "-0.1.0"
                self.assertEqual(f"https://github.com/ZhaoJun233/bot-agent-plugins/releases/download/{pin}/{pin}.zip", m["DownloadUrl"])
                if path != echo:
                    folder = path.parent if path == hello else path.parent / "backend"
                    project, = folder.glob("*.csproj")
                    self.assertEqual(m["Version"], ElementTree.parse(project).findtext(".//Version"))
                for contract in m.get("SharedContracts", []):
                    self.assertEqual("2.0.0.0", contract["Version"])
