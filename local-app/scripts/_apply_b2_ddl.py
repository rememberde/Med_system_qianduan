"""F33 第二批 DDL（探针字典 / 规则 / 判读结论 / AI run + 两张表加列）。

应用账号 qptiff_app 没有 CREATE / ALTER 权限，启动时的 ensure_audit_schema()
只会打印告警并跳过。本脚本用运维账号（root）执行真实 DDL，幂等可重复运行。

用法（容器内）：
    DDL_PASSWORD=<root密码> python /app/scripts/_apply_b2_ddl.py --dry-run
    DDL_PASSWORD=<root密码> python /app/scripts/_apply_b2_ddl.py

也可指定其它账号（需要 CREATE/ALTER 权限）：
    DDL_USER=root DDL_PASSWORD=... python ...
"""

import os
import sys
from urllib.parse import quote_plus

sys.path.insert(0, "/app")

from sqlalchemy import create_engine, inspect, text  # noqa: E402

import models_tables as M  # noqa: E402

NEW_TABLES = [
    "qptiff_probe_dict",
    "qptiff_probe_rule",
    "qptiff_probe_rule_history",
    "qptiff_case_judgement",
    "qptiff_ai_run",
]

DB_HOST = os.environ.get("DB_HOST", "mysql")
DB_NAME = os.environ.get("DB_NAME") or os.environ.get("DB_DBNAME") or "cell"
DDL_USER = os.environ.get("DDL_USER", "root")
DDL_PASSWORD = os.environ.get("DDL_PASSWORD") or os.environ.get("ROOT_PW") or ""
DRY_RUN = "--dry-run" in sys.argv

if not DDL_PASSWORD:
    print("缺少 DDL_PASSWORD（root 密码），中止")
    sys.exit(2)

URI = "mysql+pymysql://%s:%s@%s:3306/%s?charset=utf8mb4" % (
    quote_plus(DDL_USER),
    quote_plus(DDL_PASSWORD),
    DB_HOST,
    DB_NAME,
)


def main():
    engine = create_engine(URI, pool_pre_ping=True)
    with engine.connect() as conn:
        db_name, db_user = conn.execute(text("SELECT DATABASE(), CURRENT_USER()")).one()
    print("目标库: %s    执行账号: %s" % (db_name, db_user))
    if str(db_name) != DB_NAME:
        print("库名不符，中止")
        return 2

    existing = set(inspect(engine).get_table_names())
    plan = []

    for name in NEW_TABLES:
        if name in existing:
            plan.append(("SKIP", "表 %s 已存在" % name))
            continue
        plan.append(("CREATE", "表 %s" % name))

    for table, columns in M.AUDIT_EXTRA_COLUMNS.items():
        if table not in existing:
            plan.append(("SKIP", "表 %s 不存在，加列跳过（新表自带新列）" % table))
            continue
        current = {c["name"] for c in inspect(engine).get_columns(table)}
        for column in columns:
            if column in current:
                plan.append(("SKIP", "列 %s.%s 已存在" % (table, column)))
            else:
                plan.append(("ALTER", "列 %s.%s" % (table, column)))

    for action, desc in plan:
        print("[%s] %s" % (action, desc))

    if DRY_RUN:
        print("--dry-run：未执行")
        return 0

    failures = 0
    # 建表用 ORM 的 metadata，保证与 models_tables.py 完全一致
    for name in NEW_TABLES:
        if name in existing:
            continue
        table = M.db.metadata.tables[name]
        try:
            table.create(engine, checkfirst=True)
            print("created table %s" % name)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print("CREATE FAILED %s: %s" % (name, exc))

    # 加列走原生 ALTER（AUTOCOMMIT，逐条提交）
    alter_engine = create_engine(URI, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    with alter_engine.connect() as conn:
        for table, columns in M.AUDIT_EXTRA_COLUMNS.items():
            if table not in existing:
                continue
            current = {c["name"] for c in inspect(alter_engine).get_columns(table)}
            for column, ddl_type in columns.items():
                if column in current:
                    continue
                sql = "ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl_type)
                try:
                    conn.execute(text(sql))
                    print("altered %s.%s" % (table, column))
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    print("ALTER FAILED %s.%s: %s" % (table, column, exc))

    print("完成，失败 %d 项" % failures)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
