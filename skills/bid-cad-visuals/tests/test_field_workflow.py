"""用合成资料复现历史工程中的分区、图签、资料缺失和跨项目混用风险。"""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))

from project_survey import survey
from read_drawing import read
from prepare_board import prepare as board


class FieldWorkflow(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.out = self.work/"结果"

    def run_cli(self, script, *args, status=0):
        p = subprocess.run([sys.executable, "-B", str(ROOT/"scripts"/script), *args],
                           encoding="utf-8", capture_output=True)
        self.assertEqual(p.returncode, status, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p

    def file(self, name, data=b""):
        path = self.work/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
        return path

    def test_history_isolation_and_missing_drawing(self):
        self.file("历史/幼儿园/图纸/01_A区域墙体拆除图.pdf")
        self.file("历史/幼儿园/图纸/01_B区域墙体拆除图.pdf")
        self.file("历史/幼儿园/bid-projects/旧图纸/01_C区域墙体拆除图.pdf")
        self.file("历史/利旧改造/清单.xls")
        self.file("历史/利旧改造/回归-旧版/屋面.dwg")
        self.file("历史/利旧改造/图纸/总图.bak")
        self.file("历史/利旧改造/图纸/建施-图纸目录.pdf")
        self.file("历史/利旧改造/图纸/图框.dwg")
        self.file("历史/利旧改造/图纸.zip")
        self.run_cli("project_survey.py", self.work/"历史", "--corpus", "--out", self.out)
        items = json.loads((self.out/"survey.local.json").read_text(encoding="utf-8"))
        projects = {p["profile"]: p for p in items}
        self.assertEqual(set(projects), {"interior", "reuse"})
        self.assertEqual(projects["reuse"]["plans"], [])
        self.assertEqual(projects["reuse"]["counts"], {})
        self.assertTrue(projects["reuse"]["issues"])
        refs = projects["interior"]["plans"][0]["sources"]
        self.assertEqual({r["path"] for r in refs}, {"图纸/01_A区域墙体拆除图.pdf", "图纸/01_B区域墙体拆除图.pdf"})
        self.run_cli("project_survey.py", self.work/"历史", "--corpus", "--out", self.out, status=2)

    def test_ancillary_structures_do_not_supply_housing_facade(self):
        self.file("农村住房/图纸/污水池/建施平面图.pdf")
        self.file("农村住房/图纸/1号楼基础平面图.pdf")
        self.file("农村住房/图纸/1号楼结构计算书.pdf")
        project = survey(self.work/"农村住房", self.out)
        self.assertEqual(project["counts"], {"pdf": 2})
        self.assertEqual(project["plans"][1]["sources"], [])
        self.assertEqual(len(project["plans"][0]["sources"]), 1)

    def test_conflicting_floor_names_are_retained_and_flagged(self):
        self.file("幼儿园/图纸/装饰_3F-APL-01_二层A区域墙体拆除图.pdf")
        self.file("幼儿园/图纸/装饰_3F-APL-02_三层A区域新增墙体改造图.pdf")
        result = survey(self.work/"幼儿园", self.out)
        self.assertEqual(result["counts"]["pdf"], 2)
        self.assertEqual(len([s for s in result["issues"] if "3F-APL-01" in s]), 1)
        self.assertFalse(any("3F-APL-02" in s for s in result["issues"]))

    def test_ambiguous_professions_remain_unassigned(self):
        self.file("工程/图纸/园建总图.dwg")
        self.file("工程/图纸/排水大样.dwg")
        result = survey(self.work/"工程", self.out)
        self.assertIsNone(result["profile"])
        self.assertEqual(set(result["suggestions"]), {"landscape", "drainage"})
        result = survey(self.work/"工程", self.out, "drainage")
        self.assertEqual(result["plans"][1]["sources"][0]["path"], "图纸/排水大样.dwg")

    @unittest.skipUnless(find_spec("docx"), "需要 python-docx")
    def test_scope_is_traced_to_answer_and_following_paragraph(self):
        from docx import Document
        p = self.file("标段/澄清答疑.docx")
        doc = Document()
        doc.add_paragraph("哪些项目不计入本次招标范围？")
        doc.add_paragraph("移动家具。")
        doc.add_table(1, 1).cell(0, 0).text = "门头取消"
        doc.save(p)
        rows = survey(p.parent, self.out)["clues"]
        self.assertTrue(any("移动家具" in r["context"] and "段1" in r["location"] for r in rows))
        self.assertTrue(any("门头" in r["context"] and "表1" in r["location"] for r in rows))

    @unittest.skipUnless(find_spec("pymupdf"), "需要 PyMuPDF")
    def test_rotated_pdf_respects_display_crop_and_keeps_record_local(self):
        import pymupdf as pdf
        doc = pdf.open()
        page = doc.new_page(width=400, height=200)
        page.insert_text((45, 45), "TOP")
        page.insert_text((330, 155), "BOTTOM")
        page.set_rotation(90)
        p = self.file("旋转图.pdf", doc.tobytes())
        doc.close()
        for options in ({"page": 2}, {"page": 0}, {"page": 1, "clip": [0.4, 1, 0.2, 0]}):
            with self.assertRaises(ValueError):
                read(p, self.out, **options)
            self.assertFalse(self.out.exists())
        data = read(p, self.out, page=1, clip=[0, 0, 1, .5], gray=True)
        self.assertIn("TOP", data["text"])
        self.assertNotIn("BOTTOM", data["text"])
        pic = pdf.Pixmap(str(self.out/"page.local.png"))
        self.assertEqual(pic.width, pic.height)
        self.assertEqual(pic.n, 1)
        self.assertLess(min(pic.samples), 100)
        self.assertEqual(data["sha256_png"], sha256((self.out/"page.local.png").read_bytes()).hexdigest())

    @unittest.skipUnless(find_spec("pymupdf"), "需要 PyMuPDF")
    def test_catalog_page_is_not_a_drawing_number(self):
        import pymupdf as pdf
        doc = pdf.open()
        doc.new_page()
        page = doc.new_page()
        page.insert_text((30, 35), "图纸目录\nSS-BZ-01~02\n甲村泵站平剖面图", fontname="china-s")
        doc.new_page()
        doc.new_page().insert_text((30, 35), "甲村泵站平剖面图\nSS-JBZ-02", fontname="china-s")
        f = self.file("高标准农田/图纸/甲村_已替换.pdf", doc.tobytes())
        doc.close()
        data = survey(f.parent.parent, self.out)
        ref = data["plans"][2]["sources"][0]
        self.assertEqual(ref["entries"][0]["number"], "SS-BZ-01~02")
        self.assertEqual(ref["entries"][0]["catalog_page"], 2)
        result = read(f, self.out, keyword="泵站")
        self.assertEqual(result["no_text_pages"], [1, 3])
        self.assertEqual([m["page"] for m in result["matches"]], [2, 4])
        self.assertTrue(result["matches"][0]["catalog_hint"])
        self.assertEqual(result["matches"][1]["number_candidates"], ["SS-JBZ-02"])
        self.assertFalse((self.out/"page.local.png").exists())

    def test_paper_space_and_model_are_separate(self):
        src = (ROOT/"examples"/"demo-outline.dxf").read_text(encoding="utf-8")
        paper = ("0\nLWPOLYLINE\n67\n1\n5\nFRAME\n8\nSHEET\n70\n1\n"
                 "10\n0\n20\n0\n10\n100\n20\n0\n10\n100\n20\n100\n"
                 "0\nATTRIB\n67\n1\n5\nA09\n1\n木平台做法\n"
                 "0\nMTEXT\n5\nB01\n3\n沟槽\n1\n大样\n")
        src = src.replace("0\nENDSEC\n0\nEOF", paper+"0\nENDSEC\n0\nEOF")
        p = self.file("图 纸.dxf", src.encode("gb18030"))
        data = read(p, self.out, keyword="木平台")
        self.assertEqual(data["text_count"], 2)
        self.assertEqual([r["space"] for r in data["texts"]], ["paper"])
        self.assertEqual([r["handle"] for r in data["candidates"]], ["100"])
        self.assertEqual(data["candidate_layers"], {"BUILDING": 1})
        self.assertEqual(data["sha256"], sha256(p.read_bytes()).hexdigest())
        self.assertEqual(read(p, self.work/"检索", keyword="沟槽大样")["texts"][0]["space"], "model")
        with self.assertRaises(ValueError):
            read(p, self.out)

    def test_conversion_and_invalid_dxf_fail_without_publishing(self):
        p = self.file("原始.dwg", b"AC1032")
        with self.assertRaises(ValueError):
            read(p, self.out, oda=self.work/"missing.exe")
        self.assertEqual(p.read_bytes(), b"AC1032")
        for bad in (b"AutoCAD Binary DXF\0", b"0\nSECTION\n2\nENTITIES\n0\nEOF\n",
                    b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\n"):
            with self.assertRaises(ValueError):
                read(self.file("bad.dxf", bad), self.out)
            self.assertFalse(self.out.exists())

    def test_large_dxf_skips_unneeded_sections_and_retains_handle(self):
        # 合册图中的块定义可能比实际模型空间大得多。
        src = (ROOT/"examples"/"demo-outline.dxf").read_bytes()
        path = self.work/"large.dxf"
        with path.open("wb") as stream:
            stream.write(b"0\nSECTION\n2\nBLOCKS\n")
            chunk = (b"999\n" + b"x"*245 + b"\n")*1000
            for _ in range(135):
                stream.write(chunk)
            stream.write(b"0\nENDSEC\n"+src)
        self.assertGreater(path.stat().st_size, 32*1024*1024)
        result = read(path, self.out)
        self.assertEqual(result["candidates"][0]["handle"], "100")

    def test_board_modes_separate_shared_base_from_stages(self):
        examples = json.loads((ROOT/"examples"/"boards.json").read_text(encoding="utf-8"))
        for mode, spec in examples.items():
            folder = self.out/mode
            spec["basis"] = "private-base"
            if mode == "overlap":
                spec["window"] = "private-window"
            spec["items"][0]["source"] = "private-detail"
            spec["items"][0]["label"] = "</script><i>"
            if mode != "phases":
                spec["items"][0]["target"] = "local-target</script><i>"
            tasks = board(spec, folder)
            prompts = (folder/"image-prompts.md").read_text(encoding="utf-8")
            html = (folder/"board.local.html").read_text(encoding="utf-8")
            review = (folder/"review.local.md").read_text(encoding="utf-8")
            self.assertEqual(prompts.count("## "), 6 if mode == "phases" else 1)
            # 只取发给生图工具的画面内容，排除本地文件名、图题和证据。
            payloads = [line.strip() for line in prompts.splitlines() if line.startswith("    ")]
            self.assertEqual(payloads, [task.prompt for task in tasks])
            self.assertNotIn("</script><i>", "".join(payloads))
            self.assertFalse(list(folder.glob("*.png")))
            self.assertEqual(tasks[0].references, ())
            if mode == "phases":
                first, second, *rest = tasks
                self.assertEqual(second.references, (first.filename,))
                for previous, current in zip(tasks[1:], rest):
                    self.assertEqual(current.references, (first.filename, previous.filename))
                self.assertEqual(len({t.filename for t in tasks}), len(spec["items"]))
            else:
                self.assertEqual(len(tasks), 1)
                self.assertIn("local-target", html)
                self.assertIn("local-target", review)
                self.assertNotIn("local-target", prompts)
                if mode == "parts":
                    self.assertNotIn("同一时段分区作业", tasks[0].prompt)
                    self.assertNotIn("共同时间窗", review)
                elif mode == "overlap":
                    self.assertIn("private-window", review)
                for item in spec["items"]:
                    self.assertIn(item["show"], tasks[0].prompt)
            self.assertNotIn("private-", prompts+html)
            self.assertIn("private-detail", review)
            self.assertNotIn("</script><i>", html)
            self.assertNotIn("/*BOARD_CONFIG*/", html)
            with self.assertRaises(FileExistsError):
                board(spec, folder)
        del examples["overlap"]["window"]
        with self.assertRaisesRegex(ValueError, "window"):
            board(examples["overlap"], self.work/"invalid")
        del examples["risks"]["items"][1]["source"]
        with self.assertRaisesRegex(ValueError, "source"):
            board(examples["risks"], self.work/"invalid")

    def test_parts_require_visible_targets_and_keep_legacy_plans_readable(self):
        examples = json.loads((ROOT/"examples"/"boards.json").read_text(encoding="utf-8"))
        parts = examples["parts"]
        for target in ("  ", None, []):
            parts["items"][0]["target"] = target
            with self.assertRaisesRegex(ValueError, "target"):
                board(parts, self.out)
            self.assertFalse(self.out.exists())
        for mode in ("risks", "overlap"):
            spec = examples[mode]
            for item in spec["items"]:
                del item["target"]
            board(spec, self.out/mode)
            html = (self.out/mode/"board.local.html").read_text(encoding="utf-8")
            self.assertIn(spec["items"][0]["show"], html)

    def test_one_visible_object_needs_no_second_pin_or_implied_sequence(self):
        examples = json.loads((ROOT/"examples"/"boards.json").read_text(encoding="utf-8"))
        for mode, spec in examples.items():
            spec["items"] = spec["items"][:1]
            folder = self.out/mode
            if mode in ("phases", "overlap"):
                with self.assertRaisesRegex(ValueError, "2 至 6"):
                    board(spec, folder)
            else:
                self.assertEqual(len(board(spec, folder)), 1)

    def test_massing_inputs_use_outline_and_same_first_view(self):
        self.run_cli("prepare_images.py", "demo", "--out", self.out)
        prompts = (self.out/"image-prompts.md").read_text(encoding="utf-8")
        views = prompts.split("## ")[1:]
        self.assertEqual(len(views), 3)
        for view in views:
            self.assertIn("outline-reference.png", view)
            payload, = [s for s in view.splitlines() if s.startswith("    ")]
            self.assertNotIn(".png", payload)
        for view in views[1:]:
            self.assertIn("01-birdseye.png", view)
        self.assertNotIn("02-low-angle.png", views[2])
        self.assertEqual([p.name for p in self.out.glob("*.png")], ["outline-reference.png"])

    def test_scene_keeps_evidence_out_of_prompt_and_rejects_empty_source(self):
        args = ["scene", "--profile", "interior", "--subject", "隔墙交接",
                "--show", "墙角", "--show", "门洞", "--exclude", "家具",
                "--monochrome", "--aspect", "4:3", "--out", self.out, "--source"]
        self.run_cli("prepare_images.py", *args, " ", status=2)
        self.assertFalse(self.out.exists())
        self.run_cli("prepare_images.py", *args, "private-02", "--source", "private-09")
        prompt = (self.out/"image-prompts.md").read_text(encoding="utf-8")
        facts = json.loads((self.out/"scene.local.json").read_text(encoding="utf-8"))
        self.assertEqual(facts["sources"], ["private-02", "private-09"])
        self.assertNotIn("private", prompt)
        payload, = [s for s in prompt.splitlines() if s.startswith("    ")]
        self.assertNotIn("01-scene.png", payload)
        for value in ("4:3", "黑白灰", "门洞", "家具"):
            self.assertIn(value, payload)
        self.assertFalse(list(self.out.glob("*.png")))
        self.run_cli("prepare_images.py", *args, "private-03", status=2)


if __name__ == "__main__":
    unittest.main()
