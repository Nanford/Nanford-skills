import json
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from prepare_board import prepare
from project_survey import survey
from prepare_images import main as images


class Architecture(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.spec = json.loads((ROOT/"examples"/"architecture.json").read_text(encoding="utf-8"))

    def test_building_prompt_separates_photography_from_annotations(self):
        spec = self.spec
        spec.update(object="private-building", basis="private-sheet", caption="题注不入图")
        spec["items"][0].update(source="private-source", note="排版后置")
        prompt = prepare(spec, self.tmp/"page")[0].prompt
        html = (self.tmp/"page"/"board.local.html").read_text(encoding="utf-8")
        for s in ["private-", "题注不入图", "排版后置", "白色背景", "斜俯视"]:
            self.assertNotIn(s, prompt)
        for s in ["屋面", "真实层高", "室外地坪", "接触阴影", "檐墙", "不悬浮"]:
            self.assertIn(s, prompt)
        self.assertIn(spec["facade"], prompt)
        self.assertNotIn("private-", html)
        self.assertIn("排版后置", html)
        self.assertIn('"focus": true', html)

    def test_scope_and_required_evidence(self):
        for k in ["roof","facade","setting","object"]:
            with self.assertRaisesRegex(ValueError,k):
                prepare({x:y for x,y in self.spec.items() if x!=k},self.tmp/"none")
        with self.assertRaises(ValueError):
            prepare(dict(self.spec,view="frame"),self.tmp/"none")
        with self.assertRaises(ValueError):
            prepare(dict(self.spec,items=self.spec["items"]*2),self.tmp/"none")
        with self.assertRaises(ValueError):
            prepare(dict(self.spec,roof="https://example.invalid/roof"),self.tmp/"none")
        self.spec["items"][1]["object"]="另一个单体"
        with self.assertRaisesRegex(ValueError,"object"):
            prepare(self.spec,self.tmp/"none")
        self.assertFalse((self.tmp/"none").exists())

    def test_realistic_frame_and_detail(self):
        del self.spec["facade"]
        self.spec["items"]=self.spec["items"][:1]
        p=prepare(dict(self.spec,view="frame"),self.tmp/"frame",gray=True)[0].prompt
        for s in ["柱根","梁落在柱顶","黑白灰","原位"]:
            self.assertIn(s,p)
        self.assertNotIn("建成状态",p)
        args=["scene","--profile","housing","--view","detail","--subject","天沟",
              "--show","瓦口与沟槽衔接","--source","private-name","--out",str(self.tmp/"local")]
        images(args)
        md=(self.tmp/"local"/"image-prompts.md").read_text(encoding="utf-8")
        self.assertIn("原位三维近景",md)
        self.assertNotIn("private-name",md)

    @unittest.skipUnless(find_spec("openpyxl"), "需要 openpyxl")
    def test_finish_scope_and_version_separation(self):
        import openpyxl
        def sheet(rel,title,text):
            path=self.tmp/rel
            path.parent.mkdir(exist_ok=True,parents=True)
            wb=openpyxl.Workbook()
            ws=wb.active
            ws.append(["工程名称："+title])
            ws.append(["项目名称","项目特征描述","综合单价"])
            ws.append(["瓦屋面",text,"private-price"])
            wb.save(path)
            wb.close()
        sheet("清单/1#楼(土建).xlsx","1号楼","甲材料")
        sheet("清单/11#楼(土建).xlsx","11号楼","乙材料")
        sheet("最高限价/1号楼.xlsx","1号楼","限价材料")
        sheet("其他/1号楼.xlsx","11号楼","内容错栋")
        result=survey(self.tmp,self.tmp/"out","housing","1号楼")
        self.assertEqual(len(result["finishes"]),1)
        row=result["finishes"][0]["rows"][0]
        self.assertEqual((row["row"],row["description"]),(3,"甲材料"))
        self.assertNotIn("private-price",str(result))
        self.assertTrue(any("不一致" in m for m in result["issues"]))
        sheet("更新/1号楼.xlsx","1#楼","更新材料")
        review=survey(self.tmp,self.tmp/"out","housing","1号楼")
        self.assertEqual(len(review["finishes"]),2)
        self.assertTrue(any("多份" in s for s in review["issues"]))
        self.assertFalse(survey(self.tmp,self.tmp/"out","housing","3号楼")["finishes"])
        self.assertFalse(survey(self.tmp,self.tmp/"out","housing")["finishes"])

    def test_layout_and_fonts(self):
        spec = dict(self.spec, font='宋体')
        prepare(spec, self.tmp/'song')
        html=(self.tmp/'song'/'board.local.html').read_text(encoding='utf8')
        self.assertIn('"font": "宋体"',html)
        with self.assertRaisesRegex(ValueError,'font'):
            prepare(dict(spec,font='自定义字体'), self.tmp/'bad')
        del spec['layout']
        spec['items'] *= 2
        prepare(spec, self.tmp/'six')
        html=(self.tmp/'six'/'board.local.html').read_text(encoding='utf8')
        self.assertIn('"focus": false',html)
