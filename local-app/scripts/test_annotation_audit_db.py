"""P3 库内集成自测：走真实的审计 / 快照 / 统计写入，最后整体回滚，不污染生产库。

用法（容器内）：python /app/scripts/test_annotation_audit_db.py
"""
import os
import sys

sys.path.insert(0, "/app")

import app as A  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffAuditLog,
    QptiffAnnotationSnapshot,
    QptiffCaseRegionStat,
)

CASE_ID = 987654


def poly(cx, cy, half=5):
    return [[[cx - half, cy - half], [cx + half, cy - half], [cx + half, cy + half], [cx - half, cy + half], [cx - half, cy - half]]]


def feature(fid, label, region_id, cx, cy):
    return {
        "id": fid,
        "geometry": poly(cx, cy),
        "properties": {"label": label, "regionId": region_id, "isSelected": False, "isHovered": False, "submitted": False},
    }


def build_state(cells=500, with_extra=False):
    draw = []
    for index in range(cells):
        region = "r1" if index % 2 == 0 else "r2"
        cx = 40 + (index % 25) * 6
        cy = 40 + (index // 25) * 6
        draw.append(feature(str(index + 1), "2红点，0绿点，0黄点，共1个细胞", region, cx, cy))
    if with_extra:
        draw.append(feature("9999", "1红点，1绿点，0黄点，共1个细胞", "r1", 900, 900))
    return {
        "areaLabels": [{"id": "r1", "labelName": "区域一"}, {"id": "r2", "labelName": "区域二"}],
        "drawLabels": [],
        "areaFeatures": [
            {"id": "r1", "geometry": poly(200, 200, 150), "properties": {"label": "区域一"}},
            {"id": "r2", "geometry": poly(500, 200, 150), "properties": {"label": "区域二"}},
        ],
        "drawFeatures": draw,
        "cellSummaryAdjustments": {},
        "cellSummaryBaselinesByRegion": {},
        "timestamp": 1794220528280,
    }


def counts():
    return {
        "audit": QptiffAuditLog.query.filter_by(case_id=CASE_ID).count(),
        "snapshot": QptiffAnnotationSnapshot.query.filter_by(case_id=CASE_ID).count(),
        "region_stat": QptiffCaseRegionStat.query.filter_by(case_id=CASE_ID).count(),
    }


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        raise SystemExit(1)


with A.app.test_request_context("/api/qptiff_workflow/cases/987654/viewer_state", method="POST", headers={"User-Agent": "selftest", "X-Forwarded-For": "127.0.0.1"}):
    before = counts()
    check("测试病例起始无数据", before == {"audit": 0, "snapshot": 0, "region_stat": 0}, before)

    # 1) 首次保存：500 个细胞只应产生「区域级 + 汇总」
    r1 = A._annotation_audit_save(CASE_ID, build_state(), reason="")
    db.session.flush()
    check("首次保存返回 v1", r1["version"] == 1 and not r1["unchanged"], r1)
    first = counts()
    check("首次审计条数=2 区域+1 汇总", first["audit"] == 3, first)
    check("首次快照 1 条", first["snapshot"] == 1)
    check("区域统计 2 行", first["region_stat"] == 2, first["region_stat"])

    rows = QptiffAuditLog.query.filter_by(case_id=CASE_ID).order_by(QptiffAuditLog.audit_id).all()
    check("首次全是区域级/汇总，无 cell 记录", all(r.target_type in ("region", "annotation") for r in rows), [r.target_type for r in rows])
    check("审计含探针字段", "probe_name" in (rows[0].after_json or ""), rows[0].after_json[:80])
    check("审计含操作人", rows[0].operator_username != "", rows[0].operator_username)
    check("审计含软件版本", bool(rows[0].software_version), rows[0].software_version)

    snapshot = QptiffAnnotationSnapshot.query.filter_by(case_id=CASE_ID, version=1).first()
    check("快照细胞数=500", snapshot.cell_count == 500, snapshot.cell_count)
    check("快照信号数=1000", snapshot.signal_count == 1000, snapshot.signal_count)

    # 2) 再存同样的状态（timestamp 不同）：幂等，不写任何审计
    same = build_state()
    same["timestamp"] = 1
    r2 = A._annotation_audit_save(CASE_ID, same, reason="")
    db.session.flush()
    check("内容未变判定 unchanged", r2["unchanged"] is True, r2)
    check("未变时不新增审计", counts()["audit"] == 3, counts())

    # 3) 新增 1 个细胞：只多 1 条 cell add + 1 条汇总
    r3 = A._annotation_audit_save(CASE_ID, build_state(with_extra=True), reason="补充一个细胞")
    db.session.flush()
    after_add = counts()
    check("新增后版本 v2", r3["version"] == 2, r3)
    check("新增只多 2 条审计", after_add["audit"] == 5, after_add)
    rows = QptiffAuditLog.query.filter_by(case_id=CASE_ID, action="add").order_by(QptiffAuditLog.audit_id.desc()).all()
    cell_rows = [r for r in rows if r.target_type == "cell"]
    check("新增细胞记录 1 条", len(cell_rows) == 1, len(cell_rows))
    check("新增记录 after 有区域与坐标", '"region_id": "r1"' in (cell_rows[0].after_json or ""), (cell_rows[0].after_json or "")[:120])
    check("新增记录带原因", cell_rows[0].reason == "补充一个细胞", cell_rows[0].reason)

    # 4) 删除该细胞：1 条 cell delete
    r4 = A._annotation_audit_save(CASE_ID, build_state(), reason="")
    db.session.flush()
    check("删除后版本 v3", r4["version"] == 3, r4)
    check("删除后审计=7", counts()["audit"] == 7, counts())
    delete_row = QptiffAuditLog.query.filter_by(case_id=CASE_ID, action="delete").order_by(QptiffAuditLog.audit_id.desc()).first()
    check("删除记录 after_json 为空", delete_row.after_json is None, delete_row.after_json)

    # 5) 大快照走 gzip
    big = build_state(cells=2000)
    encoded = A._annotation_snapshot_encode(big)
    check("大快照使用 gzip", encoded.startswith(A.ANNOTATION_SNAPSHOT_GZIP_PREFIX), encoded[:8])
    decoded = A._annotation_snapshot_decode(encoded)
    check("gzip 快照可解回", len(decoded["drawFeatures"]) == 2000)

    print("\n写入过程校验通过，开始回滚…")
    db.session.rollback()

with A.app.test_request_context("/api/qptiff_workflow/cases/987654/viewer_state", method="POST"):
    after = counts()
    check("回滚后无残留", after == {"audit": 0, "snapshot": 0, "region_stat": 0}, after)

print("全部通过（未在生产库留下任何数据）")
