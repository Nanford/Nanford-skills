import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMMAND = [sys.executable, "-B", str(ROOT/"scripts"/"prepare_images.py")]


class ImagePrep(unittest.TestCase):
    def test_demo_outputs_only_reference_image(self):
        with TemporaryDirectory() as temp:
            out = Path(temp)/"demo"
            subprocess.run(COMMAND+["demo", "--out", str(out)], check=True, capture_output=True)
            self.assertEqual({p.name for p in out.iterdir()},
                             {"outline-reference.png","image-prompts.md","geometry.local.json","review.md"})
            self.assertTrue((out/"outline-reference.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            prompt = (out/"image-prompts.md").read_text(encoding="utf-8")
            self.assertEqual(prompt.count("## "), 3)
            self.assertIn("DEMO", prompt)
            result = subprocess.run(COMMAND+["demo", "--out", str(out)], capture_output=True)
            self.assertEqual(result.returncode, 2)

    def test_project_metadata_does_not_travel_into_image_prompts(self):
        with TemporaryDirectory() as temp:
            area = Path(temp)
            doc, out = area/"private-client-gate-7.dxf", area/"prepared"
            shutil.copy(ROOT/"examples"/"demo-outline.dxf", doc)
            subprocess.run(COMMAND+["prepare", str(doc), "--height-m","6.4",
                                    "--height-source","private-project-section-42",
                                    "--out",str(out)],check=True, capture_output=True)
            prompt = (out/"image-prompts.md").read_text(encoding="utf-8")
            facts = json.loads((out/"geometry.local.json").read_text(encoding="utf-8"))
            self.assertIn("未获授权", prompt)
            self.assertNotIn("private-", prompt)
            self.assertEqual(facts["source"]["drawing"], doc.name)
            self.assertEqual(facts["height_source"], "private-project-section-42")
            self.assertEqual(facts["dimensions_m"]["height"], 6.4)


if __name__ == "__main__":
    unittest.main()

