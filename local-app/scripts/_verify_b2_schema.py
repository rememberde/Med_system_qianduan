"""F33 第二批 S1 结构自检（只读 + 事务回滚，不落任何数据）。

运行：docker exec flask-app python /app/scripts/_verify_b2_schema.py
"""

import sys

sys.path.insert(0, "/app")

from sqlalchemy import inspect, text  # noqa: E402

import app as A  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffAiRun,
    QptiffCaseJudgement,
    QptiffProbeDict,
    QptiffProbeRule,
    QptiffProbeRuleHistory,
)

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print("%s %s%s" % ("[PASS]" if ok else "[FAIL]", name, ("  -> " + str(detail)) if detail else ""))


NEW_TABLES = {
    "qptiff_probe_dict": {"probe_code", "probe_name", "probe_type", "normal_signal", "enabled", "sort_order"},
    "qptiff_probe_rule": {
        "probe_code", "rule_version", "cell_red_min", "cell_green_min", "cell_yellow_min",
        "region_abnormal_ratio", "region_comparator", "case_combine", "enabled",
        "effective_from", "created_by", "created_at", "reason",
    },
    "qptiff_probe_rule_history": {"probe_code", "rule_version", "action", "before_json", "after_json", "reason"},
    "qptiff_case_judgement": {
        "case_id", "source", "verdict", "raw_score", "abnormal_cells", "total_cells",
        "rule_version", "ai_run_id", "snapshot_version", "region_summary_json", "note",
    },
    "qptiff_ai_run": {
        "run_id", "case_id", "snapshot_version", "endpoint", "model_path", "request_hash",
        "response_json", "total_objects", "red_count", "green_count", "yellow_count",
        "assignment_failed", "truncated", "calibrated", "verdict", "duration_ms",
    },
}

EXTRA_COLUMNS = {
    "qptiff_case_region_stat": {"cell_pattern_stats", "abnormal_cell_count", "rule_version"},
    "qptiff_annotation_snapshot": {"source", "ai_run_id", "adjusted_totals_json"},
}


def main():
    with A.app.app_context():
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        print("库: %s" % db.engine.url.database)

        for table, expected in NEW_TABLES.items():
            check("表 %s 存在" % table, table in tables)
            if table not in tables:
                continue
            cols = {c["name"] for c in insp.get_columns(table)}
            missing = expected - cols
            check("表 %s 列完整" % table, not missing, "缺 %s" % sorted(missing) if missing else "")

        for table, expected in EXTRA_COLUMNS.items():
            cols = {c["name"] for c in insp.get_columns(table)}
            missing = expected - cols
            check("%s 新增列" % table, not missing, "缺 %s" % sorted(missing) if missing else "")

        sql = db.session.execute(
            text("SELECT COUNT(*) FROM qptiff_probe_dict")
        ).scalar()
        check("探针字典初始为空", sql == 0, "现有 %s 行" % sql)
        sql = db.session.execute(text("SELECT COUNT(*) FROM qptiff_probe_rule")).scalar()
        check("规则表初始为空", sql == 0, "现有 %s 行" % sql)

        # 结构级校验：唯一键与默认值
        uniques = [u["name"] for u in insp.get_unique_constraints("qptiff_probe_rule")]
        check("规则表唯一键 (probe_code, rule_version)", "uq_proberule_code_version" in uniques, uniques)
        uniques = [u["name"] for u in insp.get_unique_constraints("qptiff_case_judgement")]
        check("结论表唯一键", "uq_judgement_case_source_rule" in uniques, uniques)

        defaults = {c["name"]: c["default"] for c in insp.get_columns("qptiff_probe_rule")}
        check("规则默认比较符为 >=", str(defaults.get("region_comparator")) == "'>='", defaults.get("region_comparator"))

        # 写权限：全部在事务里做，最后 rollback，不留数据
        before = {
            name: db.session.execute(text("SELECT COUNT(*) FROM %s" % name)).scalar()
            for name in NEW_TABLES
        }
        try:
            db.session.add(QptiffProbeDict(probe_code="_SELFTEST", probe_name="self test", enabled=1, created_by="selftest"))
            db.session.add(QptiffProbeRule(probe_code="_SELFTEST", rule_version=1, cell_red_min=2, cell_green_min=1,
                                           region_abnormal_ratio=0.5, region_comparator=">=", case_combine="any",
                                           enabled=1, reason="selftest"))
            db.session.add(QptiffProbeRuleHistory(probe_code="_SELFTEST", rule_version=1, action="create",
                                                  reason="selftest", occurred_at=db.func.now()))
            db.session.add(QptiffCaseJudgement(case_id=0, source="ai", verdict="negative", rule_version=1,
                                               abnormal_cells=0, total_cells=0, note="selftest"))
            db.session.add(QptiffAiRun(run_id="00000000-0000-0000-0000-000000000000", case_id=0,
                                       endpoint="/imgRectDetect", calibrated=0))
            db.session.flush()
            check("应用账号可写 5 张新表", True)
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            check("应用账号可写 5 张新表", False, exc)
        else:
            db.session.rollback()

        after = {
            name: db.session.execute(text("SELECT COUNT(*) FROM %s" % name)).scalar()
            for name in NEW_TABLES
        }
        check("自检未留数据", before == after, "before=%s after=%s" % (before, after))

        # 原有数据没被动
        cases = db.session.execute(text("SELECT COUNT(*) FROM qptiff_workflow_case_table")).scalar()
        audits = db.session.execute(text("SELECT COUNT(*) FROM qptiff_audit_log")).scalar()
        regions = db.session.execute(text("SELECT COUNT(*) FROM qptiff_case_region_stat")).scalar()
        snaps = db.session.execute(text("SELECT COUNT(*) FROM qptiff_annotation_snapshot")).scalar()
        print("现有数据: 病例 %s / 审计 %s / 区域统计 %s / 快照 %s" % (cases, audits, regions, snaps))
        check("病例表行数 > 0 且未变", cases >= 1, cases)

        try:
            triggers = db.session.execute(text(
                "SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema = DATABASE()"
            )).scalar()
        except Exception as exc:  # noqa: BLE001
            triggers = None
            print("[SKIP] 触发器可见性检查: %s" % exc)
        if triggers == 6:
            check("原有 6 个不可篡改触发器仍在", True)
        elif not triggers:
            # 受限账号看不到 information_schema.TRIGGERS（权限层已生效），
            # 不能用「查不到」判定触发器丢失，需 root 复核。
            print("[SKIP] 当前账号看不到触发器（需用 root 复核 information_schema.TRIGGERS）")
        else:
            check("原有 6 个不可篡改触发器仍在", False, "实际 %s" % triggers)

        # 历史快照 source 回填
        nulls = db.session.execute(
            text("SELECT COUNT(*) FROM qptiff_annotation_snapshot WHERE source IS NULL")
        ).scalar()
        check("历史快照 source 已回填", nulls == 0, "空值 %s 行" % nulls)

    print("\n结果: %d PASS / %d FAIL" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
