"""P6：把存量 `history_json` 里的状态节点迁移到审计表与时点事件表。

设计见 `docx/审计与查询统计方案-待审核.md` §8.2：

- 只识别四个动作：转交审核 / 重新提交审核 / 审核退回 / 审核通过
- 映射到 case_assign_reviewer / case_assign_reviewer / case_reject_to_doctor / case_archive
- 审计记录 `source='migrated'`，`occurred_at` 取原 timestamp，`recorded_at` 用迁移时刻
- 摘要前缀 `[迁移]`，前后值不伪造（历史没有留存，before 为 NULL）
- 同时补 report_submit / review_archive 两个时点事件，并回填病例表对应时间列
- 幂等：同一 (case_id, action, occurred_at) 只写一条；已被实时审计覆盖的条目跳过

用法（容器内）：

    python /app/scripts/migrate_case_history_to_audit.py --dry-run
    python /app/scripts/migrate_case_history_to_audit.py
    python /app/scripts/migrate_case_history_to_audit.py --case-id 12 --verbose
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import app as A  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffWorkflowCaseTable,
    QptiffAuditLog,
    QptiffCaseTimeEvent,
)

# 历史文案 -> 审计动作
ACTION_MAP = {
    "转交审核": "case_assign_reviewer",
    "重新提交审核": "case_assign_reviewer",
    "审核退回": "case_reject_to_doctor",
    "审核通过": "case_archive",
}

# 历史文案 -> 业务时点
TIME_MAP = {
    "转交审核": "report_submit",
    "重新提交审核": "report_submit",
    "审核通过": "review_archive",
}

# 实时审计与历史条目允许的时间偏差。两者各自调用 utcnow()，微秒不会相同；
# 同一病例同一动作在 10 分钟内重复发生不现实，用这个窗口判断「已被实时链路覆盖」。
LIVE_COVER_WINDOW = timedelta(minutes=10)

MIGRATION_REASON = "存量历史迁移（P6）"


def parse_history_time(value):
    """把 history 里的 timestamp 归一成 naive UTC。

    历史数据可能是 ISO8601（带 Z / 带偏移）、`YYYY-MM-DD HH:MM:SS`，
    也可能是秒级时间戳。无法解析返回 None，由调用方计入 skipped。
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    # `datetime.fromisoformat` 在 3.7~3.10 不认空格分隔
    if "T" not in text and " " in text:
        text = text.replace(" ", "T", 1)
    parsed = None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        # 历史写入用 datetime.utcnow()，无时区即 UTC
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _load_history(case_row):
    raw = case_row.history_json
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, list) else None


def _actor_for(username, role_cache):
    name = (username or "").strip() or "system"
    if name not in role_cache:
        row = A.QptiffUserTable.query.filter_by(username=name).first()
        role_cache[name] = (row.role_code or "") if row else ""
    return {
        "username": name,
        "user_id": None,
        "role": role_cache[name],
        "ip": None,
        "user_agent": "migration:history_json",
    }


def _history_entries(case_row, stats):
    """把 history_json 解析成 (action, occurred_at, note, actor) 列表，按时间去重。"""
    history = _load_history(case_row)
    if history is None:
        stats["cases_bad_json"] += 1
        return []
    entries = []
    for item in history:
        if not isinstance(item, dict):
            stats["skipped_invalid"] += 1
            continue
        label = str(item.get("action") or "").strip()
        mapped = ACTION_MAP.get(label)
        if not mapped:
            stats["skipped_other_action"] += 1
            continue
        when = parse_history_time(item.get("timestamp"))
        if when is None:
            stats["skipped_bad_time"] += 1
            continue
        entries.append({
            "label": label,
            "action": mapped,
            "when": when,
            "note": str(item.get("note") or ""),
            "actor": str(item.get("actor") or ""),
        })
    entries.sort(key=lambda e: e["when"])
    # history 曾被整包覆盖写入，同一节点可能重复追加，同键只保留第一条
    deduped, seen = [], set()
    for entry in entries:
        key = (entry["action"], entry["when"])
        if key in seen:
            stats["skipped_duplicate"] += 1
            continue
        seen.add(key)
        deduped.append(entry)
    return deduped


def _ensure_time_event(case_row, time_type, when, actor, stats, dry_run):
    """补一条 confirm 时点事件；已有确认记录则只回填空列。"""
    column = A.CASE_TIME_COLUMNS.get(time_type)
    backfilled = False
    if column and not getattr(case_row, column, None):
        if not dry_run:
            setattr(case_row, column, when)
        backfilled = True
        stats["columns_backfilled"] += 1

    existing = (
        QptiffCaseTimeEvent.query
        .filter_by(case_id=case_row.case_id, time_type=time_type, event_kind="confirm")
        .first()
    )
    if existing is not None:
        stats["events_skipped"] += 1
        return backfilled

    stats["events_created"] += 1
    if dry_run:
        return backfilled
    db.session.add(QptiffCaseTimeEvent(
        case_id=case_row.case_id,
        time_type=time_type,
        event_kind="confirm",
        event_at=when,
        reason="存量历史迁移",
        operator_username=(actor["username"] or "system")[:45],
        created_at=datetime.utcnow(),
    ))
    db.session.flush()
    return backfilled


def migrate_one_case(case_row, dry_run=False, verbose=False, role_cache=None, stats=None):
    """迁移单个病例。返回统计增量，不提交事务（由调用方 commit / rollback）。"""
    stats = stats if stats is not None else _new_stats()
    role_cache = role_cache if role_cache is not None else {}

    entries = _history_entries(case_row, stats)
    if not entries:
        return stats

    stats["cases_with_history"] += 1

    existing = {
        (row.action, row.occurred_at)
        for row in (
            db.session.query(QptiffAuditLog.action, QptiffAuditLog.occurred_at)
            .filter(QptiffAuditLog.case_id == case_row.case_id,
                    QptiffAuditLog.source == "migrated")
            .all()
        )
    }
    live = (
        db.session.query(QptiffAuditLog.action, QptiffAuditLog.occurred_at)
        .filter(QptiffAuditLog.case_id == case_row.case_id,
                QptiffAuditLog.source == "live",
                QptiffAuditLog.action.in_(sorted(set(ACTION_MAP.values()))))
        .all()
    )

    for entry in entries:
        stats["entries_considered"] += 1
        key = (entry["action"], entry["when"])
        if key in existing:
            stats["audit_skipped"] += 1
            continue
        covered = any(
            row.action == entry["action"] and abs(row.occurred_at - entry["when"]) <= LIVE_COVER_WINDOW
            for row in live
        )
        if covered:
            stats["skipped_covered_by_live"] += 1
            continue

        actor = _actor_for(entry["actor"], role_cache)
        summary = "[迁移] {}".format(entry["label"])
        if entry["note"]:
            summary = "{}：{}".format(summary, entry["note"][:200])

        stats["audit_created"] += 1
        if not dry_run:
            A._write_audit(
                case_row,
                "workflow",
                entry["action"],
                target_type="case",
                target_id=case_row.case_id,
                before=None,
                after={
                    "migrated_from": "history_json",
                    "history_action": entry["label"],
                    "note": entry["note"],
                    "history_timestamp": entry["when"].isoformat() + "Z",
                },
                summary=summary,
                reason=MIGRATION_REASON,
                occurred_at=entry["when"],
                actor=actor,
                source="migrated",
            )
        existing.add(key)

        if verbose:
            print("    + case={} {} {} {}".format(
                case_row.case_id, entry["when"].isoformat() + "Z", entry["action"], entry["label"]
            ))

    # 时点：每个类型只认最早一次（confirm 语义是首次为准）
    for time_type in ("report_submit", "review_archive"):
        candidates = [e for e in entries if TIME_MAP.get(e["label"]) == time_type]
        if not candidates:
            continue
        first = candidates[0]
        actor = _actor_for(first["actor"], role_cache)
        _ensure_time_event(case_row, time_type, first["when"], actor, stats, dry_run)

    return stats


def _new_stats():
    return {
        "cases_scanned": 0,
        "cases_with_history": 0,
        "cases_bad_json": 0,
        "entries_considered": 0,
        "audit_created": 0,
        "audit_skipped": 0,
        "events_created": 0,
        "events_skipped": 0,
        "columns_backfilled": 0,
        "skipped_other_action": 0,
        "skipped_bad_time": 0,
        "skipped_duplicate": 0,
        "skipped_invalid": 0,
        "skipped_covered_by_live": 0,
    }


def run(dry_run=False, case_id=None, verbose=False):
    stats = _new_stats()
    role_cache = {}
    query = QptiffWorkflowCaseTable.query
    if case_id:
        query = query.filter(QptiffWorkflowCaseTable.case_id == case_id)
    cases = query.order_by(QptiffWorkflowCaseTable.case_id.asc()).all()

    for case_row in cases:
        stats["cases_scanned"] += 1
        before = dict(stats)
        migrate_one_case(case_row, dry_run=dry_run, verbose=verbose,
                         role_cache=role_cache, stats=stats)
        if verbose and stats["audit_created"] > before["audit_created"]:
            print("  case {} 新增审计 {} 条".format(
                case_row.case_id, stats["audit_created"] - before["audit_created"]))
        if not dry_run:
            db.session.commit()

    if dry_run:
        db.session.rollback()
    return stats


def main(argv=None):
    parser = argparse.ArgumentParser(description="存量 history_json 迁移到审计表与时点表（P6）")
    parser.add_argument("--dry-run", action="store_true", help="只统计不落库")
    parser.add_argument("--case-id", type=int, default=None, help="只处理指定病例")
    parser.add_argument("--verbose", action="store_true", help="打印每条新增记录")
    args = parser.parse_args(argv)

    with A.app.app_context():
        stats = run(dry_run=args.dry_run, case_id=args.case_id, verbose=args.verbose)

    print("=" * 60)
    print("模式：{}".format("dry-run（未写库）" if args.dry_run else "写入"))
    print("扫描病例：{}  含可迁移历史：{}  历史 JSON 损坏：{}".format(
        stats["cases_scanned"], stats["cases_with_history"], stats["cases_bad_json"]))
    print("审计新增：{}  已存在跳过：{}  已被实时审计覆盖跳过：{}".format(
        stats["audit_created"], stats["audit_skipped"], stats["skipped_covered_by_live"]))
    print("时点新增：{}  已存在跳过：{}  时间列回填：{}".format(
        stats["events_created"], stats["events_skipped"], stats["columns_backfilled"]))
    print("忽略：非状态节点 {} 条，时间不可解析 {} 条，重复条目 {} 条，非法条目 {} 条".format(
        stats["skipped_other_action"], stats["skipped_bad_time"],
        stats["skipped_duplicate"], stats["skipped_invalid"]))
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
