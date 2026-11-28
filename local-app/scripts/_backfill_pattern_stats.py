"""F33 第二批 S2：给历史区域统计回填 cell_pattern_stats。

只补「细胞颜色组合分布」一列，不改其它列，不碰快照与审计。
默认跳过已有分布的行，可重复执行。

应用账号 qptiff_app 对 qptiff_case_region_stat 只有 SELECT / INSERT，
没有 UPDATE，所以本脚本必须用运维账号（root）执行。

用法（容器内）：
    DDL_PASSWORD=xxx python /app/scripts/_backfill_pattern_stats.py --dry-run
    DDL_PASSWORD=xxx python /app/scripts/_backfill_pattern_stats.py
    DDL_PASSWORD=xxx python /app/scripts/_backfill_pattern_stats.py --case-id 22
"""

import argparse
import base64
import gzip
import json
import os
import sys
from urllib.parse import quote_plus

sys.path.insert(0, "/app")

from sqlalchemy import create_engine, text  # noqa: E402

import audit_annotation  # noqa: E402

GZIP_PREFIX = "gz:"
DB_HOST = os.environ.get("DB_HOST", "mysql")
DB_NAME = os.environ.get("DB_NAME") or "cell"
DB_USER = os.environ.get("DDL_USER", "root")
DB_PASSWORD = os.environ.get("DDL_PASSWORD") or os.environ.get("ROOT_PW") or ""


def decode_state(stored):
    if not stored:
        return {}
    if isinstance(stored, bytes):
        stored = stored.decode("utf-8")
    if stored.startswith(GZIP_PREFIX):
        raw = gzip.decompress(base64.b64decode(stored[len(GZIP_PREFIX):]))
        return json.loads(raw.decode("utf-8"))
    return json.loads(stored)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不写库")
    parser.add_argument("--case-id", type=int, default=None, help="只处理指定病例")
    parser.add_argument(
        "--overwrite", action="store_true",
        help="连已有 cell_pattern_stats 的行一起重算（默认跳过）",
    )
    args = parser.parse_args()

    if not DB_PASSWORD:
        print("缺少 DDL_PASSWORD（root 密码），中止")
        return 2

    uri = "mysql+pymysql://%s:%s@%s:3306/%s?charset=utf8mb4" % (
        quote_plus(DB_USER), quote_plus(DB_PASSWORD), DB_HOST, DB_NAME,
    )
    engine = create_engine(uri, pool_pre_ping=True)

    with engine.begin() as conn:
        db_name, db_user = conn.execute(text("SELECT DATABASE(), CURRENT_USER()")).one()
        print("目标库: %s    执行账号: %s" % (db_name, db_user))
        if str(db_name) != DB_NAME:
            print("库名不符，中止")
            return 2

        snapshot_sql = "SELECT case_id, version, state_json FROM qptiff_annotation_snapshot"
        params = {}
        if args.case_id:
            snapshot_sql += " WHERE case_id = :case_id"
            params["case_id"] = args.case_id
        snapshots = conn.execute(text(snapshot_sql), params).all()
        if not snapshots:
            print("没有快照，无需回填")
            return 0

        stat_sql = (
            "SELECT id, cell_pattern_stats FROM qptiff_case_region_stat "
            "WHERE case_id = :case_id AND snapshot_version = :version AND region_id = :region_id"
        )
        update_sql = (
            "UPDATE qptiff_case_region_stat SET cell_pattern_stats = :patterns WHERE id = :id"
        )

        checked = updated = skipped = missing = 0
        mismatch = []
        for case_id, version, state_json in snapshots:
            try:
                state = decode_state(state_json)
            except Exception as exc:
                print("[跳过] 病例 %s v%s 快照解码失败：%s" % (case_id, version, exc))
                skipped += 1
                continue

            collected = audit_annotation.collect(state)
            for region_id, bucket in collected["by_region"].items():
                patterns = bucket.get("cell_pattern_stats") or {}
                row = conn.execute(
                    text(stat_sql),
                    {"case_id": case_id, "version": version, "region_id": region_id[:64]},
                ).first()
                checked += 1
                if row is None:
                    missing += 1
                    continue
                row_id, current = row
                if current and not args.overwrite:
                    skipped += 1
                    continue
                payload = (
                    json.dumps(patterns, ensure_ascii=False, sort_keys=True) if patterns else None
                )
                if payload == current:
                    skipped += 1
                    continue
                if bucket["cell_count"] and sum(patterns.values()) != bucket["cell_count"]:
                    mismatch.append((case_id, version, region_id))
                if args.dry_run:
                    print(
                        "[计划] 病例 %s v%s 区域 %s：%s -> %s"
                        % (case_id, version, region_id, current, payload)
                    )
                else:
                    conn.execute(text(update_sql), {"patterns": payload, "id": row_id})
                updated += 1

        print("---")
        print(
            "区域行 %d，待更新 %d，跳过 %d，区域表缺行 %d%s"
            % (checked, updated, skipped, missing, "（dry-run，未写库）" if args.dry_run else "")
        )
        if mismatch:
            print("警告：以下区域的分布总数与 cell_count 不一致，请核对标签：")
            for item in mismatch[:20]:
                print("  病例 %s v%s 区域 %s" % item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
