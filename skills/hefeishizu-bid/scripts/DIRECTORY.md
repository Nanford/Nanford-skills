# scripts 目录说明

图文扩展：`visual_assets.py` 检查图片来源、检查记录、哈希、组图题（`group` 写了要非空，AI 图的“示意”可写在组图题上，2026-12-16 用户定 B）、单黑色项目的彩色图（格式字段“单黑色”，不设时随暗标，2026-12-16 用户定；命令行和逐项自查都查，判断和成品校验共用 `picture_has_colour`，v1.1）、可选单图版式及技术图清晰度预警（长边 ≥ 900px、短边 ≥ 450px），场景图作业写了自动出图用的 `prompt`、`aspect`、`caption` 等字段的也核对（v1.1），可按评审项只载一项的必需图（逐项自查用），加 `with_unplanned` 再收没归到别项的图（单项审阅稿用）。`build_response_docx.py` 支持限页场景图紧凑排版、技术图横向整页（`layout: "landscape"`）、模块线框、组图、原生图题表题、列宽和可选的两列表文样式。`text_gates.py` 检查表题及单元格文字，排除布局标记。`final_gate.py` 与 `check_qingtian_final.py` 检查源图片、清单及 DOCX 内嵌图片构建后变化。图件和版面的复核见 `references/visual-layout.md`。

篇幅：`scaffold_matrix.py` 仅在规则卡有上限时分章页；`response_matrix.py` 允许无上限时填 `null`，有未估项时不显示不完整的合计。

`prepare_project.py` 和 `render_format_sample.py` 默认用 F7 出无框样张（预设库里 `layout: plain` 的预设不画分块线框），选框式预设时出框式样张；`--plain-sample` 只改样张布局。格式库校验框线、标题条底纹和页码样式，`build_response_docx.py` 按锁定值出稿。

`export_response_pdf.py` 在 DOCX 门禁放行后本机导出、清理完整 PDF，核对实际正文标题、图表题（含组图题）、表内检索项、去处为施组的强制条款/重难点正文证据落点、低分辨率技术图预警与逐页验收核对清单（含插图四角/右下角图签无公司名/Logo/水印目检）以及招标计页口径，记录里列出 DOCX 和 PDF 的体积（`file_sizes.py`，长篇第 4 步）；长篇导出时 Word/WPS 按上限多等。`--reviewed` 记录逐页验收，`--check` 核对交付版哈希与当前篇幅规定。图文清单中的必要配图作业由 `visual_assets.py` 核对完成情况，生成器核对实际小节。

`schedule_plan.py` 校验双代号节点关系和工期，前推、后推计算关键线路及自由时差，并校验不利天气与环境因素测算 `weather_allowances`（因素含雷暴、时段、影响天数、测算方法和来源；节假日引国务院办公厅当年通知；影响天数须由停工区间、工序持续时间或储备工作消化，2026-12-07 用户定 A）。`render_schedule.py` 从同一份计划生成时标网络图和横道图的 SVG 及 PNG（关键工作红、非关键墨绿、里程碑深蓝、横道图停工带浅黄，长篇第 3 步），`--gantt-details` 为横道图加入工期和计划起止列。制图规则见 `references/schedule-charts.md`。

本目录存放 `hefeishizu-bid` 的脚本。迁移来源和对应提交记在上一级 `CHANGELOG.md` 的《脚本来源》。运行依赖见上一级的 `requirements.txt`。

| 脚本 | 阶段 | 职责 |
|---|---|---|
| `check_update.py` | 启用时 | ZIP、手动安装的正式版只读检查 GitHub 版本。用户同意后用 `--update --expected-version` 核对目标、校验归档、备份并整目录换版，保留 WorkBuddy 安装记录。开发版、测试版和 GitHub CLI 管理的副本跳过 |
| `check_env.py` | 开工前 | 环境自检，只读：查 Python 版本（下限 3.10 从代码推出，实测 3.13 和 3.14）、`requirements.txt` 里每个包的版本并真的导入一次、Word 或 WPS、Excel 或 WPS 表格（只查注册表，不启动程序）、PATH 上的 soffice、读图纸文字用的 ezdxf 和 ODA File Converter（可选，只找不运行）、PDF 图纸取规划底图用的 pypdfium2（可选）、UTF-8 模式；缺必需项时退出码 1，给出装到当前 Python 的命令和影响，可选项只提示；探测失败或控制台编码不对时不崩 |
| `triage_tender_pack.py` | 0A（摸底分拣与素材规划） | 只读扫描一个或多个发标人原始文件/目录：按对施组的用途和抽离层级分类（核心必抽离素材、高价值优先图纸、备查施工详图索引、隔离最高投标限价、忽略噪声）；自动识别图纸答疑/审图答复/Word 设计说明；预警缺失招标主文、未解压压缩包、跨目录同名冲突与疑似扫描件（不静默丢弃）；仅在内存中计算脱敏单位工程占比（%）辅助阶段 2 判主类别，零金额落盘；输出 `triage-report.md/.json` 供用户确认后直接喂给 `prepare_project.py --from-triage` |
| `docx_font_profiles.py` | 0、6 | 读取格式预设、解析锁定字段。正文和各级标题分别设置。表格及图表题可分别指定字体、字号和行距，缺省沿用正文。支持中文字号和单倍写法，各字段记录出处；`chapter_page_breaks` 控制各章另起一页；可选开关 `rich_visuals`（图文模式）不设等于否、不写进预设，只能在暗标模式下打开（v1.1）；可选开关“整节带框”（framed_sections）不限轨道，不设等于否 |
| `build_response_docx.py` | 6 | 把 Markdown 生成最终施组 DOCX。项目里只按确认锁定的格式出稿；只含图片的段落用单倍行距，防止固定值行距把图裁成窄条；封面、目录和正文分别起页，目录默认一级并支持指定层级；正文关闭标题分页时各章连续，开启各章另起一页（F7 默认）时一级标题和新文件起页、节接排；表格统一黑色细线、不加底色、表头加粗居中；限页项目没设 `layout` 的场景图和照片压到 9×4 厘米内，格式打开图文模式（暗标，v1.1）的改为放大到 15×9 厘米内、组图每格图高 6 厘米（原 4.2 厘米）；`layout` 为 landscape 的技术图单独排一节横向页，页眉页脚和页码沿用上一节，连续横向图之间和图在全文最后时不留空的纵向节；暗标模式不生成页眉页脚并强制框线单黑与无底纹；标题只靠样式定格式，Word 更新目录时条目不带标题字体；不带作者等文档属性并打开"保存时删除个人信息"，图片名称改成"图片N"（门禁 B5）；构建报告记下每个来源文件出稿时的 sha256，供阶段 6 核对，另记逐段正文（只进报告，不打印），供阶段 7 的 B3 比对；`visual_item` 只给单项审阅稿用，图文清单只核对这一项（本项必需图都要插进来，别项的图不载），阶段 6 出整份时不传，清单里每张图都要用上；带组图题的组图（`gallery-start: 图 N-k ……`，2026-12-16 用户定 B）排 2、3、4、6、8 张，一排最多四张，图下一格写短图名（彩色项目加浅底），组图题排在表下；登记了组图题的图不能单独插入或放进别的组；左文右图（`side-image-start/end`）排一行两格，左边正文段落、右边一张已登记的图和图题，文字不超过 300 字；图文模式且允许彩色时表头行和两列表文的条目列加浅底（其他项目照旧不加底色）；封面文件里写了目录标记的，目录排在封面下方、不另起页；整节带框（格式“整节带框”，R16 的例外，2026-12-16 用户定）：`frame-start` 后的标题排成框顶通栏标题条，`frame-row: 标签` 一行一格竖排标签，正文、图、组图和数据表挪进右格（按右列宽排），框内正文用 Bid Frame Text 样式；框没闭合或报错时右列宽不漏给下一次出稿 |
| `clean_cjk_spacing.py` | 5、6（最终交付前必做） | 清除文本/Markdown/DOCX 中中文与英文/数字之间的多余空格，标题编号和图号、表号后的版式空格照留（长篇第 5 步本机回归）；支持单文件、`--project` 批量清洗 `output/实施方案/*.md` 及 DOCX 段落/表格跨 run 清洗，输出清洗统计 JSON；DOCX 逐段走全文，含表格里套的表格（整节带框） |
| `docx_effective_format.py` | 6、7 | 逐段核对标题、正文、图表题和表格实际生效的字体、字号、行距等。检查固定行距是否裁切嵌入图。标了横向的节按锁定纸张宽高对调核对。按样式名称识别段落，兼容 Word 保存后重命名样式 ID；框内正文（Bid Frame Text）按正文核对字体、字号、行距和首行缩进，不按表格 |
| `validate_docx_format.py` | 6、7（门禁 B3） | 校验施组 DOCX 与项目锁定的格式逐项一致：样式、页面、标题分页（含各章另起一页）与编号、目录、页眉页脚页码、暗标（页眉页脚为空、无页码，目录域须带 `\n` 不出页码）、单黑色（格式字段，不设随暗标：无彩色底纹、框线及文字超链接单黑、嵌入图片非彩色）、Markdown 残留；`--final` 拦截待补材料和目录、页码占位；项目格式未确认或待确认时判不通过 |
| `format_state.py` | 0、2 | 项目格式的状态层：读写 `project-state.json`（被短暂占用时稍等重试）；读取 `analysis/tender-format.json`；按 D7 把招标文件规定叠加到用户自己的选择上，出"所选 / 招标文件要求 / 最终采用"三列差异；"要求"不得偏离，"建议"须有用户同意记录才能偏离；招标文件的扣分句（`penalty`）列进差异、带进偏离的出处，规则卡评审注释写了扣分而格式规定漏登的报出来；暗标自动关闭页码；招标文件没写单黑色的建议彩色、请用户选（2026-12-16 用户定），单黑色时才把框线设为黑色、取消底纹填充，用户和招标文件都没表态时建议打开图文模式（差异行“随暗标开启（建议，可改）”）；用户确认后锁定 `document_format` |
| `prepare_project.py` | 0B（抽离素材建项目） | 建项目目录、支持直接 `--tender` 或承接阶段 0A 确认后的 `--from-triage`（配 `--drawings-from-triage none|priority|all` 守决策 2A，代码层再拦最高投标限价守 B13）一键抽离有用施组素材并沉淀 `analysis/material-dossier.json` 与 `analysis/施组素材清单.md`；登记开工四问、把来源登记进 `sources`、按 `templates/公司资料/` 建 `公司资料/` 和四个子目录的说明并自动登记（相对路径），另给的公司资源路径登记进 `resources`（原地登记，不复制）、按所选格式出样张并登记为待确认；格式值非法时不建任何目录 |
| `extract_text.py` | 1 | 提取 PDF、DOCX、XLSX（标准库解析，单元格内换行压成空格）、TXT、MD 文本；老式 XLS 在临时副本上经 Excel / WPS 表格（其次 LibreOffice）另存为 xlsx 再提取；老式 DOC、XLS 两路都转不了时，报告里的失败原因附上 Office 那一路的报错（只留开头 300 字）；路径太长时写明原因；`--project` 按 `sources` 整批提取；DWG、DXF 图纸经 `dwg_text.py` 读文字；用户声明的图纸提取不到文字记为 `drawing`，原因写明缺什么，不触发 R9；报告记每个来源的 sha256，有登记图纸时生成图纸核读清单 |
| `dwg_text.py` | 1 | 读 DWG、DXF 图纸上的文字（单行、多行、图框属性、引线、标注和表格），保留原有纯文本，另按布局记录已引用图元、块属性和图元号供图纸核读。没用上的图库块和属性模板不读。DXF 用 ezdxf 直接读；DWG 先复制到临时目录用 ODA File Converter 转成 DXF，读完就删。转换程序按环境变量 `QINGTIAN_ODA_CONVERTER`、PATH、默认安装位置找。缺工具或转换失败时抛出写明原因的异常，由 `extract_text.py` 按图纸放行 |
| `drawing_review.py` | 1、3 | 把已登记图纸的 CAD 布局图元、PDF 与表格文本整理成 `drawing-review.json` 和《图纸核读清单》。核对登记图纸、目录图号、图名和版次，列出带出处的工程量线索、设计说明片段与现场制约条件。待核项对照原图，核实后人工并入事实卡 |
| `project_cards.py` | 2～4 | 卡片层：规则卡逐字段校验（项目名称与开工登记一字不差、只差连接号时点明，依据、出处、核对、青天启用情况和规则依据范围、工程类别取值、轨道规则（评标办法不在合肥四种之内的不硬停，判 T-AI、T-暗标 须有条款原文，决策 2A）、初步评审表、强制条款及其去处、招标指定条款的关键词须出自原文、答疑补遗更正候选须核对完、格式指针；带 `ref` 的字段交给 `rule_card_fields.py`）、生成 `rule-card.md` 和 `mandatory-checklist.md` 视图（工程类别一行写明哪几张类别知识卡尚未交付、哪些类别没有卡，评标办法不在四种之内时写明没有导则依据）；`scoped_clauses()` 按去处分出施组的和提交前清单的强制条款（决策 4c-4A），去商务文件、报价文件的现在并入提交前清单（`SCOPE_ROUTES`，临时方案，第 5 步替换）；各张卡共用的确认锁：确认时记下卡片 sha256、每行的内容指纹和依赖（`row_locks.py`），以及它依赖的输入指纹（提取文本、规则卡、事实卡、资源卡的逐行指纹，公司资源文件）；上游只有被依赖的行变了才失效，原因里写涉及哪几行；确认规则卡时存 `analysis/rule-card.confirmed.json`，返回和上一次确认相比的逐行差异；各张卡的文件路径常量；`find_project_dir()` 从成品等文件往上找项目目录 |
| `rule_card_rows.py` | 2～8 | 规则卡的行键和逐行比较（决策 D9）：列表行用现有编号，投标文件格式的小节另占一行，评审内容用序号（`review_items.3`），单值字段用字段名；只比内容，不比 `ref`、`source`、`candidates`、`hints` 和字段、行这一层的 `checked`，勾选框 `options` 里的 `checked` 是原文勾没勾，算内容；列出新旧值；核对下游行的 `cites`（没写算依赖全部，`[]` 才是不依赖，决策 D9-1A）。不导入卡片层，由 `project_cards.py` 导入 |
| `row_locks.py` | 3～5 | 按行失效（决策 D9）：矩阵行、事实行、资源行各依赖上游哪几行；上游只比内容，不比出处和 `cites`；上游变了挑出受影响的行；没写 `cites` 的行算依赖全部（决策 D9-1A）。只导入 `rule_card_rows.py`，由 `project_cards.py`、`writing_gate.py` 导入 |
| `fact_resource_cards.py` | 3 | 事实卡与资源卡：逐条校验（编号、类别、依据、出处、工程量、核对；补疑、合同条款两类必须登记 `verbatim_terms`，供 B15 核对）；资源卡键白名单和长串数字拦截，不收姓名、证书编号（决策 3b-1A）；管理岗位、机械、劳动力必须指回编目文件，物资数量引用清单事实（决策 3b-2A）；某节为空须写缺口；生成 `project-facts.md`、`company-resources.md` 视图；两张卡每行可写 `cites`，按当前规则卡（资源行还有事实卡）核对；确认锁（事实卡依赖规则卡的行，资源卡依赖规则卡和事实卡的行，加公司资料）和阶段 3 完成条件 |
| `scaffold_rule_card.py` | 2 | 从提取文本出规则卡候选：建议值和原文片段都带"文件 第 N 页（提取文本第 M 行）"出处，全部 `checked: false`；项目名称按"项目名称："标签取（招标文件优先，各处写法列进候选，没有标签才退回封面标题）；青天启用情况按 AI 条款和评标办法给建议，规则依据范围按建设地点和资质给候选（决策 D11）；四种以外的评标办法按"评标办法采用××法"取，不给轨道建议（决策 2A）；工程类别只列线索（资质、招标范围原文，清单工作表名，清单编码对上各张已交付卡的行数），不填主类别（决策 5-2A）；强制条款候选含前附表 3.7.1 和第七章点名的重点难点、危大清单（整条摘出），答疑补遗的"原内容……现澄清更正为……"逐处摘进 `addenda_changes`；入围规则候选含中标候选人推荐规则；评审注释自动在商务/报价评分标准前截断，格式候选覆盖纸张、字体、字号、行距、页边距与图表图片说明，摘要单列评审注释的扣分句；已有规则卡时候选另存，不覆盖 |
| `tender_text.py` | 2、3 | 提取文本的索引：原始行、每行页码、去掉页眉页脚和页码的连续文本（只把页首、页尾的数字行当页码，正文里单独成行的数字留着）；`find_all()` 搜索，`ref_at()`、`ref_hit()` 生成 `{file, page, line, keyword}` 定位。只用标准库 |
| `rule_card_fields.py` | 2 | 规则卡里出处逐行写 `ref` 的字段（资格条款、勾选框、关键日期、表外致命项、定标规则、最高投标限价）：字段规则和逐行校验，`ref` 回到提取文本按行号查关键词，查不到就报错（决策 3A，老字段还是 `source`，v2.1 迁移）；`rule-card.md` 第六节的表。被 `project_cards.py` 导入，不能反过来 |
| `scaffold_rule_fields.py` | 2 | 上述字段的候选：读前附表勾选框（一组一行，投标文件格式一章里投标人填的不读）、四个关键日期（相对时限按投标截止倒推）、最高投标限价（按勾选框判）、项目画像给建议行；资格条款、表外致命项、定标规则只列候选，带现成的 `ref`；全部 `checked: false`。由 `scaffold_rule_card.py` 调用 |
| `material_list.py` | 2 | 规则卡确认后出 `analysis/资料清单.md`（`--confirm rule-card` 时自动出，也可单独运行）：向公司要什么、校验什么，每行写来自规则卡哪一行；报价文件的表合成一行。不含金额和个人信息，条款里的金额换成指向规则卡的记号。只读规则卡，不读公司资料 |
| `project_profile.py` | 2 | 项目画像（八项，每项一行）的校验，按规则卡算触发表，写 `rule-card.md` 第八节。只列命中和判不清的项，做法在对应步骤落地；政府采购、专门面向中小企业、节能产品、竞争性磋商命中时要有用户原话才能往下走。澄清窗口按当前时间算，视图每次生成都重算 |
| `scan_bid_forms.py` | 2 | 按标题找投标文件格式一章，不认第几章；按封面分商务、技术、报价文件，读目录、正文的节和小节，比出三种差异（正文多一节、目录多一节、编号不同）；目录同一编号列两项（二选一的表、招标文件编重了号）照收，正文同编号的另一张表有目录佐证才算一节，同编号节名只差一两个字算同一节；草稿行 `kind` 留空，类型、字段名、附件只放 `hints`；保函里的条款、编号接不上的不算节。由 `scaffold_rule_card.py` 调用，也能单独跑（只读）；三份真实招标文件核对过 |
| `bid_forms_fields.py` | 2 | 上面两个字段的校验和 `rule-card.md` 第七节：找不到这一章、节从表里消失（重扫比对）、差异没有用户决定，都过不了；`字段值`要列字段，`无需提供`要写依据。被 `project_cards.py` 导入 |
| `scaffold_facts.py` | 3 | CAD 有核读清单时按布局和图元人工核实后补入；另通过 `drawing_environment_facts()` 自动从图纸提取文本（含已启用版面核读的支护/总图说明）抓取轨道交通/地保、四至道路、邻近小区、地下水位与一二期接驳等高价值场地约束作 `场地与周边` 候选（最多 12 条）；从招标文件、其他读得出字的图纸和 xlsx / xls 工程量清单出事实卡候选：标签取值按连续文本取到下一条条款，跳过"见……"和合同空白处，不复制工期、质量标准、安全目标；清单分项每张类别知识卡保底 8 条（决策 5-5A），总数最多 150 条，对不上卡的行也在内，按 6 位编码轮流取、同组工程量大的在前，同名只取一次；规则卡还没定工程类别时不取；没进候选的和带编码却认不出单位的行列在 `analysis/清单未进候选.md`；工程量后面的单价、合价不读；补遗、答疑及技术说明里含禁止类词或现场条件词的整句作场地与周边候选（最多 30 条）；补疑问答和改动句作补疑候选、合同形式、缺陷责任期、质量保修期、工期延误作合同条款候选（`addenda_contract_facts.py`）；全部 `checked: false`；清单分项预填 `cites: []`；已有事实卡时候选另存，不覆盖 |
| `index_materials.py` | 3 | 编目项目登记的公司资源资料（相对路径按项目目录解析，编目路径重复时报错）：按编目路径分四类（文件名以"证"结尾的不看目录，一律按人员类），记 sha256；非人员类文件提取文字供核对，人员类不落盘，`--show` 临时查看；没有资源卡时出骨架并按缺类别预填缺口。不按文件数判资料空壳，资源卡逐条指回编目文件 |
| `category_cards.py` | 2～5 | 类别知识卡（`references/category-cards/`）：13 张卡的名录（导则 9 类作主类别，另有 3 个专业、1 个场景，决策 5-3A）；逐张校验卡片结构、"推断"标注和规范的核验标注（决策 5-6A）；规则卡 `project_category` 的取值校验（主类别和涉及专业不限名录，决策 D11）；按规则卡选卡，没交付的卡列为尚未交付，名录外的类别 `no_card_names()` 列出；按评审内容标题对应评审方面，标题含重点、难点的一项不给卡片要点；矩阵控制点预填和 W9 比对（每项最多一条提示，决策 5-4A；只比矩阵里还留着的要点，第 6b 步改）；清单行按编码前缀和名称关键词归卡（字母前缀、`01B001` 补充项只比数字）；`--write` 重出 Markdown 视图。只用标准库，供 `project_cards` 导入 |
| `render_quantity_chart.py` | 5 | 分工点、分批或分阶段的工程量条形图（长篇对照复盘，用户定 g）：读 `hfsz-quantity-chart/1` 数据（类别 2～20 个，1～3 组数，`source_refs` 必填），出 SVG、300 dpi PNG 和同一份数字的 Markdown 表（多组带合计列，末行合计；数字带千分位，和正文写法一致）；配色墨绿、深蓝、赭黄，`--monochrome` 出灰度；图宽 2000 像素约一行版心，图内字 40～44 像素，插满时约 9.6～10.6 磅（v1.1 回归前只有 5～6.7 磅）；不覆盖已有的同名文件 |
| `generate_images.py` | 5 | 场景效果图走本机 Codex 或图片 API 自动出（v1.1，2026-12-15 用户定）：`--provider codex` 在空的临时目录、只读沙箱里调用本机 Codex CLI（`codex exec`，提示词从标准输入传），不要 key，图按会话号从 Codex 的存图目录取回，别的会话的图不拿；读图文清单里写了 `prompt` 的 `ai-illustration` 作业，API 按用户选定的那一家（`--provider gemini|openai|seedream`，没有默认值）调用，模型和接口取 `templates/image-providers.json`、可用环境变量覆盖，key 只从环境变量读、不进日志和输出；提示词后统一补画面不带字、防护合规的要求，暗标再补黑白；原图按次序存 `analysis/images/raw/`，每张出完就记进 `analysis/images/generation-log.json`（中途断了也知道哪几张已计费）；限流和服务端错误重试两次，别的失败如实记下、不换家；每张连第一次最多 4 次，再多要 `--extra-attempts-note`；`--dry-run` 不联网，`--list-providers` 只报 key 是否已设置。只用标准库 |
| `prepare_images.py` | 5 | 出好的场景图处理和登记（v1.1）：API 出的按出图记录取最近一张，会话自带工具出的用 `--raw --tool --mode` 交进来（也记进出图记录）；格式为单黑色或加 `--monochrome` 转灰度，长边压到 2000 像素，存 JPEG 到 `analysis/images/candidates/`，原图不动；图题须含“示意”和“AI 生成”；`--approve --note` 核对候选图没被改过后复制到 `output/实施方案/images/`（图题等取作业里现在的写法），连同出图记录和检查记录写进图文清单，先按 `visual_assets.py` 核这一张；`--show-prompts` 给会话工具用的完整提示词；作业写了组图题 `group` 的，“示意”“AI 生成”写在组图题上也算，登记时带进条目（2026-12-16 用户定 B） |
| `image_jobs.py` | 5 | 上面两个脚本共用：项目内的图片路径、出图记录和候选清单的读写（先写临时文件再替换）、取写了提示词的场景图作业、按锁定格式判断是否单黑色（不设时随暗标）、每张已出的次数 |
| `render_flow.py` | 5 | 流程图和组织机构图（v1.1，2026-12-15 用户定 3A）：读 `hfsz-flow/1` 数据（`kind` 为 flow 或 org，节点 2～24 或 2～40 个，节点文字不超 30 字，连线标注不超 8 字，`source_refs` 必填；判断节点要两条以上带条件的出线，每个节点都能从起点走到；组织机构图一个顶层节点、不成环），按最长路径分层，第一条出线保持同列、其余分支往右，回边走右侧通道、跨层边走左侧通道；组织机构图排成树，太宽时最下一级竖排；一律单黑，出 SVG（保留文字）和 300 dpi 灰度 PNG，图里不写图题；`--project` 按锁定格式的版心算插入宽高，插进去后图内字低于 `--min-pt`（默认小五 9 磅，取值八号至四号）的拒绝出图；标点不放行首；不覆盖已有的同名文件 |
| `render_site_map.py` | 5 | 规划底图标注（长篇对照复盘，用户定底图 A）：读 `hfsz-site-map/1` 数据，底图取 PDF 图纸的一页（可选包 pypdfium2）或图片，按比例裁切、遮图签，画作业分区（可用 `label` 指定分区名位置）、带箭头的路线、编号点位（现状方块、拟设圆）、指北针和图例栏（只列图上有的现状、拟设），`--monochrome` 整张转灰度，出 300 dpi PNG 和点位表（编号、名称、性质、面积、说明，面积合计）；点位、路线都要写依据；裁切后不到 900×450 像素的拒绝；不覆盖已有的同名文件；图例各行、“底图”一行和点位编号一样大（v1.1 回归：原来“底图”一行和图例编号更小）；给 `--width-cm`（可加 `--max-height-cm`）时先算插进施组后最小的字多大，低于 `--min-pt`（默认 9 磅）不出图、指向横向整页，摘要报 `printed_pt` |
| `scaffold_matrix.py` | 4 | 从确认过的规则卡和资源卡出响应矩阵骨架：一项评审内容一行，标题照抄原文；按标题关键词预填资源、按条款关键词预填★落点（只预填去处为施组的条款；招标指定的落在标题含重点、难点的那一项）、预填实施进度组织的落点；按规则卡选的类别知识卡预填控制点（标题含重点、难点的不预填，决策 5-4A；与事实卡现场限制矛盾的改写为"现场不设……，写明场外解决方式"，卡片原文附后，输出 `site_limits`，第 6b 步）；每行预填 `cites`（评审内容这一行和落在本项的条款）；按示范文本默认页数的比例在篇幅上限内分页数（“不含封面和目录”口径下封面目录照实登记且仅从正文上限扣余量；上限超过 100 页时封面目录按 1 + 上限/80、余量按上限的 2% 且至少 3 页估；招标文件改写的标题按关键词对到示范文本项取权重，都对不上的按 3 页计权，0.5 页为单位，每项至少 0.5 页，零头按最大余数分，不全堆给一项；评分标准原文逐项写了“标题（N分）”的改按分值分，长篇每项不低于上限的 4%，输出的 `page_weights` 写明用的哪一种）；每项 `sections` 留空待排二级小节、`tables` 留空待放招标附表；评审内容未规定（T-合格）时硬停；已有矩阵时候选另存，不覆盖 |
| `response_matrix.py` | 4（命名和篇幅估算供 5、7 用） | 响应矩阵：与规则卡评审内容逐项对应（原文、顺序、项数）、要点必填、引用的事实资源条款必须存在、事实少于 2 条须写原因（W1）、去处为施组的★全部有落点且去处为提交前清单的不得写成落点（R5、决策 4c-4A）、页数 0.5 页为单位且按 `page_limit.scope` 核对上限（“不含封面和目录”时核对正文预算 ≤ 上限并展示封面目录 2 页与常规总体上限 + 2 页）、实施进度组织落点与分布依据（R13）、`cites` 只收规则卡的行键；每项至少一个二级小节 `sections`（标题不写编号、不超 16 字、项内不重复，各节页数合计等于本项预算）；可选的招标附表 `tables`（原题、所在节、页数不超过本项或那一节的预算，一张附表只放一项，决策 D-B）；生成 `response-matrix.md` 大纲视图（第四节显示预算占上限的比例和 95%～100% 目标（不论上限多少页）、低于保底页数（上限的 4%）的项，第五节列每项的类别知识卡必备要点和参考、未交付的卡，第六节列每项的二级小节和页数及放进本项的附表）；确认时锁定每行依赖的规则行、事实和资源；阶段 4 完成条件；中间稿命名 `实施方案/NN-<评审内容原文>.md`、一级标题和二级标题 `section_heading()`；按锁定格式估算一页字数【推断】；写作闸和稿件门禁共用的输入 `writing_inputs()`、`matrix_items()` |
| `writing_gate.py` | 5 | 按顺序逐项自查和确认，执行资源卡与矩阵前提、稿件门禁，核对标有评审项序号的必需图、审查记录和小节位置，单黑色项目另查本项的图有没有彩色（v1.1）。确认时锁定中间稿、矩阵本项及相关规则、事实和资源。排了两节以上的项按小节自查和确认（`check_section` / `confirm_section`，决策 3A）：前面的节已确认、后面的节没写正文、已写的二级标题照大纲，跑本节的局部门禁；整项自查加查二级标题与大纲一致、每节都已确认。逐节和整项自查核对矩阵排进本项的招标附表已用原题写成表题、图题或标题，带编号的图题、表题按章从“图 N-1”“表 N-1”起连续编号（长篇第 3 步，编号不对挡住确认），写了编号的三级标题在“## N.K”下从“N.K.1”起、四级标题在每个三级标题下从“（1）”起连续编号（编号不对挡住确认）。核对阶段 5 开始和完成条件；登记了组图题的图要在带同一组图题的组图里（2026-12-16 用户定 B） |
| `build_review_draft.py` | 5 | 分章审阅稿（长篇第 2 步，决策 3A）：一项中间稿按锁定格式单独出 `review/审阅稿/NN-<评审内容原文>.docx`，有 Word/WPS 时导出同名 PDF 并计页（COM 计页失败但 PDF 导出成功时直接读该 PDF 页数），和本项预算比（偏差超过 10% 提示按 `longform-budget.md` 第五节校准），记录写 `review/审阅稿/NN.json`，含中间稿的图、表张数，预算 10 页以上、平均每 10 页不到一张的提示图表偏少（只提示，长篇对照复盘用户定 g）；格式打开图文模式（暗标）的改为预算 1 页以上、平均每页不到一张图就提示（组图每张都算，表格不算；v1.1，2026-12-16 用户定 B，原来每 2 页一张），记录多一个 `rich_visuals`；页眉照 `output/manifest.json`；图文清单只按本项核对（`visual_item`），别项的必需图和还没做的图不挡审阅稿；不改状态、不是门禁，不往 `output/` 放文件 |
| `section_gate.py` | 5 | 小节层（长篇第 2 步）：中间稿按二级标题切节（引言归第 1 节）；小节确认锁定本节文字的 sha256 和矩阵这一行除二级小节外的内容、本节自己的条目、放在本节的附表、行里引用的规则事实资源（调别的节不连累本节）；`appendix_issues()` 核对附表原题写进了本项或指定的节；`caption_number_issues()` 核对图表按章连续编号（逐节查时前面各节的编号接着数，附表原题和不带编号的说明不查）；`subheading_number_issues()` 核对写了编号的三级标题“N.K.j”、四级标题“（n）”按出现顺序连续编号（没写编号的标题不查也不占号）；逐节的顺序检查、整项自查的二级标题和逐节确认检查、进度摘要的节数；不导入 `writing_gate.py`；图号连续编号把组图题算进去，组图里的短图名不编号 |
| `check_qingtian_gates.py` | 5、7（第 4a 步） | 稿件门禁编排：对一项或全稿跑内容门禁，B 级阻断、W 级只提示到阶段 7（决策 4a-2A），B5 暗标阻断、其他轨道提示，身份词清单仅 `T-暗标` 必填、非暗标可选（提供则扫，格式有误仍报错）；W4 同时联查已登记历史样本连续 13 字重复率 ≤ 15%；W9 按规则卡选的类别知识卡比对必备要点（每项最多一条）；W10 按事实卡的现场限制比对（第 6b 步）；W11 提示已废止或旧版规范编号；W12 提示正文/表格内部代号泄漏与前置悬空引用；W13 核查专有原词 `verbatim_terms` 字面 100% 匹配、高频专有词改写漂移与异源/叠词笔误；W16 提示劳动力计划表结构；W17 提示措施没写责任岗位或验收标准；W18 提示读起来像代码表（`readability_gates.py`）；全稿和工期/进度项联动核对 `analysis/schedule-plan.json`（B4）；命中编号为门禁、项号、命中内容的哈希；B4、B5、B7、B13、B14、B15 的误报和 W 的不改理由须用户说明后用 `--dismiss` 记进 `review/gate-notes.json`，锁定当时中间稿的 sha256，不存命中原文（决策 4a-1A）；整份中间稿的命中记在第 0 项（`--item 0`），其中只有 B14、B15 和 W 能说明理由，锁定全部中间稿的合并指纹，B1、B9 落点和进度计划文件的 B4 只能改；`--check-item` 和 `--confirm-item` 经 `writing_gate.py` 调它；`section_gate_result()` 给逐节自查只跑一节文字上看得出的门禁（B4、B5、B7、B8、B10、B13 和 W2、W3、W4、W6、W10～W13、W16～W18），能说明理由的 B 列为项末复核、不挡本节；整份检查 `full_run()` 和理由文件的读写由阶段 7 共用；长篇（上限超过 100 页）整份另报 W4、W3 的比例提示（第 0 项，长篇第 4 步）；framed_layout() 读锁定格式的“整节带框”，传给 W6、W18 |
| `text_gates.py` | 5、7（第 4a 步） | 正文层门禁：B5 正文部分（用户提供的身份词清单，仅暗标轨道必填、非暗标可选，电话、长串数字、邮箱，"岗位＋姓名"；决策 4a-3A）、B7（卡片里没有的地名、项目名、单位名，本公司名称归 B5）、B8（章节号和条款号、机械条款前置标签、写作过程用语、Markdown/HTML 残留；本项一级标题与大纲的“第N章 评审内容原文”一字不差时去掉章号再扫，正文里的“第X章”照挡，允许出稿器支持的目录层级标记和版式标记（含带组图题的组图 `gallery-start: 图 N-k …` 和整节带框的标签行 `frame-row: 标签`，v1.1 回归补），残留判定用 `build_response_docx.detect_markdown_leaks`）、B13（报价用语和金额，表格也查；形式评审"未出现投标报价"）、W2（正文和表格数据行量化值缺失及长章节 ≥1200 字低于 4 处/千字的密度偏低提示）、W3、W4（只在本机比对，含项内与项间重复长句及换词近似长段落）、W7（工程概况允许实体事实开篇）、W10（正文要设现场限制禁止的设施或作业，同一句没写不设、场外或错峰预拌解决）、W11（对照 `templates/deprecated-standards.json` 提示已废止旧版施工规范）、W12（方括号数字角标、卡片/资源/规则代号泄漏，M10砂浆、M15实心砖、P8抗渗这类工程规格不算、裸写 `Dxx` 日序、非工期章 `Txx` 任务代号与跨章前置悬空点位代号）、W13（引用事实 `verbatim_terms` 原样字面核查、“等保三级→等级保护”等专有词改写漂移、日文异源汉字与连续叠词笔误）；长篇整份 W4（跨章换词近似或相同的长段占一成以上且不少于 5 段，判据同逐项 W4，用前缀过滤免得两两全比）；成品可见文字和正文段落的抽取 |
| `check_reference_similarity.py` | 5、7（R25、Q10） | 本地离线历史样本与外部参考库查重：对项目成品 DOCX、各章中间稿或 `--target` 文件，与已登记响应样本（`kind="sample"`）及 `--reference` 外部文件/文件夹（支持 PDF/DOCX/MD/TXT）计算连续 13 字滑窗字符重复率（默认红线 ≤ 15%，附 10 字与 8 字诊断、逐参考文件明细、分章节重复率分布与最长连续重复片段定位），输出 `review/similarity-report.json/.md`，超阈值退出码为 1；并为 `check_qingtian_gates.py` 提供 `project_sample_w4_hits()` |
| `site_limits.py` | 4、5、7 | 现场限制：从确认过的事实卡认出禁止设的现场设施或作业（材料堆场、加工区、办公区、生活区、室外堆放点、现场拌合站、夜间高噪作业；禁止词须在同一分句、设施叫法之前，"办公区由发包人提供，严禁吸烟"不算），判断一句话是否照写了这些限制却没写不设、场外、租用、预拌或错峰日间；矩阵骨架（改写控制点）和 W10（比对正文）共用这一张表。设施和叫法是【推断】，新招标文件禁止别的就加一行。只用标准库 |
| `consistency_gates.py` | 5、7（第 4a 步） | 比对层门禁：B1（逐项标题和全稿齐全、顺序、多余文件）、B4（工期、开工竣工日期、相对施工月序超总工期、资源卡人数台数、主要机械规格型号、单塔/群塔一致、物资数量、表格总工期/非分阶段总表/汇总行/表内纵向加总及进度表紧前时序逻辑自洽、补零代号断号、计量单位与对象错配、同名阶段日区间/节点日序/昼夜噪声限值跨章一致（2026-12-07 用户定 A），以及 `analysis/schedule-plan.json` 工期/开工日期一致；有卡片参照值时照卡，没有才各项互比；分阶段明细表不与资源卡比总数，但合计行逐列核对加总，人员、机械表的阶段、时段列也算）、B9（落在本项的★条款写出原文的值、登记的关键词逐个写到，招标指定的只查关键词；整份去处为施组的每条都有落点；无值也无关键词的列为人工核对）、B10（资源卡以外的岗位、机械、工种带数字）、B11、W1、W14（进度计划的不利天气与环境因素测算有没有盖住工期跨过的季节和法定节日；登记了的因素，正文有没有一段写出月份和启动阈值）、W16（劳动力计划表：工种放第一列、阶段放表头、有合计行，2026-12-07 方案甲）、W17（质量、安全、工期、文明施工的措施段落有没有写责任岗位和验收标准，2026-12-07 用户定 A）；长篇整份 W3（80 字以上的正文段没有数字、岗位和《》引用的占三成以上且不少于 10 段，岗位含资源卡上的）；同一处文字只归一个门禁 |
| `addenda_contract_facts.py` | 3 | 补疑和合同条款候选（2026-12-07 用户定 A）：补疑、答疑文件逐行把问和回复配成一条，问答以外的改动句另作一条（最多 60 条）；招标文件的专用合同条款和质量保修书里取合同形式、缺陷责任期、质量保修期、工期延误，通用条款跳过；报价、费用、金额分句先剥掉（守 B13），价格调整、风险幅度不读；每条带建议的 `verbatim_terms`（改成的新做法、带数字的短做法句、规格代号；不到 4 个字的和纯尺寸不建议，v2.15）；由 `scaffold_facts.py` 调用 |
| `coverage_gates.py` | 4、5、7（第 4a 步） | 专业覆盖阻断项 B14（2026-12-07 用户定 A，原提示 W15 同日升为阻断，不在本次范围的用户说明理由后放行）：按 `templates/system-terms.json` 在阶段 1 提取的图纸和招标资料文字里给每个专业、系统计数（写明不含、另行招标的不算），资料里多处出现而整份中间稿没写到或只写到一处的阻断；`check_qingtian_gates.full_run` 和 `self_score.py --audit-pdf` 调用；命令行打印对照表，阶段 4 列目录前跑。阻断项 B15（同日用户定 A）：事实卡里确认过的补疑、合同条款事实，登记的原词没全部写进整份中间稿的按事实各报一条（`term_form()` 归一写法：同一尺寸的不同写法算写到（3.0厚、3.0mm厚、3mm；30*30、30×30；3米、3m），4.5 不算 4.0，2.5mm、13mm 里的 5mm、3mm 不算，v2.15），有补疑事实而全文没提补疑、答疑的另报一条，施组用不上的用户说明理由后放行 |
| `readability_gates.py` | 5、7（第 4a 步，W18） | 读感提示（2026-12-07 真实评分复盘后用户定 A）：逐项算表格文字占比、正文句子长度中位数、每千字“第N日”个数和说理由的词（因此、避免、以便等）个数，超过 30%、50 字、2 个或少于 0.5 处的各提示一条；机械、劳动力、物资、进度计划项不查表格占比，工程概况不查说理由的词，正文不足 800 字只查表格占比；`check_qingtian_gates.raw_item_hits` 每项调用；格式打开“整节带框”的不查表格占比 |
| `check_content_quality.py` | 5、7（第 4a 步，W6） | 文风与反机械化门禁：碎片清单、引导词堆砌（含冒号/句号结尾）、跨小节重复行首加粗引导语/固定段首标签/段中段尾重复模板标签/雷同起句、全项引导语总量、括号编号连续起段、单段多重括号、正文表格化（只许机械、劳动力、管理人员配备、物资计划表等），以及二至四级小节标题简练度检测（拦截不含编号超 16 字或并列堆砌多项内容的冗长标题，一级标题豁免）；去掉命令行；格式打开“整节带框”的不查正文表格化，改查框里带标签的一行不到 40 字又没有图表（frame_fragment_hits） |
| `project_status.py` | 1～8 | 阶段状态闸：阶段 0 只能由格式确认完成；不许跳阶段；阶段 1～8 按完成条件核对（阶段 6、7 的条件在 `final_gate.py`，阶段 8 的在 `submission_checklist.py`），阶段 5 另有开始条件（R8）；`--add-source` 登记补遗并重开阶段 1 起已完成的阶段；`--add-resource` 补登公司资源并重开阶段 3 起已完成的阶段；`--check`、`--confirm` 规则卡、事实卡、资源卡、响应矩阵；`--check-item`（结构加稿件门禁，列出提示、已说明的理由、人工核对项和 `--dismiss` 命令）、`--confirm-item` 逐项中间稿；`--check-section N.K`（结构加本节局部门禁，列出项末复核和提示）、`--confirm-section N.K` 逐节确认排了多节的项；`--confirm-b12` 逐行确认初步评审对照；`--tick` 勾选提交前清单一条，`--not-applicable` 配 `--reason` 记不适用；概览显示成品门禁、初步评审对照、提交前清单的进度和模拟自评的一行，以及登记处现有的资料文件数，一个都没有且阶段 3 未完成时提醒往 `公司资料/` 里放 |
| `office_bridge.py` | 0、1、7 | Word/WPS 自动化：把格式样张或成品导出 PDF（先落临时文件并核对退出码再覆盖目标，避免失败时误认旧文件）；按 COM 注册表找到实际启动的程序并去重（本机 `Word.Application` 启动的可能是 WPS）；在临时副本上读总页数和各一级标题所在页与行位置，主 ProgID 失败时顺次尝试去重挂在 `aliases` 里的备用 ProgID，只读不存；副本导出 PDF 兜底；计页、导出的等待秒数可由调用方给（默认 10 分钟，长篇按上限加长）；在临时副本上用 Excel / WPS 表格把老式 xls 另存为 xlsx（禁用宏，不更新外部链接） |
| `report_page_numbers.py` | 7（门禁 B2、W5） | 成品计页：Word 和 WPS 都在时两边都计，按较大页数判 B2 并记下差异（决策 4b-1A）；按 `page_limit.scope` 核对口径（“不含封面和目录”时核对正文页数并列示封面目录页数、整份总页数及常规总体上限 + 2 页，长篇按大纲 `front_pages` 算常规前页，前页超出致整份超总体上限时触发 W5）；限页多章全本施组整体低于上限的 95% 时发 W5 篇幅利用率提示并在说明行提示尚余页数，不论上限多少页（2026-12-15 用户定）；长篇大纲排到保底（上限的 4%）的项成品低于保底时发 W5；篇幅上限"要求"和"建议"超了都阻断，招标文件没规定上限时不适用；各项页数按标题位置算，精确到行，只能按整页时 W5 放宽 1 页；自动计页失败后才收 `--pdf` 或 `--manual-pages`；结果写 `review/page-count.json`，锁定成品 sha256，不存标题原文；`record_gate()` 按存下的计页重判，阶段 7 复用同一份成品的计页；`office_timeout()` 给长篇的 Word/WPS 多等（100 页以内 10 分钟，每多 1 页 3 秒） |
| `check_qingtian_final.py` | 7（第 4b-2 步） | 阶段 7 门禁编排（决策 A）：一次跑完整份中间稿门禁、B3（当前成品上的 `--final` 校验，内嵌图片和正文与构建报告比对）、成品一级标题的 B1、B2/W5（同一份成品已有的计页直接复用，人工和 PDF 页数不会被覆盖；报告同步列示“不含封面和目录”口径下的正文页数、封面目录页数、整份总页数与常规总体上限）、成品扫描 B6/B5/W8、`output/` 下遗留的清属性备份、B12（与施组有关、未确认的每行一条）；成品上的误报和不改理由 `--dismiss` 记进 `review/final-gate-notes.json`，锁定成品 sha256，与中间稿的理由分开存；写 `review/gate-report.json/.md`，只记门禁、编号、位置和状态，不存命中原文；结果和报告列出成品体积，不进门禁 |
| `file_sizes.py` | 7（长篇第 4 步） | 成品 DOCX 和交付 PDF 的体积提示（用户定招标文件写了才查）：只从规则卡强制条款和 `other_rules` 的原文里认上传大小上限（MB、M、GB、G、兆，几条取最小），没写的只报体积、不比对；超过或到八成时提示压缩照片和大图，DOCX 另报图片张数和总量；只提示，不挡 |
| `docx_body_text.py` | 6、7（门禁 B3） | 成品正文的记录与比对（2026-12-07 用户定 A）：出稿时 `build_response_docx.py` 把逐段正文（去掉全部空白，不含域结果和目录样式的段落）写进构建报告；`check_qingtian_final.py` 拿当前成品比对，出稿后在 Word、WPS 里改过字的阻断，列出改在哪一节、哪几个字。目录页码更新、清属性、清中英文空格不算改动，已用本机 Word 和 WPS 实测；之前出的稿没有记录时放行，记录损坏、成品读不了时阻断 |
| `rehearsal.py` | 5、7（第 1c 步） | 类人评审预演的记录和状态：校验并存 `review/rehearsal/NN.json`、`final.json`（拒绝分数和档次判断、超过 200 字的条目、多余字段），锁定稿件 sha256，稿件一改显示要重做；给 `--check-item` 和 `check_qingtian_final.py` 提供一行状态。不是门禁，不影响确认、退出码、`ready` 和任何阶段的完成条件。预演本身按 `references/rehearsal.md` 做 |
| `real_score_reference.py` | 7 之后（可选） | 真实得分参照（2026-12-07 用户定 A）：读 `templates/real-score-reference.json`（读不出时略过这一节）；按百分位插值把分数折合到参照满分、估一个名次；出“真实得分参照”一节的文字：模拟分只比真实最高分和中位数，高过最高分的写多半打松了，不给名次；实测均值给估计名次。由 `self_score.py` 调用 |
| `self_score.py` | 7 之后（可选） | 模拟青天的自评（2026-11-09 用户定 1A、2A、3A、4A）与外部 PDF 离线体检复盘：`--init-standard` 按规则卡的档次原文和招标文件出 `review/自评/评分标准.json` 候选（示范文本结构：施工组织设计一个评审因素整体打分；不覆盖已有的），`--check-standard` 校验分值、档次（区间连续、从 0 连到分值）或固定分值、分值和评分标准的 ref 回查、每项评审内容只归一个评审因素；`--packet` 只在阶段 7 完成、门禁报告就是当前成品时出评审材料（评分标准原文、打分口径、成品按一级标题分节的正文）和空评分表，长篇（上限超过 100 页）另在 `review/自评/分批/` 下每项出一批材料和评分表、整体打分的再出一批（长篇第 4 步，用户定每章一批）；`--record` 收一份或几份评分表，几份的按项号拼成一份（指纹、评审人要一致，同一项不能评两次）再核对；`--record` 核对独立评审人（新会话或子代理）填的评分表：每项都评、档次和分数对得上、60% 及以下或 90% 及以上（固定分值是满分和 0 分）写充足理由、未提供的 0 分、出处逐字摘自本项章节、没给满分写失分点和怎么改、高于起评分（分值的 75%）写加分依据 `gains`、写了硬伤 `defects` 的项和所在整体分低于分值的 90%（2026-12-07 用户定 A）、不预测入围中标、不收多余字段，总分由脚本算，存 `自评记录.json` 和 `自评报告.md`，锁定成品和评分标准的 sha256；成品、评分标准一改或阶段 7 重开，分数作废；`--audit-pdf <PDF> [--real-scores ...] [--full-points ...]` 纯本机离线体检外部或历史已投 PDF，对照规则卡和事实卡输出规模/字号/量化密度、原词命中、废止规范、模板重复、逻辑冲突与多路真实得分分布校准报告，不改阶段状态。自评报告和体检报告都带“真实得分参照”一节（`real_score_reference.py`）。给进度摘要一行。不是门禁，不进任何阶段的完成条件。做法见 `references/self-score.md` |
| `final_gate.py` | 6、7（第 4b-2 步） | 阶段 6、7 的状态层：阶段 6 要求成品在固定路径、由确认过的那版中间稿按矩阵顺序和锁定格式出稿、版式校验无阻断；阶段 7 要求当前成品没有未放行的阻断和未处理的提示、B12 每行已确认、门禁报告是这次放行的结果；`confirm_b12()` 锁定成品的 sha256 和初步评审表这一行（决策 D9），B3、B4、B9 有阻断时拒绝（决策 4b-3A）；概览一行；`stage7_issues()`、`report_issues()` 供阶段 8 复核 |
| `submission_checklist.py` | 8（第 4c-1 步） | 提交前清单的状态层：按 `templates/submission-checklist.json`、规则卡（初步评审表中与施组无关的行、去处为提交前清单的强制条款、工期质量标准和入围规则原文）和轨道现算清单，不存可手改的清单（决策 4c-1A）；勾选锁定条目内容，S01/S02 另锁成品 sha256 且要求门禁报告是当前成品放行后的结果（决策 4c-2A）；只有按需触发的条目可记不适用，理由是用户原话（决策 4c-3A）；自动核对 `output/` 下只许一份施组，多出的文件名只显示不落盘；阶段 8 完成条件（阶段 7 仍成立）；写 `review/submission-checklist.md` 视图，有未处理条目时退出码为 1 |
| `scan_docx_hygiene.py` | 7（门禁 B6、B5、W8） | 成品扫描：B6 隐藏、同底色、极小或压扁的文字，批注、修订、文档变量，嵌入和外部内容、拉取外部内容的域，面向评审系统的指令性文字（含图片替代文字），不能说明理由放行；B5 查成品上中间稿管不到的地方（文档属性、作者域、封面目录、文本框、脚注尾注、页眉页脚、图片名称和替代文字、超链接、图表数据、文件名），身份词清单仅 `T-暗标`（及暗标格式）必填、非暗标可选（提供则扫，格式有误仍报错），暗标时页眉页脚归 B3；W8 按成品各处文字实际生效的字体查评审端可能没有的字体；`--clean-properties` 先备份，只改 docProps |
| `analyze_reference_layout.py` | 0、2（开工后补登样本时也跑） | 参考施组版式解析（R16 的例外，2026-12-16 用户定）：`--project` 读登记为 sample 的 PDF、DOCX（或直接给一个文件），统计页数、每页字数（不含水印和封面）、正文字号、图片张数和宽度分布、放在表格里的图、表格里的文字占比、满版大表、窄标签列、通栏标题条、颜色、目录是否在封面页、图名编号与否，写 `analysis/reference-layout.json` 和 `analysis/参考版式.md`，给出建议（整节带框、组图一排几张、目录排封面下方、配色用本 Skill 的浅色）；只出统计不摘样本正文，不改状态、不是门禁 |
| `render_format_sample.py` | 0、2 | 列出和筛选格式预设；生成一页格式样张（DOCX，可导出 PDF）和格式确认卡；`--project` 时在项目里出样并登记待确认变更，`--tender-format` 按招标文件覆盖（规则卡评审注释写了扣分而格式规定没登记 `penalty` 的拒绝），`--confirm` 在用户明确同意后锁定；格式打开“整节带框”的样张把同样内容排进带框表格 |

## 常用命令

```powershell
# 开工前的环境自检（只读），缺必需项时退出码为 1
python -X utf8 "<skill目录>/scripts/check_env.py"

# 列出预设，可按字段筛选（字段名可写英文键或中文名）
python -X utf8 "<skill目录>/scripts/render_format_sample.py" --list-presets --filter 行距方式=固定值

# 按预设生成样张，可改个别字段；不装 Word/WPS 时加 --no-pdf
python -X utf8 "<skill目录>/scripts/render_format_sample.py" --output-dir <目录> --preset F2 --set 西文和数字字体="Times New Roman"

# 一次生成全部预设的样张
python -X utf8 "<skill目录>/scripts/render_format_sample.py" --output-dir <目录> --all-presets

# 阶段 0A：摸底熟悉发标人资料包并生成施组素材分拣报告（只读，支持传多个文件/目录）
python -X utf8 "<skill目录>/scripts/triage_tender_pack.py" <招标文件> <发标人资料目录> --output-dir <临时分拣目录>

# 阶段 0B：经用户确认分拣清单后一键抽离素材建项目（或直接用 --tender 建项目，细则见 references/stage-0-init.md）
python -X utf8 "<skill目录>/scripts/prepare_project.py" --root <工作区> --project-name "<项目名称>" --from-triage <临时分拣目录>/triage-report.json --drawings-from-triage priority --format-preset F2
python -X utf8 "<skill目录>/scripts/prepare_project.py" --root <工作区> --project-name "<项目名称>" --tender <招标文件> --format-preset F2

# 用户明确同意样张后锁定格式
python -X utf8 "<skill目录>/scripts/render_format_sample.py" --project <项目目录> --confirm

# 阶段 2：按招标文件覆盖格式，出三列差异和新样张（细则见 references/stage-6-assembly.md）
python -X utf8 "<skill目录>/scripts/render_format_sample.py" --project <项目目录> --tender-format <项目目录>/analysis/tender-format.json

# 阶段 1：提取（细则见 references/stage-1-extract.md）；每个阶段开始时都可先 --start <N> 记为进行中（前面的阶段须已完成）
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --start 1
python -X utf8 "<skill目录>/scripts/extract_text.py" --project <项目目录>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 1
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --add-source <补遗> [--kind tender|drawing|sample]

# 阶段 2：规则卡候选、校验、用户同意后确认（细则见 references/stage-2-analysis.md）
python -X utf8 "<skill目录>/scripts/scaffold_rule_card.py" <项目目录>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check rule-card
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm rule-card
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 2

# 阶段 3：事实卡候选、公司资源编目、两张卡校验与确认（细则见 references/stage-3-facts-resources.md）
python -X utf8 "<skill目录>/scripts/scaffold_facts.py" <项目目录>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check fact-card
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm fact-card
python -X utf8 "<skill目录>/scripts/index_materials.py" --project <项目目录> [--show "<编目路径>"]
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check resource-card
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm resource-card
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --add-resource <补充的公司资料>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 3

# 阶段 4：响应矩阵骨架、校验、用户同意后确认大纲（细则见 references/stage-4-matrix.md）
python -X utf8 "<skill目录>/scripts/scaffold_matrix.py" <项目目录>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check response-matrix
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm response-matrix
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 4

# 阶段 5：逐项撰写，一项一自查一确认（细则见 references/stage-5-writing.md）
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --start 5
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check-section <N.K>    # 排了多节的项逐节自查
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm-section <N.K>  # 用户明确同意后
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --check-item <N>
python -X utf8 "<skill目录>/scripts/build_review_draft.py" <项目目录> --item <N> [--no-pdf] [--office word|wps]   # 分章审阅稿
python -X utf8 "<skill目录>/scripts/generate_images.py" --list-providers   # 哪家图片 API 的 key 已设置（不显示 key）
python -X utf8 "<skill目录>/scripts/generate_images.py" <项目目录> --provider <用户选的> [--dry-run] [--only <图号>]   # 场景图走 API 出图
python -X utf8 "<skill目录>/scripts/prepare_images.py" <项目目录> --show-prompts   # 会话自带工具出图用的提示词
python -X utf8 "<skill目录>/scripts/prepare_images.py" <项目目录> --id <图号> [--raw <图片> --tool <工具名> --mode 会话内置工具]   # 处理成候选
python -X utf8 "<skill目录>/scripts/prepare_images.py" <项目目录> --id <图号> --approve --note "<看过的内容和结论>"   # 看过合格后登记
python -X utf8 "<skill目录>/scripts/render_quantity_chart.py" <数据.json> --output-dir <项目目录>/output/实施方案/images [--monochrome]   # 工程量条形图
python -X utf8 "<skill目录>/scripts/render_flow.py" <流程图.json> --output-dir <项目目录>/output/实施方案/images --project <项目目录>   # 黑白流程图、组织机构图
python -X utf8 "<skill目录>/scripts/render_site_map.py" <底图标注.json> --output-dir <项目目录>/output/实施方案/images [--monochrome] [--width-cm 25.7 --max-height-cm 14]   # 规划底图标注
python -X utf8 "<skill目录>/scripts/rehearsal.py" <项目目录> --item <N> --record <记录.json>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm-item <N>
python -X utf8 "<skill目录>/scripts/check_qingtian_gates.py" <项目目录> [--item <N>]
python -X utf8 "<skill目录>/scripts/check_qingtian_gates.py" <项目目录> --item <N> --dismiss <编号> --reason "<用户说明的理由>"
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 5

# 阶段 6：出稿与校验；Word 更新目录和页码后加 --final 复验
python -X utf8 "<skill目录>/scripts/build_response_docx.py" --manifest <项目目录>/output/manifest.json --output <项目目录>/output/施工组织设计.docx
python -X utf8 "<skill目录>/scripts/validate_docx_format.py" <项目目录>/output/施工组织设计.docx [--final]

python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 6

# 阶段 7：Word 保存 → 清属性 → 门禁（细则见 references/stage-7-gates.md）
python -X utf8 "<skill目录>/scripts/scan_docx_hygiene.py" <项目目录>/output/施工组织设计.docx --clean-properties
python -X utf8 "<skill目录>/scripts/check_qingtian_final.py" <项目目录> [--office auto|word|wps]
python -X utf8 "<skill目录>/scripts/check_qingtian_final.py" <项目目录> --dismiss <编号> --reason "<用户说明的理由>"
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --confirm-b12 <行号>
python -X utf8 "<skill目录>/scripts/rehearsal.py" <项目目录> --final --record <记录.json>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 7

# 阶段 8：提交前清单（细则见 references/stage-8-submission.md）
python -X utf8 "<skill目录>/scripts/submission_checklist.py" <项目目录>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --tick <编号>
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --not-applicable <编号> --reason "<用户说明的理由>"
python -X utf8 "<skill目录>/scripts/project_status.py" <项目目录> --complete 8

# 阶段 7 之后（可选）：模拟自评，模拟，不是青天的评分（细则见 references/self-score.md）
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录> --init-standard
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录> --check-standard
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录> --packet
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录> --record <评分表.json> [<长篇各批的评分表.json> ...]
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录> --audit-pdf <外部PDF> [--real-scores 4.23,4.25,4.24] [--full-points 5]
python -X utf8 "<skill目录>/scripts/self_score.py" <项目目录>

# 类别知识卡：改 JSON 后校验并重出视图（说明见 references/category-cards/DIRECTORY.md）
python -X utf8 "<skill目录>/scripts/category_cards.py" --write

# 单独查看成品扫描、历史参考库查重或计页
python -X utf8 "<skill目录>/scripts/scan_docx_hygiene.py" <项目目录>/output/施工组织设计.docx
python -X utf8 "<skill目录>/scripts/check_reference_similarity.py" <项目目录> [--reference <历史参考文件或目录>] [--max-similarity 15.0]
python -X utf8 "<skill目录>/scripts/report_page_numbers.py" --probe
python -X utf8 "<skill目录>/scripts/report_page_numbers.py" <项目目录>/output/施工组织设计.docx [--office auto|word|wps]
python -X utf8 "<skill目录>/scripts/report_page_numbers.py" <成品> --pdf <PDF> | --manual-pages <页数> --reason "<怎么数的>"
```

## 测试

回归测试不随 Skill 分发，在开发仓库的 `tests/` 下：`tests/test_qingtian_format.py`（格式层与生成器）、`tests/test_qingtian_validate.py`（格式校验）、`tests/test_qingtian_kickoff.py`（开工、确认锁定、招标文件覆盖）、`tests/test_qingtian_analysis.py`（提取、规则卡、阶段状态闸）、`tests/test_qingtian_cards.py`（事实卡、资源编目、资源卡、阶段 3）、`tests/test_qingtian_matrix.py`（响应矩阵、大纲确认、逐项写作闸、阶段 4/5）、`tests/test_qingtian_gates.py`（稿件门禁）、`tests/test_qingtian_final.py`（成品扫描与计页；真机计页设 `QINGTIAN_OFFICE_TESTS=1` 才跑）、`tests/test_qingtian_stage7.py`（阶段 6/7 完成条件、阶段 7 门禁编排、B12、门禁报告）、`tests/test_qingtian_submission.py`（提交前清单、阶段 8）、`tests/test_qingtian_category.py`（类别知识卡）、`tests/test_qingtian_smoke.py`（命令行端到端冒烟：各说明文档里的命令与脚本参数一致，一个虚构项目只用文档里的命令从阶段 0 走到阶段 8）。测试经 `tests/qingtian_loader.py` 加载本目录。
