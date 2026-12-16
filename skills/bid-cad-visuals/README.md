# 图筑 · 施工组织设计配图

## 由当前 Agent 直接出图

可直接向 Agent 提出成图任务，例如“生成一张合成厂房的构件位置示意图，分别标出屋面钢梁、金属屋面板和矩形风管，交付 PNG”。

当前 Agent 负责调用自身的图片生成工具。ChatGPT / Codex 使用 Image Gen，WorkBuddy 使用会话内置的图片生成工具，豆包使用内置的即梦能力。其他平台按当前会话实际提供的工具执行。无需配置第三方生图接口或 API Key。

Agent 从 `image-prompts.md` 逐幅读取缩进的画面提示词，附上已核准的参考图，调用生图工具并检查返回的图片。阶段对照依次使用已核首图和上一阶段图，多视角体量使用轮廓及已核首图。真实工程的图签、项目来源与本地核对记录留在本机。工具不可用、调用失败或缺少授权时，交付已完成的部分并说明缺项。

以下命令用于本地准备素材和核图。单独执行 Python 命令只会生成输入文件，生图调用由运行技能的 Agent 发起。在技能目录用 PowerShell 和 Python 3.10+ 运行，复跑时将 `--out` 换成新目录。

## 从工程目录选图

```powershell
python -B .\scripts\project_survey.py "D:\工程\本标段" --out .\outputs\project
python -B .\scripts\project_survey.py ".\历史招标文件" --corpus --out .\outputs\history
```

单工程默认按当前目录整体检索。批量模式把每个一级子目录视为独立工程，跳过回归副本、历史成稿工作区及常见缓存。一个工程含多个专业时，可在单工程命令中加 `--profile garage` 等参数限定选题。可选值见[分专业配图与错例](references/field-guide.md)。

- `plan.local.md` 提供选题、优先核读文件、条款位置和资料缺口。
- `survey.local.json` 保留工程根目录、相对路径、合册目录条目、筛选依据和原文片段。按 `plans` 查图，按 `clues` 查页码或正文段、表行。路径与数量均按文件记录，图幅、版次和实际适用范围需核原件。
- PDF 核读需要 PyMuPDF，DOCX 正文检索需要 python-docx。缺少时可执行 `python -m pip install pymupdf python-docx`。旧版 DOC、表格和压缩包只登记路径。扫描件、特殊字体及非标准目录需看原页。目录检索针对分村、已替换或合册等 PDF 的前四页，识别分行排列的图号和图名。

## 核读一份图纸

```powershell
python -B .\scripts\read_drawing.py "D:\工程\排水大样.dwg" --keyword "沟槽" --out .\outputs\trench
python -B .\scripts\read_drawing.py "D:\工程\分村图册.pdf" --page 2 --out .\outputs\index
python -B .\scripts\read_drawing.py "D:\工程\分村图册.pdf" --keyword "泵站" --out .\outputs\find-pump
python -B .\scripts\read_drawing.py "D:\工程\改造平面.pdf" --page 1 --clip 0.05 0.08 0.85 0.88 --gray --out .\outputs\zone
```

**DWG / DXF**　DWG 使用本机 ODA File Converter 转换单份临时副本，默认搜索 Windows 的 `Program Files\ODA`，其他位置用 `--oda` 指定可信程序完整路径。没有转换器时，用本地 CAD 另存 ASCII DXF。DWG 输出中保留 `drawing.dxf`，DXF 输入直接读取原件。模型空间及布局文字分列，`--keyword` 仅筛选文字。省略时索引全部可读文字。外参、嵌套块与代理对象需回 CAD 核对。

**PDF**　用 `--keyword` 按工点名检索全册文字，查 `matches` 中的物理页、目录提示及候选图号，空文字页另列。用 `--page` 查看对应整页，再按阅读器显示方向裁取。物理页从 1 开始。裁框依次为左、上、右、下相对整页的比例，原点在左上角。`--gray` 输出灰度核图样张 `page.local.png`。裁框并不自动清除图内印章和身份信息。

两种输入均写出 `drawing.local.json`，记录原件 SHA-256、文字线索和候选范围或页码、旋转、裁框。坐标边界用图纸原单位，纸空间插入点不能套用到模型空间。

## 三维组图和离线排版

```powershell
python -B .\scripts\prepare_board.py --demo phases --out .\outputs\stages
python -B .\scripts\prepare_board.py --demo parts --out .\outputs\parts
python -B .\scripts\prepare_board.py --demo risks --out .\outputs\risks
python -B .\scripts\prepare_board.py --demo overlap --monochrome --out .\outputs\parallel
python -B .\scripts\prepare_board.py --spec "D:\工程\已核配图.json" --out .\outputs\project-board
```

从 [合成示例](examples/boards.json) 选一个模式的对象，单独另存为 JSON。实际项目替换全部示例内容。每版最多 6 项，阶段对照和穿插施工至少 2 项。只有一处可辨时可单独标注。

| 字段 | 内容 |
|---|---|
| `mode` | `parts` 构件位置，`phases` 阶段对照，`risks` 危大部位，`overlap` 穿插施工 |
| `base` | 经核实的共同场地和机位，写入提示词 |
| `basis` | 总图及清单或计划依据，仅进本地核对单 |
| `window` | 穿插作业共同时间窗，仅进本地核对单 |
| `items` | 按编号列出短标题 `label`、部位 `zone`、画面状态 `show` 和本地依据 `source`。短标题不超过 16 字。`zone` 和 `show` 进入生图提示词，`source` 仅进核对单。 |
| `items[].target` | 引线所指的具体可见对象，例如“相邻两道檩条之间的钢梁腹板”。仅供本地核对。`parts` 必填，旧版 `risks` 和 `overlap` 配置可沿用原画面描述。 |

仅核对已有图片时，直接载入无字原图。阶段对照按计划逐幅载入 PNG 或 JPEG。其余模式共用一幅底图，缺少作业时间交集或移交依据时，只能说明可见部位，不能认定穿插施工。

1. 在 `review.local.md` 核对每个编号对应的出处、分区和目标。参见[构件标注示例](references/field-guide.md#构件标注示例)。
2. 在 `board.local.html` 选择编号并点击目标。放大区显示原始底图，十字中心对应成图的空心圈。记录实际所见和相邻参照后确认。目标被遮挡或落在空隙时重新定位或换用可辨认的局部图。
3. 逐点确认后导出 PNG，保存 `points.local.json`。记录以原图左上角为原点的像素坐标，仅用于追溯引线。移动标记或修改记录会撤销该项确认，更换底图清空所有落点。页面不自动识别构件，导出后还需逐条反查引线。

排版在浏览器本地完成，刷新前先保存。合成示例页的导出图始终带演示标记。

## 准备一幅施工工序示意

以下为合成示例。仅将可公开的画面描述交给 `--subject`、`--show` 和 `--exclude`。图号、版次、页码和答疑位置放在 `--source`。后三类参数可分别重复。

```powershell
python -B .\scripts\prepare_images.py scene --profile interior --subject "室内隔墙改造完成后" --show "新隔墙与保留墙在转角接合" --exclude "已拆墙体" --source "合成示例，装饰平面 A 版第 3 页" --monochrome --out .\outputs\scene-demo
```

输出 `scene.local.json`、`image-prompts.md` 和 `review.md`。本地依据与生图描述分开保存。场景默认 16:9，体量默认 3:2，两者都可用 `--aspect` 指定 16:9、3:2 或 4:3。`--monochrome` 要求黑白灰，不能保证生成结果合规。

## 准备单体多视角效果图

```powershell
python -B .\scripts\prepare_images.py demo --out .\outputs\outline-demo
python -B .\scripts\bid_visuals.py inspect "D:\工程\A-01.dxf"
python -B .\scripts\prepare_images.py prepare "D:\工程\A-01.dxf" --layer "建筑外轮廓" --handle "2F1" --height-m 9.6 --height-source "合成示例，A-03 剖面 B 版相对檐高 9.6m" --out .\outputs\massing
```

仅解析不超过 512 MB 的 ASCII DXF 模型空间单条闭合、直线、水平 LWPOLYLINE。多个候选用图层和句柄定位，缺少单位声明时经核实再加 `--unit mm` 等。确认高度的上下基准及来源，不能用图幅、默认单位或楼层数倒推。

核对 `geometry.local.json` 与 `outline-reference.png` 后，Agent 按 `image-prompts.md` 先生成鸟瞰图。依据 `review.md` 验证通过后，再生成低视角与侧轴测图。真实工程的轮廓与提示词须核实平台和输入范围授权。

## 本地验证

```powershell
python -B -m unittest discover -s tests -v
python -B .\scripts\bid_visuals.py demo --out .\outputs\volume-reference
```

交互测试使用本机 Playwright 和浏览器，Windows 使用 Edge，缺少运行环境时跳过。最后一条命令使用 CPU 生成合成模型的三视角核对预览，仅供检查几何。
