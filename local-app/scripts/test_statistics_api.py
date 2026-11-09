"""P5 统计接口自测：空库校验结构与参数，事务内造数校验数字，最后整体回滚。

用法（容器内）：python /app/scripts/test_statistics_api.py
"""
import sys
from datetime import datetime

sys.path.insert(0, "/app")

import app as A  # noqa: E402
from flask import session as flask_session  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffWorkflowCaseTable,
    QptiffAnnotationSnapshot,
    QptiffCaseRegionStat,
)


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        raise SystemExit(1)


client = A.app.test_client()


def login(username, role):
    with client.session_transaction() as sess:
        sess["qptiff_username"] = username
        sess["qptiff_role"] = role


# ---------------------------------------------------------------- 空库结构
resp = client.get("/api/qptiff_statistics/summary")
check("未登录 401", resp.status_code == 401, resp.status_code)

login("admin01", "admin")

resp = client.get("/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-07&granularity=day")
check("默认查询 200", resp.status_code == 200, resp.get_json())
body = resp.get_json()
check(
    "返回三块结构",
    set(["range", "scope", "buckets", "totals", "probes", "signals"]) <= set(body),
    list(body),
)
check("空库命中病例 0", body["scope"]["case_count"] == 0, body["scope"])
check("日粒度 7 个桶", body["range"]["bucket_count"] == 7, body["range"])
check(
    "空桶也补齐且全 0",
    len(body["buckets"]) == 7 and all(b["submitted"] == 0 for b in body["buckets"]),
    body["buckets"][:2],
)
check(
    "totals 四时点齐全",
    set(body["totals"]) == {"submitted", "detected", "report_submitted", "review_archived"},
    body["totals"],
)
check("空库信号全 0", body["signals"]["total"] == 0, body["signals"])

resp = client.get("/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-30&granularity=week")
week = resp.get_json()
check("周粒度桶数 6", week["range"]["bucket_count"] == 6, week["range"])
check("周桶 label 为 W 号", week["buckets"][0]["label"].startswith("W"), week["buckets"][0])

resp = client.get("/api/qptiff_statistics/summary?start=2026-01-01&end=2026-12-31&granularity=month")
check("月粒度 12 桶", resp.get_json()["range"]["bucket_count"] == 12, resp.get_json()["range"])

resp = client.get("/api/qptiff_statistics/summary?granularity=bad")
check("非法粒度 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_statistics/summary?signal_color=purple")
check("非法颜色 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_statistics/summary?start=2026-11-10&end=2026-11-01")
check("起止倒置 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_statistics/summary?start=2020-01-01&end=2026-12-31&granularity=day")
check("桶数超限 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_statistics/summary")
check("缺省时段为近 30 天", resp.get_json()["range"]["defaulted"] is True, resp.get_json()["range"])

login("doctor01", "doctor")
resp = client.get("/api/qptiff_statistics/summary")
check("医生查询 200（仅本人病例）", resp.status_code == 200, resp.get_json())
check("医生查询范围标注角色", resp.get_json()["scope"]["role"] == "doctor", resp.get_json()["scope"])
login("admin01", "admin")

# ---------------------------------------------------------------- 导出（空库）
stub_audits = []
original_write = A._write_audit


def stub_write(*args, **kwargs):
    stub_audits.append((args, kwargs))
    return None


A._write_audit = stub_write
try:
    for fmt, head in (("csv", b"\xef\xbb\xbf"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
        resp = client.get(
            "/api/qptiff_statistics/export?format={}&start=2026-11-01&end=2026-11-07".format(fmt)
        )
        check("导出 {} 200".format(fmt), resp.status_code == 200, resp.get_json())
        check("导出 {} 字节头".format(fmt), resp.data.startswith(head), resp.data[:8])
        check("导出 {} 体积".format(fmt), len(resp.data) > 200, len(resp.data))
    check("导出写审计 3 条", len(stub_audits) == 3, len(stub_audits))
    check(
        "审计目标类型 statistics",
        stub_audits[0][1].get("target_type") == "statistics",
        stub_audits[0][1],
    )
    resp = client.get("/api/qptiff_statistics/export?format=doc")
    check("非法格式 400", resp.status_code == 400, resp.get_json())
finally:
    A._write_audit = original_write

# ---------------------------------------------------------------- 事务内造数
with A.app.test_request_context(
    "/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-07&granularity=day"
):
    flask_session["qptiff_username"] = "admin01"
    flask_session["qptiff_role"] = "admin"

    seeded = []

    def add_case(probe_name, probe_type, submitted, detected=None,
                 report=None, archived=None):
        row = QptiffWorkflowCaseTable(
            submitter_username="submit01",
            assigned_doctor_username="doctor01",
            assigned_reviewer_username="review01",
            pathology_no="P2026{:03d}".format(len(seeded) + 1),
            probe_name=probe_name,
            probe_type=probe_type,
            qptiff_name="a.qptiff",
            qptiff_md5="0" * 32,
            status="reviewed",
            submitted_at=submitted,
            detected_at=detected,
            report_submitted_at=report,
            review_archived_at=archived,
        )
        db.session.add(row)
        db.session.flush()
        seeded.append(row)
        return row

    def add_snapshot(case_id, version, red, green, yellow, cells=1):
        db.session.add(QptiffAnnotationSnapshot(
            case_id=case_id, version=version, state_hash="h", state_json="{}",
            region_count=1, cell_count=cells, signal_count=red + green + yellow,
            created_by="doctor01", created_at=datetime(2026, 11, 2, 3, 0, 0),
        ))
        db.session.add(QptiffCaseRegionStat(
            case_id=case_id, snapshot_version=version, region_id="r1",
            cell_count=cells, signal_red=red, signal_green=green,
            signal_yellow=yellow, signal_abnormal=0,
            created_at=datetime(2026, 11, 2, 3, 0, 0),
        ))
        db.session.flush()

    try:
        c1 = add_case("BCR/ABL", "融合", datetime(2026, 11, 1, 2, 0),
                      datetime(2026, 11, 2, 2, 0), datetime(2026, 11, 3, 2, 0),
                      datetime(2026, 11, 4, 2, 0))
        c2 = add_case("BCR/ABL", "融合", datetime(2026, 11, 1, 3, 0))
        add_case("ALK", "断裂", datetime(2026, 11, 5, 2, 0))

        # C1 两个版本：只有最新版本 v2 参与统计（v1 的 100 个红点不得计入）
        add_snapshot(c1.case_id, 1, 100, 0, 0)
        add_snapshot(c1.case_id, 2, 3, 1, 0)
        add_snapshot(c2.case_id, 1, 2, 0, 0)

        data = A._statistics_collect()

        check("命中病例 3", data["scope"]["case_count"] == 3, data["scope"])
        by_key = {b["key"]: b for b in data["buckets"]}
        check("送检 11-01 = 2", by_key["2026-11-01"]["submitted"] == 2, by_key["2026-11-01"])
        check("送检 11-05 = 1", by_key["2026-11-05"]["submitted"] == 1, by_key["2026-11-05"])
        check("检测 11-02 = 1", by_key["2026-11-02"]["detected"] == 1, by_key["2026-11-02"])
        check("报告 11-03 = 1", by_key["2026-11-03"]["report_submitted"] == 1, by_key["2026-11-03"])
        check("归档 11-04 = 1", by_key["2026-11-04"]["review_archived"] == 1, by_key["2026-11-04"])
        check(
            "totals 加总正确",
            data["totals"] == {"submitted": 3, "detected": 1,
                               "report_submitted": 1, "review_archived": 1},
            data["totals"],
        )

        names = {item["name"]: item["count"] for item in data["probes"]["by_name"]}
        types = {item["name"]: item["count"] for item in data["probes"]["by_type"]}
        check("探针名称分布", names == {"BCR/ABL": 2, "ALK": 1}, names)
        check("探针类型分布", types == {"融合": 2, "断裂": 1}, types)
        check(
            "探针占比",
            abs(data["probes"]["by_name"][0]["ratio"] - 0.6667) < 1e-3,
            data["probes"]["by_name"][0],
        )

        check("信号取最新版本 red=5", data["signals"]["red"] == 5, data["signals"])
        check("信号 green=1", data["signals"]["green"] == 1, data["signals"])
        check("信号合计 6", data["signals"]["total"] == 6, data["signals"])
        check("已标注病例 2", data["signals"]["cases_with_annotation"] == 2, data["signals"])
        check("未标注病例 1", data["signals"]["cases_without_annotation"] == 1, data["signals"])
        check(
            "红占比 0.8333",
            abs(data["signals"]["ratio"]["red"] - 0.8333) < 1e-3,
            data["signals"]["ratio"],
        )

        headers, rows = A._statistics_export_rows(data)
        check("导出长表 5 列", len(headers) == 5, headers)
        check(
            "导出含时段量与信号行",
            any(r[0] == "时段量" for r in rows) and any(r[0] == "信号分布" for r in rows),
            len(rows),
        )
        check("导出命中病例行", any(r[2] == "命中病例" and r[3] == 3 for r in rows), "")
    finally:
        db.session.rollback()

print("全部通过（造数已回滚）")
