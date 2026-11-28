"""标注审计与区域统计的纯逻辑实现。

本模块不依赖 Flask / SQLAlchemy，只负责：

1. 解析 ``viewer_state`` 的 6 个字段（areaLabels / drawLabels / areaFeatures /
   drawFeatures / cellSummaryAdjustments / cellSummaryBaselinesByRegion）；
2. 生成可用于幂等判断的内容哈希（剔除 timestamp、选中态等易变字段）；
3. 计算两次标注状态之间的差异（区域 / 细胞 / 信号 / 人工计数调整）；
4. 生成区域级物化统计（细胞数、红绿黄信号数、无信号细胞数）。

设计约束（见 docx/审计与查询统计方案-待审核.md）：

- 细胞 ``id`` 是 OpenLayers 运行时 uid，刷新页面即重置，不能作为稳定标识；
  因此按「所属区域 + 轮廓中心点」生成稳定键，辅以同标签配对识别位移；
- 细胞计数取标签里的「共 N 个细胞」（一张轮廓可代表多个同型细胞），
  与前端 PDF 导出的统计口径保持一致，不能简单按 feature 条数计数；
- 首次保存只产出区域级记录 + 汇总记录，避免 1000 个细胞一次性写出
  1000+ 条审计；后续保存才逐细胞 / 逐信号记录增删改。
"""

import copy
import hashlib
import json
import re

import probe_rules

SIGNAL_KEYS = ("red", "green", "yellow")

SIGNAL_CN = {"red": "红", "green": "绿", "yellow": "黄"}

# 未归属区域的 bucket，与前端 regionId 默认值 -1 保持一致
UNASSIGNED_REGION = "-1"

_FIELD_NAME = {
    "red": "红点",
    "green": "绿点",
    "yellow": "黄点",
}

_CELL_COUNT_RE = re.compile(r"共\s*(\d+|[一二两三四五六七八九十]+)\s*个细胞")
_SIGNAL_RES = {
    "red": re.compile(r"(\d+)\s*红"),
    "green": re.compile(r"(\d+)\s*绿"),
    "yellow": re.compile(r"(\d+)\s*黄"),
}

_CN_DIGITS = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

# 审计 before/after 里保留原始坐标的上限（字符数），超出只留哈希与包围盒
GEOMETRY_INLINE_LIMIT = 3000


def _cn_to_int(token):
    text = (token or "").strip()
    if not text:
        return 0
    if text.isdigit():
        return int(text)
    text = text.replace("两", "二")
    if text == "十":
        return 10
    if "十" in text:
        tens_part, _, ones_part = text.partition("十")
        tens = _CN_DIGITS.get(tens_part, 1) if tens_part else 1
        ones = _CN_DIGITS.get(ones_part, 0) if ones_part else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text, 0)


def parse_label(label_name):
    """解析细胞 / 信号标签文本。

    返回 ``{is_cell, cell_count, red, green, yellow}``：
    - 含「共 N 个细胞」→ 细胞标签，cell_count = N（缺省 1）
    - 不含「共」但有红/绿/黄计数 → 纯信号点标签，cell_count = 0
    """
    name = str(label_name or "")
    result = {"is_cell": False, "cell_count": 0, "red": 0, "green": 0, "yellow": 0}
    for key in SIGNAL_KEYS:
        match = _SIGNAL_RES[key].search(name)
        if match:
            result[key] = int(match.group(1)) or 0

    if "共" in name:
        match = _CELL_COUNT_RE.search(name)
        count = _cn_to_int(match.group(1)) if match else 0
        result["is_cell"] = True
        result["cell_count"] = max(1, count)
        return result

    if any(result[key] for key in SIGNAL_KEYS):
        # 纯荧光点标注，不对应细胞
        result["cell_count"] = 0
        return result

    # 标签缺失或为默认文案：按单个细胞计入，避免细胞数漏统计
    result["is_cell"] = True
    result["cell_count"] = 1
    return result


def iter_points(geometry):
    """从任意层级坐标结构中取出所有 [x, y] 点。"""
    if not isinstance(geometry, (list, tuple)):
        return
    if len(geometry) == 2 and all(isinstance(value, (int, float)) for value in geometry):
        yield float(geometry[0]), float(geometry[1])
        return
    for item in geometry:
        for point in iter_points(item):
            yield point


def feature_center(geometry):
    """轮廓包围盒中心点，保留 1 位小数作为细胞稳定键。"""
    points = list(iter_points(geometry))
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return [round((min(xs) + max(xs)) / 2.0, 1), round((min(ys) + max(ys)) / 2.0, 1)]


def feature_extent(geometry):
    points = list(iter_points(geometry))
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]


def geometry_digest(geometry, props=None):
    """几何 + 关键属性的哈希，用于判断「轮廓是否被改动」。"""
    payload = {"geometry": geometry, "props": props or {}}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_props(props):
    cleaned = {}
    for key, value in (props or {}).items():
        if key in ("isSelected", "isHovered", "submitted"):
            continue
        cleaned[key] = value
    return cleaned


def normalize_state(state):
    """剔除易变字段，返回可用于内容哈希的副本。

    ``timestamp`` 每次保存都会变；``isSelected`` / ``isHovered`` 只是交互态。
    不剔除的话「连续保存两次相同状态」永远判定为变更，幂等要求无法满足。
    """
    if not isinstance(state, dict):
        return {}
    list_keys = ("areaLabels", "drawLabels", "areaFeatures", "drawFeatures")
    dict_keys = ("cellSummaryAdjustments", "cellSummaryBaselinesByRegion")
    normalized = {}
    for key in list_keys + dict_keys:
        value = copy.deepcopy(state.get(key))
        if key in ("areaFeatures", "drawFeatures") and isinstance(value, list):
            for feature in value:
                if isinstance(feature, dict):
                    feature["properties"] = _normalize_props(feature.get("properties"))
        if value is None:
            value = [] if key in list_keys else {}
        normalized[key] = value
    return normalized


def content_hash(state):
    raw = json.dumps(normalize_state(state), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _region_id(value):
    if value is None or value == "":
        return UNASSIGNED_REGION
    return str(value)


def _feature_key(region_id, center, fallback_id, used):
    if center:
        base = "{}#{},{}".format(region_id, center[0], center[1])
    else:
        base = "{}#id:{}".format(region_id, fallback_id)
    key = base
    index = 2
    while key in used:
        key = "{}#{}".format(base, index)
        index += 1
    used.add(key)
    return key


def _empty_region_bucket(name=""):
    return {
        "region_name": name,
        "cell_features": 0,
        "cell_count": 0,
        "signal_red": 0,
        "signal_green": 0,
        "signal_yellow": 0,
        "signal_points": 0,
        "signal_abnormal": 0,
        # 细胞颜色组合分布 {"2,1,0": 细胞数}，判读规则按它在应用层折算出异常细胞数
        "cell_pattern_stats": {},
    }


def collect(state):
    """把 viewer_state 拆成区域 / 细胞 / 信号 / 调整 四组结构化数据。"""
    state = state if isinstance(state, dict) else {}
    area_features = state.get("areaFeatures") or []
    draw_features = state.get("drawFeatures") or []
    draw_labels = state.get("drawLabels") or []
    adjustments = state.get("cellSummaryAdjustments") or {}

    label_by_id = {}
    for label in draw_labels:
        if isinstance(label, dict) and label.get("id") is not None:
            label_by_id[str(label.get("id"))] = label

    regions = {}
    for feature in area_features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        region_id = _region_id(feature.get("id"))
        regions[region_id] = {
            "region_id": region_id,
            "name": str(props.get("label") or ""),
            "digest": geometry_digest(feature.get("geometry"), _normalize_props(props)),
            "center": feature_center(feature.get("geometry")),
            "extent": feature_extent(feature.get("geometry")),
            "point_count": len(list(iter_points(feature.get("geometry")))),
            "geometry": feature.get("geometry"),
        }

    cells = {}
    signals = {}
    by_region = {}
    for region_id, region in regions.items():
        by_region[region_id] = _empty_region_bucket(region["name"])
    used_cell_keys = set()
    used_signal_keys = set()

    for feature in draw_features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        feature_id = feature.get("id")
        label = label_by_id.get(str(feature_id)) or {}
        label_name = str(props.get("label") or label.get("labelName") or "")
        parsed = parse_label(label_name)
        region_id = _region_id(
            props.get("regionId", label.get("regionId", UNASSIGNED_REGION))
        )
        if region_id not in by_region:
            by_region[region_id] = _empty_region_bucket("")
        region_stats = by_region[region_id]

        center = feature_center(feature.get("geometry"))
        is_cell = parsed["is_cell"]
        target = cells if is_cell else signals
        used = used_cell_keys if is_cell else used_signal_keys
        key = _feature_key(region_id, center, feature_id, used)
        item = {
            "key": key,
            "feature_id": str(feature_id) if feature_id is not None else "",
            "region_id": region_id,
            "label": label_name,
            "cell_count": parsed["cell_count"],
            "red": parsed["red"],
            "green": parsed["green"],
            "yellow": parsed["yellow"],
            "center": center,
            "extent": feature_extent(feature.get("geometry")),
            "point_count": len(list(iter_points(feature.get("geometry")))),
            "digest": geometry_digest(
                feature.get("geometry"),
                {"label": label_name, "regionId": region_id},
            ),
            "geometry": feature.get("geometry"),
        }
        target[key] = item

        for signal in SIGNAL_KEYS:
            region_stats["signal_" + signal] += parsed[signal]
        if is_cell:
            region_stats["cell_features"] += 1
            region_stats["cell_count"] += parsed["cell_count"]
            # 按标签里的「共 N 个细胞」加权，一个轮廓可能代表多个同型细胞
            pattern_key = "{},{},{}".format(parsed["red"], parsed["green"], parsed["yellow"])
            patterns = region_stats["cell_pattern_stats"]
            patterns[pattern_key] = patterns.get(pattern_key, 0) + parsed["cell_count"]
            if not any(parsed[signal] for signal in SIGNAL_KEYS):
                region_stats["signal_abnormal"] += parsed["cell_count"]
        else:
            region_stats["signal_points"] += 1

    cell_signals = {signal: sum(item[signal] for item in cells.values()) for signal in SIGNAL_KEYS}
    point_signals = {signal: sum(item[signal] for item in signals.values()) for signal in SIGNAL_KEYS}

    totals = {
        "region_count": len(regions),
        "cell_feature_count": len(cells),
        "cell_count": sum(item["cell_count"] for item in cells.values()),
        "signal_point_count": len(signals),
        "signal_red": cell_signals["red"] + point_signals["red"],
        "signal_green": cell_signals["green"] + point_signals["green"],
        "signal_yellow": cell_signals["yellow"] + point_signals["yellow"],
        "signal_abnormal": sum(bucket["signal_abnormal"] for bucket in by_region.values()),
        "summary_adjustment_count": len(adjustments) if isinstance(adjustments, dict) else 0,
    }

    return {
        "regions": regions,
        "cells": cells,
        "signals": signals,
        "by_region": by_region,
        "adjustments": adjustments if isinstance(adjustments, dict) else {},
        "totals": totals,
    }


def _signal_text(item):
    parts = []
    for key in SIGNAL_KEYS:
        if item.get(key):
            parts.append("{}{}".format(item[key], SIGNAL_CN[key]))
    return "".join(parts) or "无信号"


def _item_payload(item, geometry_limit=GEOMETRY_INLINE_LIMIT):
    """审计前后值：坐标过大时降级为包围盒 + 哈希，避免单条记录撑爆表。"""
    if item is None:
        return None
    payload = {
        "region_id": item.get("region_id"),
        "label": item.get("label"),
        "cell_count": item.get("cell_count"),
        "red": item.get("red"),
        "green": item.get("green"),
        "yellow": item.get("yellow"),
        "center": item.get("center"),
        "extent": item.get("extent"),
        "point_count": item.get("point_count"),
        "geometry_sha256": item.get("digest"),
    }
    geometry = item.get("geometry")
    if geometry is not None:
        raw = json.dumps(geometry, ensure_ascii=False, separators=(",", ":"))
        if len(raw) <= geometry_limit:
            payload["geometry"] = geometry
        else:
            payload["geometry_omitted"] = True
    if item.get("name") is not None:
        payload["region_name"] = item.get("name")
    return payload


def _region_payload(item):
    if item is None:
        return None
    return {
        "region_id": item.get("region_id"),
        "region_name": item.get("name"),
        "center": item.get("center"),
        "extent": item.get("extent"),
        "point_count": item.get("point_count"),
        "geometry_sha256": item.get("digest"),
    }


def _bucket_payload(bucket, region_name=None):
    payload = dict(bucket or {})
    if region_name:
        payload["region_name"] = region_name
    return payload


def _item_changed(before, after):
    keys = ("label", "region_id", "cell_count", "red", "green", "yellow", "digest")
    return any(before.get(key) != after.get(key) for key in keys)


def _diff_items(kind, before_items, after_items):
    changes = []
    common = set(before_items) & set(after_items)
    for key in sorted(common):
        before = before_items[key]
        after = after_items[key]
        if not _item_changed(before, after):
            continue
        before_text = _signal_text(before)
        after_text = _signal_text(after)
        detail = "{} -> {}".format(before_text, after_text) if before_text != after_text else after_text
        changes.append({
            "kind": kind,
            "action": "modify",
            "target_id": key,
            "before": _item_payload(before),
            "after": _item_payload(after),
            "summary": "修改{} {}（{}）".format(
                "细胞" if kind == "cell" else "信号", key, detail
            ),
        })

    left_before = [before_items[key] for key in sorted(set(before_items) - set(after_items))]
    left_after = [after_items[key] for key in sorted(set(after_items) - set(before_items))]

    # 键里带中心点：细胞被拖动 / 重绘后键会变，这里按「同区域 + 同标签」配对，
    # 配对成功视为修改，配对不上才是真正的删除 / 新增。
    buckets = {}
    for item in left_before:
        buckets.setdefault((item["region_id"], item["label"]), {"before": [], "after": []})["before"].append(item)
    for item in left_after:
        buckets.setdefault((item["region_id"], item["label"]), {"before": [], "after": []})["after"].append(item)

    for (_, _), bucket in sorted(buckets.items()):
        olds = bucket["before"]
        news = bucket["after"]
        paired = min(len(olds), len(news))
        for index in range(paired):
            before = olds[index]
            after = news[index]
            changes.append({
                "kind": kind,
                "action": "modify",
                "target_id": after["key"],
                "before": _item_payload(before),
                "after": _item_payload(after),
                "summary": "移动/重绘{} {}（{} -> {}）".format(
                    "细胞" if kind == "cell" else "信号",
                    after["key"],
                    _signal_text(before),
                    _signal_text(after),
                ),
            })
        for item in olds[paired:]:
            changes.append({
                "kind": kind,
                "action": "delete",
                "target_id": item["key"],
                "before": _item_payload(item),
                "after": None,
                "summary": "删除{} {}（{}）".format(
                    "细胞" if kind == "cell" else "信号", item["key"], _signal_text(item)
                ),
            })
        for item in news[paired:]:
            changes.append({
                "kind": kind,
                "action": "add",
                "target_id": item["key"],
                "before": None,
                "after": _item_payload(item),
                "summary": "新增{} {}（{}）".format(
                    "细胞" if kind == "cell" else "信号", item["key"], _signal_text(item)
                ),
            })
    return changes


def _diff_regions(before_regions, after_regions):
    changes = []
    for region_id in sorted(set(before_regions) | set(after_regions)):
        before = before_regions.get(region_id)
        after = after_regions.get(region_id)
        if before and after:
            if before["name"] != after["name"] or before["digest"] != after["digest"]:
                changes.append({
                    "kind": "region",
                    "action": "modify",
                    "target_id": region_id,
                    "before": _region_payload(before),
                    "after": _region_payload(after),
                    "summary": "修改区域 {}{}".format(
                        region_id,
                        "（{} -> {}）".format(before["name"], after["name"])
                        if before["name"] != after["name"]
                        else "（轮廓变更）",
                    ),
                })
        elif after:
            changes.append({
                "kind": "region",
                "action": "add",
                "target_id": region_id,
                "before": None,
                "after": _region_payload(after),
                "summary": "新增区域 {}{}".format(
                    region_id, "（{}）".format(after["name"]) if after["name"] else ""
                ),
            })
        else:
            changes.append({
                "kind": "region",
                "action": "delete",
                "target_id": region_id,
                "before": _region_payload(before),
                "after": None,
                "summary": "删除区域 {}{}".format(
                    region_id, "（{}）".format(before["name"]) if before["name"] else ""
                ),
            })
    return changes


def _diff_adjustments(before, after):
    changes = []
    before = before or {}
    after = after or {}
    for key in sorted(set(before) | set(after)):
        old = before.get(key)
        new = after.get(key)
        if old == new:
            continue
        action = "add" if old is None else ("delete" if new is None else "modify")
        changes.append({
            "kind": "summary",
            "action": action,
            "target_id": str(key)[:128],
            "before": old,
            "after": new,
            "summary": "人工计数调整 {}：{} -> {}".format(
                key, json.dumps(old, ensure_ascii=False) if old is not None else "空",
                json.dumps(new, ensure_ascii=False) if new is not None else "空",
            )[:500],
        })
    return changes


def _initial_changes(collected):
    """首次保存：只出区域级记录 + 汇总，不逐细胞逐信号落审计。"""
    changes = []
    for region_id in sorted(collected["regions"]):
        region = collected["regions"][region_id]
        bucket = collected["by_region"].get(region_id) or _empty_region_bucket(region["name"])
        changes.append({
            "kind": "region",
            "action": "add",
            "target_id": region_id,
            "before": None,
            "after": _region_payload(region),
            "summary": "首次保存基线：区域 {}{}，细胞 {}，红 {} / 绿 {} / 黄 {}".format(
                region_id,
                "（{}）".format(region["name"]) if region["name"] else "",
                bucket["cell_count"],
                bucket["signal_red"],
                bucket["signal_green"],
                bucket["signal_yellow"],
            ),
        })
    unassigned = collected["by_region"].get(UNASSIGNED_REGION)
    if unassigned and UNASSIGNED_REGION not in collected["regions"]:
        changes.append({
            "kind": "region",
            "action": "add",
            "target_id": UNASSIGNED_REGION,
            "before": None,
            "after": _bucket_payload(unassigned, "未归属区域"),
            "summary": "首次保存基线：未归属区域，细胞 {}，红 {} / 绿 {} / 黄 {}".format(
                unassigned["cell_count"],
                unassigned["signal_red"],
                unassigned["signal_green"],
                unassigned["signal_yellow"],
            ),
        })
    return changes


def build_changes(previous, current):
    """生成一次保存需要落审计的变更列表。

    ``previous`` 为 None 表示该病例首次保存（或首次纳入审计），
    此时只产出区域级 + 汇总记录。
    """
    if previous is None:
        changes = _initial_changes(current)
        changes.append({
            "kind": "annotation",
            "action": "init",
            "target_id": None,
            "before": None,
            "after": {
                "totals": current["totals"],
                "regions": {
                    region_id: _bucket_payload(bucket, (current["regions"].get(region_id) or {}).get("name"))
                    for region_id, bucket in current["by_region"].items()
                },
            },
            "summary": "首次保存标注基线：区域 {}，细胞 {}，信号点 {}，红 {} / 绿 {} / 黄 {}".format(
                current["totals"]["region_count"],
                current["totals"]["cell_count"],
                current["totals"]["signal_point_count"],
                current["totals"]["signal_red"],
                current["totals"]["signal_green"],
                current["totals"]["signal_yellow"],
            ),
        })
        return changes

    changes = []
    changes.extend(_diff_regions(previous["regions"], current["regions"]))
    changes.extend(_diff_items("cell", previous["cells"], current["cells"]))
    changes.extend(_diff_items("signal", previous["signals"], current["signals"]))
    changes.extend(_diff_adjustments(previous["adjustments"], current["adjustments"]))

    counters = {"add": 0, "delete": 0, "modify": 0, "summary": 0}
    for change in changes:
        if change["kind"] == "summary":
            counters["summary"] += 1
        else:
            counters[change["action"]] = counters.get(change["action"], 0) + 1

    changes.append({
        "kind": "annotation",
        "action": "save" if changes else "noop",
        "target_id": None,
        "before": {"totals": previous["totals"]},
        "after": {"totals": current["totals"]},
        "summary": "标注保存：区域 {}，细胞 {}，信号点 {}；本次新增 {}、删除 {}、修改 {}、计数调整 {}".format(
            current["totals"]["region_count"],
            current["totals"]["cell_count"],
            current["totals"]["signal_point_count"],
            counters["add"],
            counters["delete"],
            counters["modify"],
            counters["summary"],
        ),
    })
    return changes


def region_stat_rows(collected, case_id, version, rule=None):
    """生成 qptiff_case_region_stat 的待插入行。

    表里只有 region_id（OpenLayers 区域 uid），没有区域名称列；
    区域名称保留在快照 JSON 与区域级审计记录里，避免为此改表。

    rule 是当前生效的探针规则，可为 None。规则不可用时
    abnormal_cell_count / rule_version 写 None（库里的 NULL），不写 0——
    「未判定」与「0 个异常细胞」在统计口径上必须能区分开。
    """
    rows = []
    for region_id in sorted(collected["by_region"]):
        bucket = collected["by_region"][region_id]
        patterns = bucket.get("cell_pattern_stats") or {}
        judged = probe_rules.aggregate_region(patterns, rule, bucket["cell_count"])
        rows.append({
            "case_id": case_id,
            "snapshot_version": version,
            "region_id": region_id[:64],
            "cell_count": bucket["cell_count"],
            "signal_red": bucket["signal_red"],
            "signal_green": bucket["signal_green"],
            "signal_yellow": bucket["signal_yellow"],
            "signal_abnormal": bucket["signal_abnormal"],
            "cell_pattern_stats": (
                json.dumps(patterns, ensure_ascii=False, sort_keys=True) if patterns else None
            ),
            "abnormal_cell_count": judged["abnormal_cells"],
            "rule_version": judged["rule_version"],
        })
    return rows
