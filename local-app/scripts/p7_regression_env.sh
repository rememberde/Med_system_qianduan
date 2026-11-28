#!/usr/bin/env bash
# P7 全链路回归的临时库准备/清理。
#
#   ./scripts/p7_regression_env.sh setup   # 建库、建表、收紧授权、建审计触发器
#   ./scripts/p7_regression_env.sh test    # 跑回归（容器内）
#   ./scripts/p7_regression_env.sh drop    # 删库
#
# 库名固定为 cell_p7_regression，脚本会拒绝操作业务库 cell。
# 需要宿主机能执行 docker，且 local-app/.env 里有 root 密码（DB_PASSWORD）。
set -euo pipefail

# Git Bash 会把 docker exec 的 -w /app 改写成 Windows 路径
export MSYS_NO_PATHCONV=1

DB_NAME="${P7_DB_NAME:-cell_p7_regression}"
if [ "$DB_NAME" = "cell" ]; then
    echo "拒绝操作业务库 cell" >&2
    exit 1
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

if [ ! -f .env ]; then
    echo "缺少 .env，请在 local-app 目录下执行" >&2
    exit 1
fi
ROOT_PW="$(grep -E '^DB_PASSWORD=' .env | head -1 | cut -d= -f2-)"
APP_USER="$(grep -E '^DB_APP_USER=' .env | head -1 | cut -d= -f2- || true)"
APP_USER="${APP_USER:-qptiff_app}"

mysql_root() { docker exec mysql mysql -uroot -p"$ROOT_PW" "$@" 2>/dev/null; }

setup() {
    echo "1/5 建库 $DB_NAME"
    mysql_root -e "DROP DATABASE IF EXISTS \`$DB_NAME\`;
                   CREATE DATABASE \`$DB_NAME\` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;"

    echo "2/5 临时授予库级权限（建表需要）"
    mysql_root -e "GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$APP_USER'@'%';"

    echo "3/5 用应用代码建表"
    docker exec -e DB_NAME="$DB_NAME" -e DB_DBNAME="$DB_NAME" flask-app python -c "import app" >/dev/null 2>&1 || true
    TABLES="$(mysql_root -N -e "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='$DB_NAME';")"
    if [ "${TABLES:-0}" -lt 20 ]; then
        echo "建表失败，只建出 ${TABLES:-0} 张表" >&2
        exit 1
    fi
    echo "    已建 ${TABLES} 张表"

    echo "4/5 收紧为与生产一致的表级授权"
    mysql_root -e "REVOKE ALL PRIVILEGES ON \`$DB_NAME\`.* FROM '$APP_USER'@'%';"
    GRANTS="$(mysql_root -N -e "SHOW GRANTS FOR '$APP_USER'@'%';" \
        | grep "\`cell\`\." \
        | sed "s/\`cell\`\./\`$DB_NAME\`./" \
        | sed 's/$/;/' | tr -d '\n')"
    mysql_root -e "$GRANTS"

    echo "5/5 建审计防篡改触发器"
    for table in qptiff_audit_log qptiff_case_time_event qptiff_report_archive; do
        for event in UPDATE DELETE; do
            name="trg_${table}_no_$(echo "$event" | tr 'A-Z' 'a-z')"
            mysql_root "$DB_NAME" -e "CREATE TRIGGER $name BEFORE $event ON $table
                FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '$table is append-only';" || true
        done
    done
    TRIGGERS="$(mysql_root -N -e "SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA='$DB_NAME';")"
    echo "    触发器 ${TRIGGERS} 个"

    echo
    echo "准备完成，执行回归："
    echo "  ./scripts/p7_regression_env.sh test"
}

test_flow() {
    docker exec -e DB_NAME="$DB_NAME" -e DB_DBNAME="$DB_NAME" -w /app \
        flask-app python scripts/test_regression_full_flow.py
}

drop_db() {
    mysql_root -e "DROP DATABASE IF EXISTS \`$DB_NAME\`;"
    echo "已删除 $DB_NAME"
    echo "测试生成的文件（如不再需要）可手工清理："
    echo "  datasets/workflow_states/workflow_case_<id>_viewer_state.json"
    echo "  static/uploads/workflow_reports/case_<id>_report.pdf"
    echo "  static/uploads/qptiff_workflow_signatures/<case>_*.png"
}

case "${1:-}" in
    setup) setup ;;
    test) test_flow ;;
    drop) drop_db ;;
    *) echo "用法: $0 {setup|test|drop}" >&2; exit 1 ;;
esac
