"""探针判读规则引擎（纯函数，不依赖 Flask / SQLAlchemy / 数据库）。

三层规则，设计见 docx/F33-第二批-实施方案-待审核.md §3：

    L1 细胞级  judge_cell()
       异常  <=>  NOT( red >= cell_red_min
                    AND green >= cell_green_min
                    AND (cell_yellow_min IS NULL OR yellow >= cell_yellow_min) )

    L2 区域级  aggregate_region()
       阳性  <=>  abnormal_cells / total_cells  >=  region_abnormal_ratio
       （比较符可配 '>'，默认 '>='，即正好一半判阳性）

    L3 病例级  combine_case()
       case_combine = 'any' -> 任一区域阳性即阳性
       case_combine = 'all' -> 全部区域阳性才阳性

四条不可违反的约束：

1. 规则未配置 / 未启用 / 规则里没有任何颜色约束 -> 返回 None（未判定），
   绝不默认判阴性。未判定不进阳性率分母。
2. 「无细胞」与「没有细胞分布数据」是两件事：
   cell_total == 0 且区域细胞数为 0  -> reason='no_cells'
   cell_total == 0 但区域细胞数 > 0  -> reason='no_pattern'（历史数据未回填）
3. 细胞计数一律按标签里的「共 N 个细胞」加权，不按轮廓条数计。
4. 规则改版不自动重判：调用方传入哪一版规则，结果就记哪一版 rule_version。
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_RATIO = 0.5
DEFAULT_COMPARATOR = ">="
DEFAULT_COMBINE = "any"
DEFAULT_MIN_ASSIGN_RATIO = 0.3

COLOR_ALIASES = {
    "0": "red",
    "red": "red",
    "r": "red",
    "1": "green",
    "green": "green",
    "g": "green",
    "2": "yellow",
    "yellow": "yellow",
    "y": "yellow",
}

_UNKNOWN_COLOR = "unknown"
_COLOR_KEYS = ("red", "green", "yellow", _UNKNOWN_COLOR)


# ---------------------------------------------------------------------------
# 基础取值工具（同时兼容 dict / SQLAlchemy 行 / dataclass）
# ---------------------------------------------------------------------------


def _field(obj: Any, name: str, default: Any = None) -> Any:
    """读取字段。字段存在但值为 None 时返回 None，与「没有该字段」区分开。"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _to_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _to_int_or_none(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or value == "":
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):  # NaN / inf
        return default
    return result


def rule_enabled(rule: Any) -> bool:
    """规则是否可用。None / enabled=0 一律视为不可用（不判）。"""
    if rule is None:
        return False
    return bool(_to_int(_field(rule, "enabled", 1), 1))


def rule_version_of(rule: Any) -> Optional[int]:
    return _to_int_or_none(_field(rule, "rule_version"))


def normalize_color(value: Any) -> str:
    """类别值 -> red / green / yellow / unknown。AI 侧 0=红、1=绿、2=黄（实测 2 未出现）。"""
    if value is None:
        return _UNKNOWN_COLOR
    return COLOR_ALIASES.get(str(value).strip().lower(), _UNKNOWN_COLOR)


# ---------------------------------------------------------------------------
# L1 细胞级
# ---------------------------------------------------------------------------


def judge_cell(red: Any, green: Any, yellow: Any = 0, rule: Any = None) -> Optional[bool]:
    """单个细胞是否异常。

    返回 True=异常，False=正常，None=规则未配置/未启用/无任何约束（未判定）。
    """
    if not rule_enabled(rule):
        return None

    red_min = _to_int_or_none(_field(rule, "cell_red_min"))
    green_min = _to_int_or_none(_field(rule, "cell_green_min"))
    yellow_min = _to_int_or_none(_field(rule, "cell_yellow_min"))

    if red_min is None and green_min is None and yellow_min is None:
        # 规则里一个约束都没配，判不了，不能默认「正常」
        return None

    red_n = _to_int(red)
    green_n = _to_int(green)
    yellow_n = _to_int(yellow)

    if red_min is not None and red_n < red_min:
        return True
    if green_min is not None and green_n < green_min:
        return True
    if yellow_min is not None and yellow_n < yellow_min:
        return True
    return False


# ---------------------------------------------------------------------------
# 区域细胞颜色分布
# ---------------------------------------------------------------------------


def parse_pattern_key(key: Any) -> Optional[Tuple[int, int, int]]:
    """'2,1,0' -> (2, 1, 0)；非法键返回 None。"""
    if isinstance(key, (list, tuple)):
        parts: Sequence[Any] = key
    else:
        parts = str(key).split(",")
    if len(parts) != 3:
        return None
    values = []
    for part in parts:
        try:
            number = int(str(part).strip())
        except (TypeError, ValueError):
            return None
        if number < 0:
            return None
        values.append(number)
    return values[0], values[1], values[2]


def load_pattern_stats(raw: Any) -> Dict[str, Any]:
    """把写库的 TEXT / dict 统一成 dict。非法内容返回空 dict。"""
    if raw is None:
        return {}
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            raw = json.loads(text)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    return raw


def build_pattern_stats(cells: Iterable[Any]) -> Dict[str, int]:
    """[{'red':2,'green':1,'yellow':0,'cell_count':1}, ...] -> {'2,1,0': 细胞数}

    cell_count 来自标签里的「共 N 个细胞」，一个轮廓可能代表多个细胞。
    """
    stats: Dict[str, int] = {}
    for cell in cells or []:
        red = _to_int(_field(cell, "red", 0))
        green = _to_int(_field(cell, "green", 0))
        yellow = _to_int(_field(cell, "yellow", 0))
        count = _to_int(_field(cell, "cell_count", 1), 1)
        if count <= 0:
            count = 1
        key = "%d,%d,%d" % (red, green, yellow)
        stats[key] = stats.get(key, 0) + count
    return stats


# ---------------------------------------------------------------------------
# L2 区域级
# ---------------------------------------------------------------------------


def aggregate_region(
    pattern_stats: Any,
    rule: Any = None,
    total_cells: Optional[int] = None,
) -> Dict[str, Any]:
    """按细胞颜色分布判定一个区域。

    pattern_stats: {'2,1,0': 38, '1,1,0': 20} 或对应的 JSON 文本
    total_cells:   区域表里的 cell_count，仅用于核对分布是否完整，不参与分母

    返回:
        rule_version       用了哪版规则（None=没有规则）
        total_cells        参与判定的细胞数（= 分布里各组合之和，判定分母）
        expected_cells     传入的区域 cell_count（核对用，可能为 None）
        cells_mismatch     分布细胞数与 cell_count 不一致
        abnormal_cells     异常细胞数（规则不可用时为 None，不是 0）
        ratio              abnormal_cells / total_cells
        verdict            'positive' / 'negative' / None
        reason             None / 'no_rule' / 'no_cells' / 'no_pattern' / 'bad_pattern'
        invalid_patterns   键解析失败的条目数
    """
    stats = load_pattern_stats(pattern_stats)
    result: Dict[str, Any] = {
        "rule_version": rule_version_of(rule),
        "total_cells": 0,
        "expected_cells": _to_int_or_none(total_cells),
        "cells_mismatch": False,
        "abnormal_cells": None,
        "ratio": None,
        "verdict": None,
        "reason": None,
        "invalid_patterns": 0,
    }

    counted = 0
    abnormal = 0
    invalid = 0
    for key, value in stats.items():
        counts = parse_pattern_key(key)
        cells = _to_int(value)
        if counts is None:
            invalid += 1
            continue
        if cells <= 0:
            continue
        counted += cells
        if judge_cell(counts[0], counts[1], counts[2], rule) is True:
            abnormal += cells

    result["total_cells"] = counted
    result["invalid_patterns"] = invalid
    expected = result["expected_cells"]
    if expected is not None and counted and expected != counted:
        result["cells_mismatch"] = True

    if not rule_enabled(rule):
        result["reason"] = "no_rule"
        return result

    if counted == 0:
        if expected:
            # 区域里有细胞，但没有颜色分布数据（历史快照未回填），不能当阴性
            result["reason"] = "no_pattern"
        elif invalid:
            result["reason"] = "bad_pattern"
        else:
            result["reason"] = "no_cells"
        return result

    threshold = _to_float(_field(rule, "region_abnormal_ratio"), DEFAULT_RATIO)
    if threshold is None or threshold < 0.0 or threshold > 1.0:
        # 非法阈值不能悄悄变成「永远阴性」把阳性洗掉，回落默认值
        threshold = DEFAULT_RATIO
    comparator = str(_field(rule, "region_comparator", DEFAULT_COMPARATOR) or DEFAULT_COMPARATOR).strip()
    if comparator not in (">", ">="):
        comparator = DEFAULT_COMPARATOR

    ratio = abnormal / counted
    positive = ratio > threshold if comparator == ">" else ratio >= threshold

    result["abnormal_cells"] = abnormal
    result["ratio"] = round(ratio, 6)
    result["verdict"] = "positive" if positive else "negative"
    return result


# ---------------------------------------------------------------------------
# L3 病例级
# ---------------------------------------------------------------------------


def _region_verdict(item: Any) -> Optional[str]:
    if item is None:
        return None
    if isinstance(item, str):
        return item or None
    return _field(item, "verdict")


def _region_reason(item: Any) -> Optional[str]:
    if isinstance(item, dict):
        return item.get("reason")
    return getattr(item, "reason", None) if item is not None else None


def combine_case(regions: Iterable[Any], case_combine: Optional[str] = DEFAULT_COMBINE) -> Dict[str, Any]:
    """多区域合成病例结论。

    regions 可以是 aggregate_region() 的返回值列表，也可以是 'positive'/'negative' 字符串列表。
    """
    positives = negatives = undetermined = 0
    reasons = set()
    for item in regions or []:
        verdict = _region_verdict(item)
        if verdict == "positive":
            positives += 1
        elif verdict == "negative":
            negatives += 1
        else:
            undetermined += 1
            reason = _region_reason(item)
            if reason:
                reasons.add(reason)

    total = positives + negatives + undetermined
    mode = (case_combine or DEFAULT_COMBINE).strip().lower()
    if mode not in ("any", "all"):
        mode = DEFAULT_COMBINE

    result: Dict[str, Any] = {
        "verdict": None,
        "reason": None,
        "case_combine": mode,
        "positive_regions": positives,
        "negative_regions": negatives,
        "undetermined_regions": undetermined,
    }

    if total == 0:
        result["reason"] = "no_regions"
        return result

    if positives + negatives == 0:
        if reasons == {"no_rule"}:
            result["reason"] = "no_rule"
        elif reasons == {"no_cells"}:
            result["reason"] = "no_cells"
        elif reasons:
            result["reason"] = "undetermined"
        else:
            result["reason"] = "no_cells"
        return result

    if mode == "all":
        if positives == total:
            result["verdict"] = "positive"
        elif negatives > 0:
            result["verdict"] = "negative"
        else:
            result["reason"] = "undetermined"
        return result

    if positives > 0:
        result["verdict"] = "positive"
    elif undetermined == 0:
        result["verdict"] = "negative"
    else:
        result["reason"] = "undetermined"
    return result


# ---------------------------------------------------------------------------
# AI 点 -> 细胞归属
# ---------------------------------------------------------------------------


def _normalize_coords(coords: Any) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for item in coords or []:
        if isinstance(item, dict):
            x, y = item.get("x"), item.get("y")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            x, y = item[0], item[1]
        else:
            return []
        try:
            out.append((float(x), float(y)))
        except (TypeError, ValueError):
            return []
    return out


def _point_xy(point: Any) -> Optional[Tuple[float, float]]:
    if isinstance(point, dict):
        x, y = point.get("x", point.get("cx")), point.get("y", point.get("cy"))
    elif isinstance(point, (list, tuple)) and len(point) >= 2:
        x, y = point[0], point[1]
    else:
        return None
    try:
        return float(x), float(y)
    except (TypeError, ValueError):
        return None


def _point_color(point: Any) -> str:
    if isinstance(point, dict):
        color = point.get("color", point.get("label"))
    elif isinstance(point, (list, tuple)) and len(point) >= 3:
        color = point[2]
    else:
        color = None
    return normalize_color(color)


def assign_points_to_cells(
    points: Iterable[Any],
    cells: Iterable[Any],
    min_ratio: float = DEFAULT_MIN_ASSIGN_RATIO,
) -> Dict[str, Any]:
    """把 AI 检出的点分配到人工标注的细胞多边形内。

    points: [{'x':..,'y':..,'color':'red'|0}, ...]
    cells:  [{'key':'c1','coords':[[x,y],...]}, ...]

    落入率低于 min_ratio 视为坐标空间不一致，failed=True，调用方不得当成阴性。
    """
    result: Dict[str, Any] = {
        "failed": False,
        "reason": None,
        "cells": {},
        "total_points": 0,
        "assigned_points": 0,
        "unassigned_points": 0,
        "assigned_ratio": None,
    }

    point_list = list(points or [])
    result["total_points"] = len(point_list)
    if not point_list:
        result["reason"] = "no_points"
        return result

    cell_list = list(cells or [])
    if not cell_list:
        result["failed"] = True
        result["reason"] = "no_cells"
        return result

    try:
        from shapely.geometry import Point, Polygon
        from shapely.prepared import prep
    except ImportError:  # pragma: no cover - 依赖存在时不会走到
        result["failed"] = True
        result["reason"] = "shapely_missing"
        return result

    prepared = []
    for cell in cell_list:
        if isinstance(cell, dict):
            key = cell.get("key") or cell.get("region_id") or cell.get("id")
            coords = cell.get("coords") or cell.get("polygon") or cell.get("points")
        elif isinstance(cell, (list, tuple)) and len(cell) >= 2:
            key, coords = cell[0], cell[1]
        else:
            continue
        if key is None:
            continue
        xy = _normalize_coords(coords)
        if len(xy) < 3:
            continue
        try:
            polygon = Polygon(xy)
        except (TypeError, ValueError):
            continue
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        if polygon.is_empty:
            continue
        prepared.append((key, polygon, prep(polygon), polygon.bounds))

    if not prepared:
        result["failed"] = True
        result["reason"] = "no_cells"
        return result

    buckets: Dict[str, Dict[str, int]] = {
        key: {color: 0 for color in _COLOR_KEYS} for key, _, _, _ in prepared
    }

    assigned = 0
    for point in point_list:
        xy = _point_xy(point)
        if xy is None:
            continue
        x, y = xy
        hit = None
        for key, _polygon, prepared_polygon, bounds in prepared:
            if x < bounds[0] or x > bounds[2] or y < bounds[1] or y > bounds[3]:
                continue
            if prepared_polygon.contains(Point(x, y)):
                hit = key
                break
        if hit is None:
            continue
        buckets[hit][_point_color(point)] += 1
        assigned += 1

    ratio = assigned / len(point_list)
    result["cells"] = buckets
    result["assigned_points"] = assigned
    result["unassigned_points"] = len(point_list) - assigned
    result["assigned_ratio"] = round(ratio, 6)

    if ratio < min_ratio:
        result["failed"] = True
        result["reason"] = "low_assignment"
    return result
