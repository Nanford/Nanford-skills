"""给当前会话的 Agent 整理逐幅生图输入。平台工具由 Agent 直接调用。"""
from typing import NamedTuple


class ImageTask(NamedTuple):
    filename: str
    label: str
    prompt: str
    references: tuple[str, ...] = ()


def prompt_sheet(title, tasks, demo=False):
    guard = ("合成示例，不用于投标。" if demo else
             "仅本地待审。轮廓、裁图和画面描述可能含工程信息，平台或输入范围未获授权不得外发。")
    lines = [f"# {title}", "", guard, "",
             "需要成图时，由当前 Agent 逐幅调用内置生图工具。仅发送缩进的画面提示词和核准参考图。"
             "收到并核对图片后再将其用于续图。", ""]
    for task in tasks:
        lines += [f"## {task.label}", "", f"建议文件名　`{task.filename}`"]
        if task.references:
            refs = "、".join(f"`{name}`" for name in task.references)
            lines += ["", f"附上已核参考图　{refs}"]
        # 让提示词与本地调度信息分开，文件名、核图说明和标题不进入画面。
        lines += ["", *("    " + s for s in task.prompt.splitlines()), ""]
    return "\n".join(lines)


def review_status(tasks):
    return "\n".join([
        "脚本仅准备输入。收到当前 Agent 内置工具返回的图片后，逐幅核对并记录结果。", "",
        *(f"- [ ] `{t.filename}` 已收到图片并核对画面" for t in tasks),
    ])


def announce(out, tasks):
    print(f"已准备 {len(tasks)} 幅生图输入，尚未生成图片。"
          f"成图任务由当前 Agent 读取 {out.resolve() / 'image-prompts.md'} 并调用内置生图工具。")
