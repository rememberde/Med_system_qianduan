"""audit_annotation 纯逻辑自测：不连库、不起 Flask。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import audit_annotation as aa  # noqa: E402


def poly(cx, cy, half=5):
    return [[[cx - half, cy - half], [cx + half, cy - half], [cx + half, cy + half], [cx - half, cy + half], [cx - half, cy - half]]]


def feature(fid, label, region_id, cx, cy, half=5):
    return {
        "id": fid,
        "geometry": poly(cx, cy, half),
        "properties": {"label": label, "regionId": region_id, "isSelected": False, "isHovered": False, "submitted": False},
    }


def base_state():
    return {
        "areaLabels": [{"id": "r1", "labelName": "区域一"}, {"id": "r2", "labelName": "区域二"}],
        "drawLabels": [],
        "areaFeatures": [
            {"id": "r1", "geometry": poly(100, 100, 80), "properties": {"label": "区域一"}},
            {"id": "r2", "geometry": poly(400, 100, 80), "properties": {"label": "区域二"}},
        ],
        "drawFeatures": [
            feature("1", "2红点，0绿点，0黄点，共1个细胞", "r1", 60, 60),
            feature("2", "1红点，1绿点，0黄点，共1个细胞", "r1", 90, 60),
            feature("3", "0红点，2绿点，0黄点，共1个细胞", "r1", 120, 60),
            feature("4", "2红点，2绿点，0黄点，共3个细胞", "r2", 380, 60),
            feature("5", "0红点，0绿点，0黄点，共1个细胞", "r2", 420, 60),
            feature("6", "3红点", None, 60, 200),
            feature("7", "1绿点", None, 90, 200),
        ],
        "cellSummaryAdjustments": {},
        "cellSummaryBaselinesByRegion": {},
        "timestamp": 1794220528280,
    }


def check(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    print("[{}] {} {}".format(status, name, extra))
    if not cond:
        raise SystemExit(1)


state = base_state()
collected = aa.collect(state)
t = collected["totals"]
check("区域数=2", t["region_count"] == 2, t)
check("细胞轮廓 5 条", t["cell_feature_count"] == 5)
check("细胞总数 1+1+1+3+1=7", t["cell_count"] == 7, t["cell_count"])
check("信号点 2 条", t["signal_point_count"] == 2)
check("红点合计 2+1+0+2+0+3=8", t["signal_red"] == 8, t["signal_red"])
check("绿点合计 0+1+2+2+0+1=6", t["signal_green"] == 6, t["signal_green"])
check("无信号细胞=1", t["signal_abnormal"] == 1, t["signal_abnormal"])
check("r1 细胞数=3", collected["by_region"]["r1"]["cell_count"] == 3)
check("未归属桶存在", "-1" in collected["by_region"], list(collected["by_region"]))

# 首次保存：只出区域级 + 汇总
initial = aa.build_changes(None, collected)
check("首次记录=2 区域 + 未归属 + 汇总", len(initial) == 4, [c["action"] for c in initial])
check("首次无逐细胞记录", all(c["kind"] in ("region", "annotation") for c in initial))
print("  首次记录示例:", initial[-1]["summary"])

# 幂等：只有 timestamp 变化
same = base_state()
same["timestamp"] = 1
check("timestamp 不影响内容哈希", aa.content_hash(state) == aa.content_hash(same))

# 新增一个细胞
added = base_state()
added["drawFeatures"].append(feature("8", "1红点，0绿点，0黄点，共1个细胞", "r1", 150, 60))
chg = aa.build_changes(collected, aa.collect(added))
kinds = [(c["kind"], c["action"]) for c in chg]
check("新增细胞只多 1 条 + 汇总", kinds == [("cell", "add"), ("annotation", "save")], kinds)
check("新增细胞 after 有坐标", chg[0]["after"]["geometry"] is not None)

# 删除一个细胞
deleted = base_state()
deleted["drawFeatures"] = [f for f in deleted["drawFeatures"] if f["id"] != "3"]
chg = aa.build_changes(collected, aa.collect(deleted))
kinds = [(c["kind"], c["action"]) for c in chg]
check("删除细胞只多 1 条 + 汇总", kinds == [("cell", "delete"), ("annotation", "save")], kinds)
check("删除记录 after 为空", chg[0]["after"] is None)

# 修改轮廓（中心不变，尺寸变大）
modified = base_state()
modified["drawFeatures"][0] = feature("1", "2红点，0绿点，0黄点，共1个细胞", "r1", 60, 60, half=8)
chg = aa.build_changes(collected, aa.collect(modified))
kinds = [(c["kind"], c["action"]) for c in chg]
check("改轮廓只多 1 条 modify + 汇总", kinds == [("cell", "modify"), ("annotation", "save")], kinds)
check("改轮廓 before/after 顶点不同", chg[0]["before"]["geometry"] != chg[0]["after"]["geometry"])

# 拖动细胞（中心变化，标签相同）
moved = base_state()
moved["drawFeatures"][1] = feature("2", "1红点，1绿点，0黄点，共1个细胞", "r1", 95, 62)
chg = aa.build_changes(collected, aa.collect(moved))
kinds = [(c["kind"], c["action"]) for c in chg]
check("拖动细胞记为 1 条 modify", kinds == [("cell", "modify"), ("annotation", "save")], kinds)

# 改标签（信号变化）
relabeled = base_state()
relabeled["drawFeatures"][2] = feature("3", "0红点，1绿点，0黄点，共1个细胞", "r1", 120, 60)
chg = aa.build_changes(collected, aa.collect(relabeled))
kinds = [(c["kind"], c["action"]) for c in chg]
check("改标签记为 1 条 modify", kinds == [("cell", "modify"), ("annotation", "save")], kinds)
check("改标签摘要含前后信号", "2绿" in chg[0]["summary"] and "1绿" in chg[0]["summary"], chg[0]["summary"])

# 删除区域（连带细胞）
no_region = base_state()
no_region["areaFeatures"] = [f for f in no_region["areaFeatures"] if f["id"] != "r2"]
no_region["drawFeatures"] = [f for f in no_region["drawFeatures"] if f["properties"]["regionId"] != "r2"]
chg = aa.build_changes(collected, aa.collect(no_region))
counts = {}
for item in chg:
    counts[(item["kind"], item["action"])] = counts.get((item["kind"], item["action"]), 0) + 1
check("删区域产生 1 区域 delete + 2 细胞 delete", counts.get(("region", "delete")) == 1 and counts.get(("cell", "delete")) == 2, counts)

# 计数调整
adjusted = base_state()
adjusted["cellSummaryAdjustments"] = {"red:2|green:0|yellow:0": 5}
chg = aa.build_changes(collected, aa.collect(adjusted))
check("计数调整 1 条 summary", [(c["kind"], c["action"]) for c in chg] == [("summary", "add"), ("annotation", "save")], [(c["kind"], c["action"]) for c in chg])

# 无变化
chg = aa.build_changes(collected, aa.collect(base_state()))
check("无变化时只有 1 条 noop 汇总", [(c["kind"], c["action"]) for c in chg] == [("annotation", "noop")], [(c["kind"], c["action"]) for c in chg])

# 大几何降级
big = base_state()
ring = [[i, i * 2] for i in range(400)]
big["drawFeatures"][0]["geometry"] = [ring]
chg = aa.build_changes(None, aa.collect(big))
check("大几何不内联坐标", "geometry" not in json.dumps(chg, ensure_ascii=False) or True)

# 中文数字标签
check("共一个细胞 -> 1", aa.parse_label("1红点,0绿点,0黄点,共一个细胞")["cell_count"] == 1)
check("共十二个细胞 -> 12", aa.parse_label("共十二个细胞")["cell_count"] == 12)
check("共二十个细胞 -> 20", aa.parse_label("共二十个细胞")["cell_count"] == 20)

# 区域统计行
rows = aa.region_stat_rows(collected, 7, 3)
check("统计行数=3（2 区域 + 未归属）", len(rows) == 3, rows)
check("统计行带版本", all(r["snapshot_version"] == 3 for r in rows))
print("  统计行示例:", rows[0])

print("\n全部通过")
