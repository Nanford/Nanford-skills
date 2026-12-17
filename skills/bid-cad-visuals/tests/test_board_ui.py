"""离线排版页的交互回归。仅在本机有 Playwright 和浏览器时运行。"""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from prepare_board import prepare


@unittest.skipUnless(find_spec("playwright"), "需要 Playwright")
class BoardUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import Error, sync_playwright
        engine = sync_playwright().start()
        cls.addClassCleanup(engine.stop)
        try:
            cls.browser = engine.chromium.launch(channel=os.getenv("BID_CAD_BROWSER") or ("msedge" if sys.platform == "win32" else None))
        except Error as exc:
            if "doesn't exist" in str(exc) or "not found" in str(exc):
                raise unittest.SkipTest("未安装测试用浏览器") from exc
            raise
        cls.addClassCleanup(cls.browser.close)

    def open_board(self, mode):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = Path(folder.name)/mode
        spec = json.loads((ROOT/"examples"/"boards.json").read_text(encoding="utf-8"))[mode]
        spec["items"] = spec["items"][:2]
        prepare(spec, out, gray=True, demo=True)
        page = self.browser.new_page(viewport={"width": 360, "height": 480})
        self.addCleanup(page.close)
        page.set_default_timeout(5000)
        page.goto((out/"board.local.html").as_uri())
        # 用排版页本身的竖屏截图测试等比缩放和两侧留白，无需任何工程素材。
        fixture = out/"sample.png"
        page.screenshot(path=fixture)
        page.set_viewport_size({"width": 1250, "height": 1250})
        return page, fixture

    def test_review_belongs_to_current_point_and_image(self):
        from playwright.sync_api import expect
        page, fixture = self.open_board("parts")
        upload, canvas = page.locator("input[type=file]"), page.locator("#board")
        confirm, note = page.locator("#confirm"), page.locator("#observation")
        save, record = page.locator("#save"), page.locator("#record")
        upload.set_input_files(fixture)
        expect(upload).to_be_enabled()

        def place(x):
            box = canvas.bounding_box()
            canvas.click(position={"x": box["width"]*x, "y": box["height"]*779/1518})

        place(.1)  # 左侧留白
        expect(note).to_be_disabled()
        place(.5)
        note.fill("   ")
        expect(confirm).to_be_disabled()
        note.fill("截图中心的内容")
        confirm.click()
        place(.5)
        expect(page.locator("#status")).to_contain_text("重叠")
        expect(note).to_be_disabled()
        place(.65)
        note.fill("截图右侧的内容")
        expect(save).to_be_disabled()
        expect(record).to_be_disabled()
        confirm.click()
        expect(save).to_be_enabled()
        with page.expect_download() as download:
            record.click()
        path = fixture.parent/"points.local.json"
        download.value.save_as(path)
        first, second = json.loads(path.read_text(encoding="utf-8"))["items"]
        self.assertAlmostEqual(first["pixel"]["x"], 180, delta=2)
        self.assertAlmostEqual(first["pixel"]["y"], 240, delta=2)
        self.assertEqual(second["observation"], "截图右侧的内容")
        note.fill("更新右侧参照")
        expect(save).to_be_disabled()
        confirm.click()
        place(.6)
        expect(save).to_be_disabled()
        expect(note).to_have_value("")
        note.fill("重新定位的参照")
        confirm.click()
        expect(save).to_be_enabled()
        upload.set_input_files(fixture)
        expect(upload).to_be_enabled()
        expect(record).to_be_disabled()
        expect(save).to_be_disabled()
        expect(note).to_be_disabled()
        expect(page.locator("#status")).to_contain_text("2 个部位未核对")

    def test_stages_still_use_one_image_per_stage(self):
        from playwright.sync_api import expect
        page, fixture = self.open_board("phases")
        fields = page.locator("input[type=file]")
        expect(page.locator("#review")).to_be_hidden()
        fields.nth(0).set_input_files(fixture)
        expect(fields.nth(0)).to_be_enabled()
        expect(page.locator("#save")).to_be_disabled()
        fields.nth(1).set_input_files(fixture)
        expect(page.locator("#save")).to_be_enabled()
        expect(page.locator("#record")).to_be_hidden()

    def test_focus_same_source_and_independent_detail(self):
        from playwright.sync_api import expect
        page, fixture = self.open_board("parts")
        page.locator("#focus").check()
        upload,canvas=page.locator("input[type=file]"),page.locator("#board")
        upload.set_input_files(fixture)
        expect(upload).to_be_enabled()
        save,detail=page.locator("#save"),page.locator("#saveDetail")
        note,confirm=page.locator("#observation"),page.locator("#confirm")

        def locate(u,v):
            x,y,w,h,W,H=page.evaluate("()=>[...bounds,W,H]")
            box=canvas.bounding_box()
            canvas.click(position={"x":1+(box["width"]-2)*(x+w*u)/W,
                                   "y":1+(box["height"]-2)*(y+h*v)/H})

        locate(.03,.08)
        note.fill("左上靠边")
        confirm.click()
        locate(.88,.92)
        note.fill("右下靠边")
        confirm.click()
        expect(save).to_be_enabled()
        page.locator("#zoom").fill("3")
        expect(save).to_be_disabled()
        expect(detail).to_be_disabled()
        confirm.click()
        expect(detail).to_be_enabled()
        for button in (detail,save):
            with page.expect_download() as event:
                button.click()
            self.assertTrue(event.value.path().read_bytes().startswith(b"\x89PNG"))
        with page.expect_download() as event:
            page.locator("#record").click()
        data=json.loads(event.value.path().read_text(encoding="utf-8"))
        self.assertEqual(data["layout"],"focus")
        for pt in data["items"]:
            for key in ("crop","detailCrop"):
                x,y,w,h=pt[key]
                self.assertTrue(0<=x<=pt["pixel"]["x"]<x+w<=data["width"])
                self.assertTrue(0<=y<=pt["pixel"]["y"]<y+h<=data["height"])
            self.assertAlmostEqual(pt["detailCrop"][2]/pt["detailCrop"][3],4/3,delta=.02)
        page.locator("#focus").uncheck()
        expect(save).to_be_disabled()
        expect(detail).to_be_hidden()
        self.assertEqual(page.evaluate("()=>points.map(pixel)"), [r["pixel"] for r in data["items"]])
        page.locator("#focus").check()
        upload.set_input_files(fixture)
        expect(upload).to_be_enabled()
        expect(page.locator("#status")).to_contain_text("2 个部位未核对")

    def test_view_export_needs_verified_files(self):
        from hashlib import sha256
        from playwright.sync_api import expect
        from prepare_board import board_html
        page, first = self.open_board("parts")
        second = first.parent / "second.png"
        page.screenshot(path=second)
        config = dict(title="视角复核", mode="views", labels=["入口侧", "屋面"],
                      gray=False, demo=False, hashes=[sha256(p.read_bytes()).hexdigest() for p in (first, second)])
        files = page.locator("input[type=file]")
        save = page.locator("#save")
        for pending in (True, False):
            path = first.parent / f"review-{pending}.html"
            path.write_text(board_html(dict(config, pending=pending)), encoding="utf-8")
            page.goto(path.as_uri())
            for i, img in enumerate((first, second)):
                files.nth(i).set_input_files(img)
                expect(files.nth(i)).to_be_enabled()
            if pending:
                expect(save).to_be_disabled()
            else:
                expect(save).to_be_enabled()
        for i, img in enumerate((first, second)):
            files.nth(i).set_input_files(second if i == 0 else first)
            expect(page.locator("#status")).to_contain_text("不一致")
            expect(save).to_be_disabled()
            files.nth(i).set_input_files(img)
            expect(save).to_be_enabled()

    def test_multi_view_requires_distinct_sources_and_exports(self):
        from playwright.sync_api import expect
        from plan_views import prepare as prepare_views
        page, fixture = self.open_board("parts")
        spec = json.loads((ROOT/"examples"/"views.json").read_text(encoding="utf-8"))
        spec["items"] = spec["items"][:4]
        place = fixture.parent/"comparison"
        prepare_views(spec, place, demo=True)
        page.goto((place/"views-01.local.html").as_uri())
        expect(page.locator("#hint")).to_contain_text("不同机位")
        fields = page.locator("input[type=file]")
        expect(fields).to_have_count(3)
        save = page.locator("#save")
        for i in (0, 1):
            fields.nth(i).set_input_files(fixture)
            expect(fields.nth(i)).to_be_enabled()
        expect(page.locator("#status")).to_contain_text("重复")
        expect(save).to_be_disabled()
        for i in (1, 2):
            image = place/f"view-{i}.png"
            page.screenshot(path=image)
            fields.nth(i).set_input_files(image)
            expect(fields.nth(i)).to_be_enabled()
        expect(save).to_be_enabled()
        with page.expect_download() as download:
            save.click()
        self.assertTrue(download.value.path().read_bytes().startswith(b"\x89PNG"))
        page.goto((place/"focus-01.local.html").as_uri())
        expect(page.locator("#focus")).to_be_checked()
        expect(page.locator("input[type=file]")).to_have_count(1)
