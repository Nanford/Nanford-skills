import struct
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bid_visuals import build_model
from dxf_outline import inspect, outline
from volume import normalize


def png_pixels(path):
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError("invalid PNG signature")
    parts, cursor = {}, 8
    while cursor < len(data):
        size, tag = struct.unpack_from(">I4s", data, cursor)
        payload = data[cursor+8:cursor+8+size]
        (crc,) = struct.unpack_from(">I", data, cursor+8+size)
        if crc != zlib.crc32(tag+payload):
            raise AssertionError("invalid PNG CRC")
        parts.setdefault(tag, []).append(payload)
        cursor += 12+size
    width, height = struct.unpack_from(">II", parts[b"IHDR"][0])
    pixels = zlib.decompress(b"".join(parts[b"IDAT"]))
    return width, height, pixels


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.source = inspect(ROOT / "examples" / "demo-outline.dxf")

    def model(self, **kwargs):
        options = {"layer": "BUILDING", "handle": None, "units": None,
                   "height": 6.4, "height_source": "示例", "demo": True}
        return build_model(self.source, **(options | kwargs))

    def test_declared_unit_evidence_and_dimensions(self):
        m = self.model(handle="100")
        self.assertEqual(m["source"]["unit"], "mm")
        self.assertEqual(m["source"]["entity_handle"], "100")
        self.assertAlmostEqual(m["dimensions_m"]["width"], 14.8)
        self.assertAlmostEqual(m["dimensions_m"]["depth"], 9.6)
        self.assertAlmostEqual(m["dimensions_m"]["height"], 6.4)
        self.assertAlmostEqual(m["footprint_m2"], 125.44)

    def test_missing_units_must_be_confirmed(self):
        self.source.update(unit_code=0, unit=None)
        with self.assertRaisesRegex(ValueError, "--unit"):
            self.model()
        self.assertEqual(self.model(units="mm")["source"]["unit_source"], "用户确认")

    def test_conflicts_and_missing_geometry_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "单位"):
            self.model(units="m")
        with self.assertRaisesRegex(ValueError, "匹配到0"):
            self.model(layer="other")
        with self.assertRaisesRegex(ValueError, "高度"):
            self.model(height=float("nan"))
        self.source["candidates"].append(self.source["candidates"][0])
        with self.assertRaisesRegex(ValueError, "匹配到2"):
            self.model()

    def test_invalid_outlines(self):
        with self.assertRaisesRegex(ValueError, "闭合"):
            outline([(70, "0")])
        with self.assertRaisesRegex(ValueError, "弧段"):
            outline([(70, "1"), (42, ".1")])
        with self.assertRaisesRegex(ValueError, "自交"):
            normalize([(0,0),(2,2),(0,2),(2,0)], 1)

    def test_cli_demo_exports_three_distinct_pngs_and_cannot_overwrite(self):
        with TemporaryDirectory() as folder:
            out = Path(folder) / "demo"
            command = [sys.executable, "-B", str(ROOT/"scripts"/"bid_visuals.py"),
                       "demo", "--out", str(out)]
            subprocess.run(command, check=True, capture_output=True)
            self.assertTrue((out/"model.json").is_file())
            self.assertTrue((out/"index.html").is_file())
            signatures = set()
            for path in out.glob("*.png"):
                width, height, pixels = png_pixels(path)
                self.assertEqual((width,height), (1800,1200))
                self.assertEqual(len(pixels), (width*3+1)*height)
                middle_row = pixels[(height//2)*(3*width+1):][:3*width+1]
                self.assertNotEqual(middle_row[1:4], middle_row[3*(width//2)+1:3*(width//2)+4])
                signatures.add(zlib.crc32(pixels))
            self.assertEqual(len(signatures), 3)
            result = subprocess.run(command, check=False, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(len(list(out.glob("*.png"))), 3)


if __name__ == "__main__":
    unittest.main()

