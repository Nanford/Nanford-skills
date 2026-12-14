"""Real 青天 score reference of hefeishizu-bid: where a technical score sits among what real bidders actually got.

INPUT: templates/real-score-reference.json (per real project: percentiles and counts of every bidder's technical
       score from a published score sheet, no bidder or project names, no prices).
OUTPUT: load_reference() -> dict | None (None when the file is missing or malformed, so a report never fails on it);
        position(score, full_points, data_set) -> {scaled, share_below, rank, count} on that set's scale (a real
        mean whose full points are unknown is not placed);
        reference_lines(reference, simulated_total, total_points, real_mean, real_points) -> Markdown lines of the
        真实得分参照 section, used by self_score's 自评报告 and 外部标书体检报告 and by its --real-scores output.
POS: calibration aid of self_score.py (2026-12-07 用户定 A), not a gate and not a forecast. One real project's
     639 scores showed the simulation running about 20 points high, above the field's real maximum; showing
     that scale next to every simulated total keeps a simulated 90 from being read as a likely score. It is
     never put into the reviewer's packet (references/self-score.md: real scores would pull the reviewer up),
     and a simulated score gets no rank, only its distance to the real maximum and median.
"""

from __future__ import annotations

import json
from pathlib import Path

REFERENCE_FILE = Path(__file__).resolve().parents[1] / "templates" / "real-score-reference.json"
REFERENCE_SCHEMA = "hfsz-real-score-reference/1"
PERCENTILE_POINTS = 101  # 第 0～100 百分位
SET_KEYS = ("label", "method", "full_points", "count", "max", "median", "top5_cutoff", "at_least", "percentiles")
CAVEAT = ("参照是别的项目公布的真实技术分，评审内容、对手和评委都不同：只用来看真实分落在什么区间、模拟分偏高多少，"
          "不拿来跟别家的标书比高低，也不预测本项目的名次、入围和中标")


def valid_set(data_set: object) -> bool:
    if not isinstance(data_set, dict) or not all(key in data_set for key in SET_KEYS):
        return False
    percentiles = data_set["percentiles"]
    return (isinstance(percentiles, list) and len(percentiles) == PERCENTILE_POINTS
            and all(isinstance(value, (int, float)) for value in percentiles)
            and percentiles == sorted(percentiles) and data_set["full_points"] > 0 and data_set["count"] > 0)


def load_reference(path: Path = REFERENCE_FILE) -> dict | None:
    """读不出、格式不对的返回 None：参照只是附注，不能拖累自评和体检报告。"""
    try:
        reference = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(reference, dict) or reference.get("schema") != REFERENCE_SCHEMA:
        return None
    sets = [data_set for data_set in reference.get("sets") or [] if valid_set(data_set)]
    return {**reference, "sets": sets} if sets else None


def share_below(scaled: float, percentiles: list[float]) -> float:
    """按百分位表线性插值：参照场里分数低于 scaled 的投标人约占多少。"""
    if scaled <= percentiles[0]:
        return 0.0
    if scaled >= percentiles[-1]:
        return 1.0
    for index in range(len(percentiles) - 1):
        low, high = percentiles[index], percentiles[index + 1]
        if low <= scaled <= high:
            fraction = (scaled - low) / (high - low) if high > low else 0.0
            return (index + fraction) / (len(percentiles) - 1)
    return 1.0


def position(score: float, full_points: float | None, data_set: dict) -> dict:
    """折到参照场的满分后估一个名次；full_points 不知道时按参照场的满分算。"""
    scale = data_set["full_points"] / full_points if full_points else 1.0
    scaled = score * scale
    below = share_below(scaled, data_set["percentiles"])
    count = data_set["count"]
    rank = min(count, max(1, round(count * (1 - below)) + 1))
    return {"scaled": round(scaled, 2), "share_below": round(below, 4), "rank": rank, "count": count}


def set_lines(data_set: dict) -> list[str]:
    counts = "、".join(f"{floor} 分以上 {number} 家" for floor, number in data_set["at_least"].items())
    spread = (f"；同一投标人几位评委的分差中位数 {data_set['judge_spread_median']} 分"
              if "judge_spread_median" in data_set else "")
    lines = [f"- {data_set['label']}（{data_set['method']}，满分 {data_set['full_points']}）：{data_set['count']} 家有技术分，"
             f"最高 {data_set['max']}，中位数 {data_set['median']}，第 5 名 {data_set['top5_cutoff']}；{counts}{spread}"]
    own = data_set.get("own") or {}
    if own.get("simulated") and own.get("real") is not None:
        simulated = own["simulated"]
        shown = f"{min(simulated):g}～{max(simulated):g}" if len(simulated) > 1 else f"{simulated[0]:g}"
        rank = f"，{data_set['count']} 家里第 {own['rank']} 名" if own.get("rank") else ""
        lines.append(f"  - 本 Skill 出的成品在这一场：模拟 {shown} 分，真实 {own['real']} 分{rank}")
    lines += [f"  - {remark}" for remark in data_set.get("remarks") or []]
    return lines


def simulated_lines(data_set: dict, total: float, total_points: float) -> list[str]:
    scaled = position(total, total_points, data_set)["scaled"]
    if scaled > data_set["max"]:
        return [f"- 本次模拟分折合满分 {data_set['full_points']} 是 {scaled:g}，比这一场真实的最高分 {data_set['max']} 还高："
                "多半打松了。按 75% 起评、硬伤封顶再核一遍加分依据，不要把它当成能拿到的分"]
    return [f"- 本次模拟分折合满分 {data_set['full_points']} 是 {scaled:g}（这一场真实最高 {data_set['max']}、"
            f"中位数 {data_set['median']}）；已知模拟分偏高过约 20 分"]


def real_lines(data_set: dict, mean: float, points: float | None) -> list[str]:
    if not points:  # 5 分制的 4.23 当成百分制会排到最后一名
        return ["- 实测均值没有放进参照分布：不知道满分（传 --full-points，或在规则卡的评分办法里写明施组几分）"]
    spot = position(mean, points, data_set)
    return [f"- 实测均值折合满分 {data_set['full_points']} 是 {spot['scaled']:g}，放进这一场约第 {spot['rank']} 名 / "
            f"{spot['count']}（约 {spot['share_below']:.0%} 的投标人分数比它低）"]


def reference_lines(reference: dict | None, *, simulated_total: float | None = None, total_points: float | None = None,
                    real_mean: float | None = None, real_points: float | None = None, heading: str = "##") -> list[str]:
    """真实得分参照一节；参照读不出时只留一句说明。"""
    lines = [f"{heading} 真实得分参照", ""]
    if not reference:
        return lines + [f"- 参照文件 templates/{REFERENCE_FILE.name} 读不出或格式不对，这一节略过", ""]
    lines += [f"> {CAVEAT}。", ""]
    for data_set in reference["sets"]:
        lines += set_lines(data_set)
        if simulated_total is not None and total_points:
            lines += simulated_lines(data_set, simulated_total, total_points)
        if real_mean is not None:
            lines += real_lines(data_set, real_mean, real_points)
    return lines + [""]
