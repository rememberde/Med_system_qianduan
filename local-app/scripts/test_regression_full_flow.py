"""P7 全链路回归：送检 -> 检测完成 -> 标注 -> 转交 -> 退回 -> 重提 -> 归档 -> 下载。

只在临时库上跑。脚本会先校验库名，避免误连生产库。

准备（宿主机）：
    CREATE DATABASE cell_p7_regression;
    GRANT ALL ON cell_p7_regression.* TO 'qptiff_app'@'%';   -- 先建表
    docker exec -e DB_NAME=cell_p7_regression -e DB_DBNAME=cell_p7_regression flask-app python -c "import app"
    REVOKE ALL ON cell_p7_regression.* FROM 'qptiff_app'@'%'; -- 再降回表级授权
    ... 逐表 GRANT ...
    ... 建 6 个审计触发器 ...

运行（容器内）：
    docker exec -e DB_NAME=cell_p7_regression -e DB_DBNAME=cell_p7_regression \
        -w /app flask-app python scripts/test_regression_full_flow.py
"""
import json
import os
import sys

TEST_DB = os.environ.get("P7_TEST_DB", "cell_p7_regression")
if TEST_DB == "cell":
    raise SystemExit("拒绝在业务库 cell 上跑回归，请设置 P7_TEST_DB 指向临时库")

os.environ["DB_NAME"] = TEST_DB
os.environ["DB_DBNAME"] = TEST_DB

sys.path.insert(0, "/app")

import app as A  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffWorkflowCaseTable,
    QptiffAuditLog,
    QptiffCaseTimeEvent,
    QptiffReportArchive,
    QptiffCaseRegionStat,
    QptiffAnnotationSnapshot,
)

SUBMITTER = os.environ.get("QPTIFF_SUBMITTER_USERNAME", "qptiff1")
DOCTOR = os.environ.get("QPTIFF_DOCTOR_USERNAME", "qptiff2")
REVIEWER = os.environ.get("QPTIFF_REVIEWER_USERNAME", "qptiff3")
ADMIN = os.environ.get("QPTIFF_ADMIN_USERNAME", "qptiff_admin")
SEED_PASSWORD = os.environ.get("QPTIFF_SEED_PASSWORD", "")

# 1x1 透明 PNG，签名接口只要求 dataUrl 能被 base64 解出来
SIGNATURE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

checks = []


def check(name, cond, extra=""):
    checks.append((name, bool(cond)))
    detail = str(extra)
    if len(detail) > 160:
        detail = detail[:157] + "..."
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, detail))
    if not cond:
        raise SystemExit(1)


client = A.app.test_client()


def login(username, role):
    with client.session_transaction() as sess:
        sess["qptiff_username"] = username
        sess["qptiff_role"] = role


def api(method, path, **kwargs):
    return getattr(client, method)(path, **kwargs)


def audit_actions(case_id):
    rows = (
        QptiffAuditLog.query
        .filter_by(case_id=case_id)
        .order_by(QptiffAuditLog.audit_id.asc())
        .all()
    )
    return rows


# ------------------------------------------------------------------ 0 准备
with A.app.app_context():
    check("临时库连接正确",
          "/" + TEST_DB + "?" in str(db.engine.url), db.engine.url)
    for username, role in ((SUBMITTER, "submitter"), (DOCTOR, "doctor"), (REVIEWER, "reviewer")):
        row = A.QptiffUserTable.query.filter_by(username=username).first()
        if row is None:
            check("种子账号补建 {}".format(username),
                  A._ensure_qptiff_user(username, SEED_PASSWORD, role))
        else:
            check("账号存在 {} ({})".format(username, role), row.role_code == role, row.role_code)
    admin_row = A.QptiffUserTable.query.filter_by(username=ADMIN).first()
    check("管理员账号存在", admin_row is not None, ADMIN)

# ------------------------------------------------------------------ 1 送检
login(SUBMITTER, "submitter")
submit_payload = {
    "qptiff": {"name": "p7_selftest.qptiff", "md5": "b" * 32, "size": 2048},
    "probeName": "P7-HER2",
    "probeType": "荧光原位杂交",
    "probeNormalSignal": "2红2绿",
    "pathologyNo": "P7-SELFTEST-001",
    "patientName": "回归测试",
    "gender": "女",
    "age": "45",
    "sampleId": "P7-SELFTEST-001",
    "assignedDoctorUsername": DOCTOR,
    "signatures": {"submitter": {"dataUrl": SIGNATURE}},
    "medicalPdfFields": {},
}
resp = api("post", "/api/qptiff_workflow/cases", json=submit_payload)
check("送检返回 200", resp.status_code == 200, resp.get_json())
body = resp.get_json()
case_id = (body.get("case") or {}).get("case_id") or body.get("case_id")
check("拿到 case_id", bool(case_id), case_id)
print("    回归病例 case_id =", case_id)

with A.app.app_context():
    case = QptiffWorkflowCaseTable.query.get(case_id)
    check("送检状态 submitted", case.status == "submitted", case.status)
    check("送检时点已记", case.submitted_at is not None, case.submitted_at)
    rows = audit_actions(case_id)
    actions = [r.action for r in rows]
    check("送检审计齐全",
          {"case_create", "case_assign_doctor", "signature_upload"}.issubset(set(actions)), actions)
    check("送检时点审计存在", "time_confirm" in actions, actions)

# ------------------------------------------------------------------ 2 检测完成
login(DOCTOR, "doctor")
resp = api("post", "/api/qptiff_workflow/cases/{}/complete_detection".format(case_id), json={})
check("检测完成 200", resp.status_code == 200, resp.get_json())
first_detect = resp.get_json().get("detected_at")
check("返回检测时间", bool(first_detect), first_detect)

resp = api("post", "/api/qptiff_workflow/cases/{}/complete_detection".format(case_id), json={})
check("重复检测完成幂等", resp.status_code == 200 and resp.get_json().get("detected_at") == first_detect,
      resp.get_json())

with A.app.app_context():
    detect_audits = QptiffAuditLog.query.filter_by(
        case_id=case_id, action="time_confirm", target_id="detect").count()
    check("检测时点只记一条审计", detect_audits == 1, detect_audits)

# ------------------------------------------------------------------ 3 标注保存
annotation = {
    "areaLabels": [],
    "drawLabels": [],
    "areaFeatures": [{
        # 区域的 region_id 取 feature.id，细胞的 regionId 必须与之相同才归入同一区域
        "id": "r1",
        "geometry": [[[10, 10], [40, 10], [40, 40], [10, 40], [10, 10]]],
        "properties": {"label": "肿瘤区域", "regionId": "r1"},
    }],
    "drawFeatures": [{
        "id": "cell-1",
        "geometry": [[[20, 20], [24, 20], [24, 24], [20, 24], [20, 20]]],
        "properties": {"label": "共1个细胞1红", "regionId": "r1"},
    }],
    "cellSummaryAdjustments": {},
    "cellSummaryBaselinesByRegion": {},
    "timestamp": 1,
}
resp = api("post", "/api/qptiff_workflow/cases/{}/viewer_state".format(case_id), json=annotation)
check("标注首次保存 200", resp.status_code == 200, resp.get_json())
first_snapshot = (resp.get_json() or {}).get("snapshot_version")
check("首次保存生成快照 version 1", first_snapshot == 1, resp.get_json())

resp = api("post", "/api/qptiff_workflow/cases/{}/viewer_state".format(case_id), json=annotation)
check("相同内容再存不变更", (resp.get_json() or {}).get("unchanged") is True, resp.get_json())

resp = api("get", "/api/qptiff_workflow/cases/{}/viewer_state".format(case_id))
check("标注可读回", resp.status_code == 200, resp.status_code)
state = resp.get_json().get("state") or resp.get_json().get("payload") or {}
check("读回区域标注", (state.get("areaFeatures") or [{}])[0].get("properties", {}).get("label") == "肿瘤区域",
      state.get("areaFeatures"))

with A.app.app_context():
    snap = QptiffAnnotationSnapshot.query.filter_by(case_id=case_id).count()
    stats_rows = QptiffCaseRegionStat.query.filter_by(case_id=case_id).count()
    check("快照唯一（幂等未重复写）", snap == 1, snap)
    check("区域统计 1 行", stats_rows == 1, stats_rows)
    init_audits = QptiffAuditLog.query.filter_by(
        case_id=case_id, category="annotation", action="init").count()
    check("首次保存只写一条汇总", init_audits == 1, init_audits)

# --------------------------------------------------- 3.2 修改单个细胞
modified = json.loads(json.dumps(annotation))
# 只挪顶点（重绘轮廓），不动标签，方案验收要求「修改 1 个细胞轮廓后审计恰好多 1 条」
modified["drawFeatures"][0]["geometry"] = [[[20, 20], [27, 20], [27, 27], [20, 27], [20, 20]]]
resp = api("post", "/api/qptiff_workflow/cases/{}/viewer_state".format(case_id), json=modified)
check("修改细胞轮廓后保存 200", resp.status_code == 200, resp.get_json())
check("生成 v2 快照", (resp.get_json() or {}).get("snapshot_version") == 2, resp.get_json())
# 1 条细胞明细 + 1 条 annotation/save 汇总（P3 设计：每次保存固定一条汇总）
check("修改轮廓写 1 条明细 + 1 条保存汇总",
      (resp.get_json() or {}).get("audit_records") == 2, resp.get_json())

with A.app.app_context():
    modify_rows = QptiffAuditLog.query.filter_by(
        case_id=case_id, action="modify", target_type="cell").all()
    check("审计动作是修改细胞", len(modify_rows) == 1, len(modify_rows))
    save_rows = QptiffAuditLog.query.filter_by(
        case_id=case_id, category="annotation", action="save").count()
    check("保存汇总恰好一条", save_rows == 1, save_rows)
    if modify_rows:
        before_geo = json.loads(modify_rows[0].before_json or "{}").get("geometry")
        after_geo = json.loads(modify_rows[0].after_json or "{}").get("geometry")
        check("前后值记录了顶点变化", before_geo != after_geo and after_geo is not None,
              (before_geo, after_geo))
    v2_rows = QptiffCaseRegionStat.query.filter_by(
        case_id=case_id, snapshot_version=2).count()
    check("v2 区域统计独立一行", v2_rows == 1, v2_rows)
    snap_after = QptiffAnnotationSnapshot.query.filter_by(case_id=case_id).count()
    check("快照按版本追加（共 2 份）", snap_after == 2, snap_after)

# ------------------------------------------------------------------ 4 转交审核
login(DOCTOR, "doctor")
resp = api("post", "/api/qptiff_workflow/cases/{}/assign_reviewer".format(case_id),
           json={"reviewer_username": REVIEWER})
check("转交审核 200", resp.status_code == 200, resp.get_json())

with A.app.app_context():
    case = QptiffWorkflowCaseTable.query.get(case_id)
    check("状态 assigned_reviewer", case.status == "assigned_reviewer", case.status)
    check("报告提交时点已记", case.report_submitted_at is not None, case.report_submitted_at)
    first_reported = case.report_submitted_at

# ------------------------------------------------------------------ 5 审核退回
login(REVIEWER, "reviewer")
resp = api("post", "/api/qptiff_workflow/workflow_state/signature",
           json={"case_id": case_id, "signature": {"dataUrl": SIGNATURE}})
check("审核人签名上传 200", resp.status_code == 200, resp.get_json())

resp = api("post", "/api/qptiff_workflow/cases/{}/reject_to_doctor".format(case_id),
           json={"reject_reason": "区域标注需补充"})
check("审核退回 200", resp.status_code == 200, resp.get_json())

with A.app.app_context():
    case = QptiffWorkflowCaseTable.query.get(case_id)
    check("状态 rejected_to_doctor", case.status == "rejected_to_doctor", case.status)
    check("退回原因已存", case.reject_reason == "区域标注需补充", case.reject_reason)

# ------------------------------------------------------------------ 6 重新提交
login(DOCTOR, "doctor")
resp = api("post", "/api/qptiff_workflow/cases/{}/assign_reviewer".format(case_id),
           json={"reviewer_username": REVIEWER})
check("重新提交 200", resp.status_code == 200, resp.get_json())

with A.app.app_context():
    case = QptiffWorkflowCaseTable.query.get(case_id)
    check("状态回到 assigned_reviewer", case.status == "assigned_reviewer", case.status)
    check("报告提交时点取首次，不被重提覆盖",
          case.report_submitted_at == first_reported, (case.report_submitted_at, first_reported))
    assign_count = QptiffAuditLog.query.filter_by(case_id=case_id, action="case_assign_reviewer").count()
    check("两次转交各留一条审计", assign_count == 2, assign_count)

# ------------------------------------------------------------------ 7 归档
login(REVIEWER, "reviewer")
resp = api("post", "/api/qptiff_workflow/cases/{}/archive".format(case_id), json={})
check("审核归档 200", resp.status_code == 200, resp.get_json())

with A.app.app_context():
    case = QptiffWorkflowCaseTable.query.get(case_id)
    check("状态 reviewed", case.status == "reviewed", case.status)
    check("归档时点已记", case.review_archived_at is not None, case.review_archived_at)
    archives = (QptiffReportArchive.query.filter_by(case_id=case_id)
                .order_by(QptiffReportArchive.id.desc()).all())
    check("报告归档有登记", len(archives) >= 1, len(archives))
    check("归档登记按生成次数逐条追加（不覆盖）",
          all(a.is_final == 1 for a in archives), [a.is_final for a in archives])

# ------------------------------------------------------------------ 8 报告下载
resp = api("get", "/api/qptiff_workflow/cases/{}/report.pdf?download=1".format(case_id))
check("报告下载 200", resp.status_code == 200, resp.status_code)
check("下载内容为 PDF", resp.data[:4] == b"%PDF", resp.data[:8])
integrity = resp.headers.get("X-Report-Integrity")
check("归档报告完整性校验通过", integrity != "MISMATCH", integrity)

with A.app.app_context():
    import hashlib
    current = QptiffWorkflowCaseTable.query.get(case_id)
    abs_path = A._workflow_report_abs_path(current.case_id)
    with open(abs_path, "rb") as handle:
        file_hash = hashlib.sha256(handle.read()).hexdigest()
    latest = (QptiffReportArchive.query.filter_by(case_id=case_id)
              .order_by(QptiffReportArchive.id.desc()).first())
    check("最新归档哈希与磁盘文件一致",
          latest is not None and latest.pdf_sha256 == file_hash,
          (latest.pdf_sha256 if latest else None, file_hash))

with A.app.app_context():
    download_audits = QptiffAuditLog.query.filter_by(case_id=case_id, action="report_download").count()
    check("下载留审计", download_audits == 1, download_audits)
    mismatch = QptiffAuditLog.query.filter_by(case_id=case_id, action="report_integrity_mismatch").count()
    check("无完整性异常记录", mismatch == 0, mismatch)

# ------------------------------------------------------------------ 9 时间线 / 审计 / 统计
login(ADMIN, "admin")
resp = api("get", "/api/qptiff_workflow/cases/{}/time_events".format(case_id))
check("时间线接口 200", resp.status_code == 200, resp.status_code)
events = (resp.get_json() or {}).get("events") or []
types = {e.get("time_type") for e in events}
check("四个时点齐全", {"submit", "detect", "report_submit", "review_archive"}.issubset(types), types)

with A.app.app_context():
    total_audits = QptiffAuditLog.query.filter_by(case_id=case_id).count()

resp = api("get", "/api/qptiff_audit/logs?case_id={}&page_size=200".format(case_id))
check("审计查询 200", resp.status_code == 200, resp.status_code)
listed = (resp.get_json() or {}).get("total")
check("审计查询条数与库内一致", listed == total_audits, (listed, total_audits))

expect_actions = {
    "case_create", "case_assign_doctor", "signature_upload", "signature_apply_pdf",
    "case_assign_reviewer", "case_reject_to_doctor", "case_archive", "report_download",
    "time_confirm", "init",
}
with A.app.app_context():
    actions = {r.action for r in audit_actions(case_id)}
check("关键动作全部留痕", expect_actions.issubset(actions), sorted(actions))

resp = api("get", "/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-30&granularity=day")
check("统计接口 200", resp.status_code == 200, resp.status_code)
stats_body = resp.get_json()
check("统计命中该病例", (stats_body.get("scope") or {}).get("case_count", 0) >= 1,
      stats_body.get("scope"))
check("探针分布含 P7-HER2",
      any(item.get("name") == "P7-HER2"
          for item in (stats_body.get("probes") or {}).get("by_name", [])),
      (stats_body.get("probes") or {}).get("by_name"))

resp = api("get", "/api/qptiff_workflow/cases/query?probe_name=P7-HER2")
check("病例组合查询 200", resp.status_code == 200, resp.status_code)
check("按探针名命中", (resp.get_json() or {}).get("total", 0) >= 1, resp.get_json())

# ------------------------------------------------------------------ 10 旧接口不退化
resp = api("get", "/api/qptiff_workflow/me")
check("会话接口 200", resp.status_code == 200, resp.get_json())
resp = api("get", "/api/qptiff_workflow/cases")
check("病例列表 200", resp.status_code == 200, resp.status_code)
resp = api("get", "/api/qptiff_workflow/users")
check("用户列表 200", resp.status_code == 200, resp.status_code)

with A.app.app_context():
    final_rows = audit_actions(case_id)
    print("    审计总数 {} 条：".format(len(final_rows)))
    for row in final_rows:
        print("      {:<28} {:<22} {}".format(
            row.action, row.operator_username, (row.change_summary or "")[:56]))

print("=" * 60)
print("回归病例 case_id = {}（清理时按此 id 删文件）".format(case_id))
print("全部 {} 项检查通过".format(len(checks)))
