"""离线排版页的交互回归。仅在本机有 Playwright 和浏览器时运行。"""
from importlib.util import find_spec
import json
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
            cls.browser = engine.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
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
