"""P6 迁移脚本自测：造数据 -> 迁移两遍 -> 断言幂等 -> 整体回滚。

用法（容器内）：python /app/scripts/test_migrate_history.py

全程在同一个事务里 `flush` 不 `commit`，结束 `rollback`，生产库零残留。
审计表有 DELETE 触发器，所以只能靠回滚清理，不能事后删。
"""
import json
import sys
from datetime import datetime

sys.path.insert(0, "/app")

import app as A  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffWorkflowCaseTable,
    QptiffAuditLog,
    QptiffCaseTimeEvent,
)
import migrate_case_history_to_audit as M  # noqa: E402


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        raise SystemExit(1)


def make_case(history, status="reviewed"):
    case = QptiffWorkflowCaseTable(
        submitter_username="doctor01",
        pathology_no="MIG-SELFTEST",
        qptiff_name="selftest.qptiff",
        qptiff_md5="0" * 32,
        status=status,
        history_json=json.dumps(history, ensure_ascii=False),
        created_at=datetime(2026, 10, 31, 0, 0, 0),
        updated_at=datetime(2026, 11, 4, 5, 0, 0),
    )
    db.session.add(case)
    db.session.flush()
    return case


def count_audits(case_id):
    return QptiffAuditLog.query.filter_by(case_id=case_id).count()


# ------------------------------------------------------------------ 时间解析
check("解析 Z 结尾", M.parse_history_time("2026-11-01T01:02:03.456789Z")
      == datetime(2026, 11, 1, 1, 2, 3, 456789))
check("解析 +08:00 折算 UTC", M.parse_history_time("2026-11-01T09:00:00+08:00")
      == datetime(2026, 11, 1, 1, 0, 0))
check("解析空格分隔", M.parse_history_time("2026-11-01 01:02:03")
      == datetime(2026, 11, 1, 1, 2, 3))
check("解析秒级时间戳", M.parse_history_time(1793491200)
      == datetime.fromtimestamp(1793491200, tz=M.timezone.utc).replace(tzinfo=None))
check("无时区按 UTC", M.parse_history_time("2026-11-01T01:00:00")
      == datetime(2026, 11, 1, 1, 0, 0))
check("非法时间返回 None", M.parse_history_time("不是时间") is None)
check("空值返回 None", M.parse_history_time("") is None and M.parse_history_time(None) is None)

# ------------------------------------------------------------------ 首次迁移
history = [
    {"actor": "doctor01", "action": "修改探针名称", "note": "旧探针 -> 新探针",
     "timestamp": "2026-10-31T00:30:00Z"},
    {"actor": "doctor01", "action": "转交审核", "note": "指派审核人员 reviewer01",
     "timestamp": "2026-11-01T01:00:00.123456Z"},
    {"actor": "reviewer01", "action": "审核退回", "note": "区域标注不全",
     "timestamp": "2026-11-02T02:00:00Z"},
    {"actor": "doctor01", "action": "重新提交审核", "note": "转交给审核人员 reviewer01",
     "timestamp": "2026-11-03T03:00:00Z"},
    {"actor": "reviewer01", "action": "审核通过", "note": "已确认归档最终报告",
     "timestamp": "2026-11-04T04:00:00Z"},
    # 整包覆盖写入曾导致完全重复的节点，同 action 同时间只记一条
    {"actor": "reviewer01", "action": "审核通过", "note": "重复条目",
     "timestamp": "2026-11-04T04:00:00Z"},
    {"actor": "reviewer01", "action": "审核通过", "note": "时间坏了",
     "timestamp": "2026-13-99"},
]

with A.app.app_context():
    case = make_case(history)

    stats = M.migrate_one_case(case)
    db.session.flush()

    check("首次迁移写 4 条审计", stats["audit_created"] == 4, stats)
    check("非状态节点忽略 1 条", stats["skipped_other_action"] == 1, stats)
    check("完全重复节点去重 1 条", stats["skipped_duplicate"] == 1, stats)
    check("坏时间跳过 1 条", stats["skipped_bad_time"] == 1, stats)
    check("时点新增 2 条", stats["events_created"] == 2, stats)
    check("时间列回填 2 列", stats["columns_backfilled"] == 2, stats)

    rows = (QptiffAuditLog.query.filter_by(case_id=case.case_id)
            .order_by(QptiffAuditLog.occurred_at.asc()).all())
    check("库内确实 4 条", len(rows) == 4, len(rows))
    check("来源均为 migrated", all(r.source == "migrated" for r in rows),
          [r.source for r in rows])
    check("类别均为 workflow", all(r.category == "workflow" for r in rows),
          [r.category for r in rows])
    check("摘要带 [迁移] 前缀", all(r.change_summary.startswith("[迁移]") for r in rows),
          [r.change_summary for r in rows])
    check("前后值为空（不伪造）", all(r.before_json is None for r in rows),
          [r.before_json for r in rows])
    check("原因写明迁移", all(r.reason == M.MIGRATION_REASON for r in rows),
          [r.reason for r in rows])
    check("occurred_at 用历史时间",
          [r.occurred_at for r in rows] == [
              datetime(2026, 11, 1, 1, 0, 0, 123456),
              datetime(2026, 11, 2, 2, 0, 0),
              datetime(2026, 11, 3, 3, 0, 0),
              datetime(2026, 11, 4, 4, 0, 0),
          ], [r.occurred_at for r in rows])
    check("动作映射正确",
          [r.action for r in rows] == [
              "case_assign_reviewer", "case_reject_to_doctor",
              "case_assign_reviewer", "case_archive",
          ], [r.action for r in rows])
    check("操作人取自历史",
          [r.operator_username for r in rows] == ["doctor01", "reviewer01", "doctor01", "reviewer01"],
          [r.operator_username for r in rows])
    check("recorded_at 晚于 occurred_at",
          all(r.recorded_at >= r.occurred_at for r in rows), [r.recorded_at for r in rows])
    check("after 含来源说明",
          all(json.loads(r.after_json)["migrated_from"] == "history_json" for r in rows))
    check("备注进摘要", "区域标注不全" in rows[1].change_summary, rows[1].change_summary)

    check("report_submitted_at 取首次转交",
          case.report_submitted_at == datetime(2026, 11, 1, 1, 0, 0, 123456),
          case.report_submitted_at)
    check("review_archived_at 取通过时间",
          case.review_archived_at == datetime(2026, 11, 4, 4, 0, 0),
          case.review_archived_at)

    events = (QptiffCaseTimeEvent.query.filter_by(case_id=case.case_id)
              .order_by(QptiffCaseTimeEvent.event_at.asc()).all())
    check("时点两条", len(events) == 2, len(events))
    check("时点类型齐全",
          [e.time_type for e in events] == ["report_submit", "review_archive"],
          [e.time_type for e in events])
    check("时点均为 confirm", all(e.event_kind == "confirm" for e in events))
    check("时点原因为迁移", all(e.reason == "存量历史迁移" for e in events))

    # ------------------------------------------------------------- 第二遍
    again = M.migrate_one_case(case)
    db.session.flush()
    check("第二遍不新增审计", again["audit_created"] == 0, again)
    check("第二遍 4 条被幂等跳过", again["audit_skipped"] == 4, again)
    check("第二遍不新增时点", again["events_created"] == 0, again)
    check("第二遍时点跳过 2 条", again["events_skipped"] == 2, again)
    check("第二遍库内仍 4 条", count_audits(case.case_id) == 4, count_audits(case.case_id))

    # ------------------------------------------------------------- dry-run
    dry_case = make_case([{"actor": "doctor02", "action": "转交审核", "note": "",
                           "timestamp": "2026-11-05T06:00:00Z"}])
    dry_stats = M.migrate_one_case(dry_case, dry_run=True)
    check("dry-run 报告 1 条", dry_stats["audit_created"] == 1, dry_stats)
    check("dry-run 未落库", count_audits(dry_case.case_id) == 0, count_audits(dry_case.case_id))
    check("dry-run 未改时间列", dry_case.report_submitted_at is None,
          dry_case.report_submitted_at)

    # --------------------------------------------------- 已被实时审计覆盖
    live_case = make_case([{"actor": "reviewer01", "action": "审核通过", "note": "",
                            "timestamp": "2026-11-06T07:00:00Z"}])
    A._write_audit(
        live_case, "workflow", "case_archive",
        target_type="case", target_id=live_case.case_id,
        summary="审核通过并归档最终报告 #{}".format(live_case.case_id),
        occurred_at=datetime(2026, 11, 6, 7, 3, 0),
        actor={"username": "reviewer01", "role": "reviewer", "ip": None, "user_agent": "selftest"},
        source="live",
    )
    db.session.flush()
    live_stats = M.migrate_one_case(live_case)
    check("已被实时覆盖则跳过", live_stats["skipped_covered_by_live"] == 1, live_stats)
    check("不重复写审计", live_stats["audit_created"] == 0, live_stats)
    check("仍补时点", live_stats["events_created"] == 1, live_stats)

    # ------------------------------------------------------- 损坏的 history
    broken = make_case([])
    broken.history_json = "{不是合法 JSON"
    db.session.flush()
    broken_stats = M.migrate_one_case(broken)
    check("坏 JSON 计入统计", broken_stats["cases_bad_json"] == 1, broken_stats)

    total = (QptiffAuditLog.query.filter_by(pathology_no="MIG-SELFTEST").count())
    print("本次造数共产生 {} 条审计（含 1 条 live）".format(total))

    # ------------------------------------------------- run() 控制流（commit 打桩）
    commits = []
    real_commit = db.session.commit
    db.session.commit = lambda: commits.append(1)
    try:
        run_stats = M.run(dry_run=False)
    finally:
        db.session.commit = real_commit
    check("run() 扫描到全部病例", run_stats["cases_scanned"] >= 4, run_stats["cases_scanned"])
    check("run() 逐病例各提交一次",
          len(commits) == run_stats["cases_scanned"], (len(commits), run_stats["cases_scanned"]))
    check("run() 对已完成迁移的病例不重复写",
          run_stats["audit_created"] == 1, run_stats["audit_created"])
    check("run() 只给 dry-run 那个病例补时点",
          run_stats["events_created"] == 1, run_stats["events_created"])

    db.session.rollback()
    print("已回滚")

# 回滚后复查
with A.app.app_context():
    left = QptiffWorkflowCaseTable.query.filter_by(pathology_no="MIG-SELFTEST").count()
    check("回滚后无残留病例", left == 0, left)

print("全部迁移用例通过")
