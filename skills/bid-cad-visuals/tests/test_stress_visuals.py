import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from bid_visuals import build_model
from dxf_outline import inspect, layer_role
from read_drawing import cad_index, pdf_search
from stress_visuals import run


class Corpus(unittest.TestCase):
    def setUp(self):
        path = TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.root = Path(path.name)
        self.out = self.root/"out"
        self.original = (ROOT/"examples/demo-outline.dxf").read_text(encoding="utf-8")
        self.dxf = self.root/"input.dxf"
        self.dxf.write_text(self.original, encoding="utf-8")

    def test_layer_filter_leaves_index_and_blocks_manual_handle(self):
        for layer in ("A-FURN", "A-FLOR-FIXT", "A-SITE-PAVE", "装饰|家具", "x$0$A-DIMS-2", "图框"):
            with self.subTest(layer=layer):
                self.dxf.write_text(self.original.replace("BUILDING", layer), encoding="utf-8")
                idx = cad_index(self.dxf, None)
                self.assertEqual(idx["outline_review_count"], 0)
                self.assertEqual(idx["candidate_layers"], {layer: 1})
                self.assertEqual(idx["candidates"][0]["excluded_from_massing"], layer_role(layer))
                with self.assertRaisesRegex(ValueError, "不能直接用作单体体量"):
                    build_model(inspect(self.dxf), layer, "100", None, 4, "测试高度", False)
        for layer in ("BUILDING", "模型|建筑外边线", "FURNACE", "A-FOOTPRINT", "A-WALL"):
            self.assertIsNone(layer_role(layer))

    def test_inconsistent_insunits_rejected(self):
        self.dxf.write_text(self.original.replace("$INSUNITS\n70\n4", "$INSUNITS\n70\n4\n9\n$INSUNITS\n70\n1"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "单位声明冲突"):
            inspect(self.dxf)

    def test_crosscheck_unit_order_and_tolerance(self):
        source = inspect(self.dxf)
        def volume(xy, tolerance=None):
            return build_model(source, "BUILDING", "100", None, 4, "测试高度", False,
                               check_span_m=xy, span_tolerance_m=tolerance)
        self.assertEqual(volume([14.8,9.6])["source"]["check_span_m"], [14.8, 9.6])
        for xy in ([9.6,14.8], [14800,9600], [float("nan"), 9.6], [14.8, 9.61]):
            with self.assertRaises(ValueError):
                volume(xy)
        volume([14.8,9.61], .02)
        for v in (-1, float("nan"), float("inf"), 10):
            with self.assertRaises(ValueError):
                volume([14.8,9.6], v)

    def test_span_check_by_layer_and_nonexistent_layer(self):
        cases = [dict(path="input.dxf", span_check=dict(layer=layer, xy_m=xy))
                 for layer, xy in (("BUILDING", [14.8,9.6]), ("BUILDING", [9.6,14.8]), ("NONE", [1,1]))]
        outcome = run(self.root, cases, self.out)
        self.assertEqual(outcome["counts"], {"matched": 1, "error": 2})
        self.assertEqual(outcome["rows"][0]["result"]["checked_xy_m"], [14.8,9.6])

    def test_portable_examples_and_cross_view_errors(self):
        folder = ROOT/"examples"
        cases = json.loads((folder/"stress.json").read_text(encoding="utf8"))
        result = run(folder, cases, self.out)
        self.assertEqual(result["counts"], {"matched": 3}, result)
        self.assertEqual(result["rows"][2]["result"]["rejected"], 6)

    def test_old_entities_and_unknown_units_are_not_empty(self):
        self.dxf.write_text("0\nSECTION\n2\nENTITIES\n0\nINSERT\n2\nB1\n0\nPOLYLINE\n0\nENDSEC\n0\nEOF\n", encoding="ascii")
        idx = cad_index(self.dxf, None)
        self.assertEqual(idx["outline_review_count"], 0)
        for term in ("块引用", "单位不明", "旧式", "不能据此认定空图"):
            self.assertIn(term, "".join(idx["review_flags"]))

    def test_continues_after_bad_input_duplicate_and_mismatch(self):
        one = {"path": "input.dxf"}
        (self.root/"bad.dxf").write_text("0\nSECTION\n")
        cases = [{"path": "../input.dxf"}, {"path": "bad.dxf"}, dict(one, sha256="0"*64),
                 dict(one, expect={"unit": "in"}), dict(one, expect={"unit": "mm", "raw": 1}), one]
        data = run(self.root, cases, self.out)
        self.assertEqual(data["counts"], {"error": 4, "matched": 1, "read": 1})
        self.assertEqual(data["unique"], 2)
        self.assertTrue(data["rows"][-1]["duplicate"])
        self.assertEqual(json.loads((self.out/"stress.local.json").read_text(encoding="utf8")), data)
        with self.assertRaises(FileExistsError):
            run(self.root, cases, self.out)

    def test_negative_layers_and_control_are_independent(self):
        self.dxf.write_text(self.original.replace("BUILDING", "家具"), encoding="utf-8")
        case = {"path": "input.dxf", "negative_layers": ["家具"]}
        data = run(self.root, [case, dict(case, negative_layers=["铺装"])], self.out)
        self.assertEqual(data["rows"][0]["result"]["blocked"], 1)
        self.assertEqual(data["counts"], {"error": 1, "matched": 1})

    def test_texture_channel_not_color_or_building(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("图像回归需 Pillow")
        names = ["brick_base_color.jpg", "timber_Color_AO.jpg", "brick_NormalGL.jpg", "plan.jpg"]
        for n in names:
            Image.new("RGB", (8, 6)).save(self.root/n)
        rows = run(self.root, [{"path": n} for n in names], self.out)["rows"]
        self.assertEqual([r["result"]["role"] for r in rows], ["color","channel","channel","reference"])

    def test_pdf_search_exposes_glyph_problems_and_keeps_hits(self):
        from unittest.mock import MagicMock
        pages = []
        for content in ["", "施工\ufffd", "施工\ue011", "施工工艺"]:
            page = MagicMock()
            page.get_text.return_value = content
            pages.append(page)
        with patch("read_drawing.pdf_module") as pdf:
            doc = pdf.return_value.open.return_value.__enter__.return_value
            doc.__len__.return_value = 4
            doc.__iter__.return_value = iter(pages)
            doc.needs_pass = False
            d = pdf_search(None, "施工")
        self.assertEqual(d["no_text_pages"], [1])
        self.assertEqual(d["suspect_text_pages"], [2,3])
        self.assertEqual([m["page"] for m in d["matches"]], [2,3,4])


if __name__ == "__main__":
    unittest.main()
