# 素材来源与批量复测

先分开两个问题。具体工程能画什么，由有效招标文件、补遗、图纸、清单与施工部署确定。图面如何表达，可参考同专业案例、样本图及材质。样本存放在工程目录外或单独的测试目录，禁止被项目扫描当成当期发图。

## 选取来源

|来源|建议获取的材料|使用边界|
|---|---|---|
|[全国公共资源交易平台](https://www.ggzy.gov.cn/)与项目所在地交易中心、规划公示网站|标段、答疑、图纸目录、总平面和有效版次|优先查本标段原发文件。公示图可检验读图能力，不能替代投标版底图。|
|[Autodesk样图](https://www.autodesk.com/support/technical/article/caas/tsarticles/ts/6XGQklp3ZcBFqljLPjrnQ9.html)、[LibreDWG](https://github.com/LibreDWG/libredwg/tree/master/test/test-data)、[JSCAD](https://github.com/jscad/sample-files)|多版本DWG、旧式DXF、块参照与实际平面|检查文件头、单位、块、纸空间及不可读对象。格式样图不能作工程做法。|
|[住宅概念平面库](https://github.com/20vision/house-plans)、[Innerscene](https://www.innerscene.com/tools/library)|成套平立面、分层CAD、开口及房间数据|优先同一来源的成套样本。概念图有缺陷的条目保留作反例，不能据此认定可施工。|
|[土木在线](https://ziliao.co188.com/)、[筑龙](https://www.zhulong.com/)、[广联达](https://zhgd.glodon.com/)|分阶段总图、场内交通、临设迁移与专项表达|逐页查看图层与阶段组织。受限或需授权的资料只留页面链接及自写核对问题。|
|[ArchDaily中文](https://www.archdaily.cn/)、[谷德设计网](https://www.gooood.cn/)|同一建筑多视角、改造前后、墙面分格、尺度参照|检验相机、遮挡与构造，不移用他人项目图、署名、标识或具体工程数据。|
|[ambientCG](https://docs.ambientcg.com/license/)、[Poly Haven](https://polyhaven.com/license)|有来源与许可的砖、混凝土、木、金属、地面色样和环境光|查到具体资源和许可后再使用。颜色贴图只供材质核对，不能替代饰面表。环境遮蔽、法线、高度、粗糙度等通道不可作为外观照片。|

记录来源页、实际文件名、获取日期、用途、许可、版本、SHA-256和是否能复用。图纸仅限获准范围，不向外部生成工具上传整包图纸、图签或未授权素材。网页可检索、文件已下载、可解码、已参与断言、允许再分发分别记录。缺失的指标留空。

## 本地压力测试

运行下列内置小批次，验证程序可用。复测新资料时替换根目录和清单，保留原批次。脚本不扫描未知目录、下载资源或上传样本。

```powershell
python -B .\scripts\stress_visuals.py --root .\examples --cases .\examples\stress.json --out .\outputs\回归01
```

按[算例](../examples/stress.json)在本机建立JSON数组。每项 `path` 必须为根目录内的相对路径，可加 `sha256` 锁定内容，`expect` 填独立核定的结果。DWG需要本机可信ODA File Converter，PDF需要PyMuPDF，图像需要Pillow。JSON进度标记 `type=schedule`，立面配置标记 `type=facade`。

- **CAD**　`raw` 是初筛轮廓数。查看 `blocks`、`flags`、`unit`，按图层线索排除家具、器具、铺装和注记。剩下的 `review` 仍须人工辨认，不能以数量或面积替代单体判定。给 `negative_layers` 填已知干扰层，验证即使手工指定句柄也不能当成楼体。命名不规范时先核图并在副本独立导出已核外边界。不得只改图层名规避核查。
- **校尺**　单对象测试层可指定 `span_check`，比较该层全部可读闭合线的X、Y向合并跨度和独立尺寸。多栋、多图幅、转轴和图框混合时须先分离。正式体量命令的 `--check-span-m X Y` 只核已选中的单条轮廓。两者默认差值0.001米是软件比较阈值，可按源数据精度调整 `tolerance_m` 或 `--span-tolerance-m`。它不代表设计或施工验收公差。冲突时追查CAD单位和标注，不自动对调轴向、套用倍数或补画。
- **PDF**　按 `keyword` 核对物理页、空文字页和疑似编码问题，另开实际图页看方向、印章、版次与清晰度。文字层缺失不代表无图。图纸目录的编号不能代替图签。
- **材质**　用文件名与人工标定角色比对。能解码且名称表明为颜色的文件记作 `color`。辅助通道记作 `channel`，其他记作 `reference`。文件名仅作初筛，核原始材质出处、真实拼缝尺度、纹理方向和许可后再入图。
- **门窗**　每面用正视、左右斜视的模拟像素复测。逐层尝试多窗、少窗、换型、平移、改宽，实墙仅测额外开口。真实图片需另核玻璃分格、门扇、开启方向、透视和遮挡，不以模拟坐标测试代替看图。
- **进度**　检查工作日、停工窗口、计划版次和分区依据，进一步按[场布规则](site-standards.md#按进度选择场布表达)运行 `--audit`。时段相交不能证明可以在同一空间并行作业。

读取 `stress.local.json`。按指纹去重，`matched` 表示已验证列出的期望或负测，`read` 表示仅完成读取，`error` 保留原因并在批次结束后返回失败状态。逐份核对错误，保留控制样本。新增反例应匿名抽象为合成测试，再分别运行原始批次和发布包。不要把已读取率、规则拦截率和实际成图通过率混用。
