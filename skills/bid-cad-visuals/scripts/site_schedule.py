"""从同一份施组日历或双代号网络提取施工时段。停工只遮掉作业日，不重复加到工期。"""
from collections import defaultdict, deque
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path


def integer(n, name, minimum=1):
    if type(n) is not int or n < minimum:
        raise ValueError(f"{name} 须为不小于 {minimum} 的整数")
    return n


def name_of(row, field):
    v = row.get(field)
    if not isinstance(v, str) or not v.strip() or len(v.splitlines()) != 1 or v.strip() != v:
        raise ValueError(field + " 须为非空单行文字且无首尾空白")
    return v


def span(start, end):
    return f"第{start}天" if start == end else f"第{start}～{end}天"


def earliest(rows, duration):
    """无附加时滞的双代号网络。按拓扑次序求最早事件日，零日虚工作也参与汇合。"""
    edges, incoming = defaultdict(list), defaultdict(int)
    for row in rows:
        a, b = (integer(row.get(k), k) for k in ("from", "to"))
        days = integer(row.get("days"), "days", 0)
        edges[a].append((b, days))
        incoming.setdefault(a, 0)
        incoming[b] += 1
    roots = deque(node for node in incoming if not incoming[node])
    leaves = set(incoming) - edges.keys()
    if len(roots) != 1 or len(leaves) != 1:
        raise ValueError("双代号网络须有唯一的起点和终点，检查断网或循环")
    events = defaultdict(int)
    while roots:
        a = roots.popleft()
        for b, days in edges[a]:
            events[b] = max(events[b], events[a] + days)
            incoming[b] -= 1
            if not incoming[b]:
                roots.append(b)
    if any(incoming.values()):
        raise ValueError("双代号网络存在循环，不能计算作业时间")
    last = events[leaves.pop()]
    if last != duration:
        raise ValueError(f"网络终点第{last}天与计划工期{duration}天不一致，先核对进度版次")
    return events


def intervals(start, end, stops):
    """返回未停工的闭区间，避免在停工前后拼出虚假的连续窗口。"""
    for left, right in stops:
        if right < start:
            continue
        if left > end:
            break
        if start < left:
            yield start, left-1
        start = right+1
    if start <= end:
        yield start, end


class Schedule:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("进度计划须为 JSON 对象")
        self.project = name_of(data, "project_name")
        self.duration = integer(data.get("duration_days"), "duration_days")
        self.stamp = sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.start = data.get("start_date")
        if self.start is not None:
            try:
                day = date.fromisoformat(self.start)
                if self.start != day.isoformat():
                    raise ValueError("日期格式无效")
                day + timedelta(days=self.duration-1)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("开工日期或工期无效，未知日期请填 null") from exc
        rows = data.get("activities")
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise ValueError("activities 须列出计划活动")
        self.network = any("from" in r or "to" in r for r in rows)
        if self.network and any("start_day" in r or "end_day" in r for r in rows):
            raise ValueError("网络与明确起止日不得混填，请先对齐同版计划")
        events = earliest(rows, self.duration) if self.network else None
        self.tasks = {}
        for row in rows:
            if self.network:
                if row["days"] == 0:
                    if row.get("id") or row.get("name"):
                        raise ValueError("零日虚工作不能附带实际作业，节点请放 milestones")
                    continue
                first = events[row["from"]] + 1
                last = first + row["days"] - 1
            else:
                first, last = (integer(row.get(k), k) for k in ("start_day", "end_day"))
                if "days" in row and integer(row["days"], "days") != last-first+1:
                    raise ValueError("明确起止日与持续天数不符")
            key = name_of(row, "id")
            if key in self.tasks or last < first or last > self.duration:
                raise ValueError(f"{key} 重复、起止倒置或超工期")
            self.tasks[key] = dict(name=name_of(row, "name"), start=first, end=last)
        stops = data.get("shutdowns", [])
        if not isinstance(stops, list) or not all(isinstance(r, dict) for r in stops):
            raise ValueError("shutdowns 须为全场停工区间列表")
        self.stops = []
        for row in stops:
            a = integer(row.get("start_day"), "停工首日")
            b = a+integer(row.get("days"), "停工天数")-1
            if b > self.duration or row.get("end_day", b) != b or "activities" in row:
                raise ValueError("仅接受工期内的全场停工，局部停工须在对应工作中拆段")
            self.stops.append((a, b))
        self.stops.sort()
        self.periods = self.split()

    def split(self):
        bounds = {1, self.duration+1}
        for task in self.tasks.values():
            bounds.update((task["start"], task["end"]+1))
        for a, b in self.stops:
            bounds.update((a, b+1))
        edges = sorted(bounds)
        periods = []
        for a, end in zip(edges, edges[1:]):
            stopped = any(l <= a <= r for l, r in self.stops)
            ids = [] if stopped else [k for k, t in self.tasks.items() if t["start"] <= a <= t["end"]]
            periods.append(dict(start=a, end=end-1, stopped=stopped, ids=ids))
        return periods

    def common(self, keys, first=1, last=None):
        if not keys or any(key not in self.tasks for key in keys):
            raise ValueError("共同时间须关联计划中实际存在的工作编号")
        left = max(first, max(self.tasks[k]["start"] for k in keys))
        right = min(self.duration if last is None else last, min(self.tasks[k]["end"] for k in keys))
        return list(intervals(left, right, self.stops))

    def duration_label(self, key):
        return "、".join(span(a, b) for a, b in self.common([key])) or "无可用作业日"

    def write(self, out):
        # 只写入展示需要的列。机具、危大认定、天气预留和其他本地备注均不从名称推断。
        data = dict(project=self.project, duration=self.duration, start=self.start, network=self.network,
                    tasks=self.tasks, periods=self.periods, stops=self.stops)
        payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
        template = Path(__file__).resolve().parents[1]/"assets"/"timeline.html"
        (out/"timeline.local.html").write_text(template.read_text(encoding="utf-8").replace(
            "/*SCHEDULE*/", payload), encoding="utf-8")
        data["sha256"] = self.stamp
        (out/"schedule.local.json").write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
        lines = ["# 施工时段与场布候选", "", self.project, "",
                 ("经网络最早时间推算。非关键工作可能有时差，须核实际部署。" if self.network
                  else "按计划明确的起止日计算。"),
                 "全场停工不显示作业。时间重叠只是候选，图纸定位、工序交接和资源仍须核实。",
                 "", "[逐日查看](timeline.local.html)", ""]
        for p in self.periods:
            label = "全场停工" if p["stopped"] else "、".join(
                f'{k} {self.tasks[k]["name"]}' for k in p["ids"]) or "无计划作业"
            lines.append(f'- {span(p["start"], p["end"])}　{label}')
        (out/"periods.local.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
