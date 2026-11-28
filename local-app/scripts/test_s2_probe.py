"""F33 第二批 S2 自测：细胞分布写入 + 规则判定 + 探针/规则接口。

写接口会真实提交，测试数据统一用 S2TEST_ 前缀，开头与结尾各清一次
（需要 DDL_PASSWORD，即 root 密码；规则与历史表对应用账号无 DELETE 权限）。
用法（容器内）：DDL_PASSWORD=xxx python /app/scripts/test_s2_probe.py
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, "/app")

import pymysql  # noqa: E402

import app as A  # noqa: E402
import audit_annotation  # noqa: E402
import probe_rules  # noqa: E402
from models_tables import (  # noqa: E402
    db,
    QptiffProbeDict,
    QptiffProbeRule,
    QptiffProbeRuleHistory,
    QptiffCaseRegionStat,
    QptiffAnnotationSnapshot,
)

FAILED = []
PREFIX = "S2TEST"


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        FAILED.append(name)


def cleanup():
    """删除本次自测写入的探针 / 规则 / 历史（应用账号无 DELETE 权限，走 root）。"""
    password = os.environ.get("DDL_PASSWORD") or os.environ.get("ROOT_PW") or ""
    if not password:
        print("[SKIP] 未提供 DDL_PASSWORD，无法清理测试数据")
        return
    conn = pymysql.connect(
        host=os.environ.get("DB_HOST", "mysql"),
        user=os.environ.get("DDL_USER", "root"),
        password=password,
        database=os.environ.get("DB_NAME") or "cell",
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            pattern = PREFIX + "\\_%"
            cur.execute(
                "DELETE FROM qptiff_probe_rule_history WHERE probe_code LIKE %s", (pattern,)
            )
            cur.execute("DELETE FROM qptiff_probe_rule WHERE probe_code LIKE %s", (pattern,))
            cur.execute("DELETE FROM qptiff_probe_dict WHERE probe_code LIKE %s", (pattern,))
    finally:
        conn.close()


import atexit  # noqa: E402

atexit.register(cleanup)  # 中途失败也要清干净


def make_state():
    return {
        "areaFeatures": [
            {
                "id": "r1",
                "properties": {"label": "区域A"},
                "geometry": [[0, 0], [1000, 0], [1000, 1000], [0, 1000], [0, 0]],
            }
        ],
        "drawFeatures": [
            {
                "id": "c1",
                "properties": {"label": "共 2 个细胞 2红1绿0黄", "regionId": "r1"},
                "geometry": [[10, 10], [40, 10], [40, 40], [10, 40], [10, 10]],
            },
            {
                "id": "c2",
                "properties": {"label": "共 3 个细胞 0红0绿0黄", "regionId": "r1"},
                "geometry": [[60, 60], [90, 60], [90, 90], [60, 90], [60, 60]],
            },
            {
                "id": "s1",
                "properties": {"label": "2红0绿0黄", "regionId": "r1"},
                "geometry": [[200, 200], [210, 200], [210, 210], [200, 210], [200, 200]],
            },
        ],
        "drawLabels": [],
    }


# ---------------------------------------------------------------- 纯逻辑
collected = audit_annotation.collect(make_state())
bucket = collected["by_region"]["r1"]
check("区域细胞数按标签加权（2+3=5）", bucket["cell_count"] == 5, bucket["cell_count"])
check(
    "细胞颜色分布按 cell_count 加权",
    bucket["cell_pattern_stats"] == {"2,1,0": 2, "0,0,0": 3},
    bucket["cell_pattern_stats"],
)
check("纯信号点不进分布", "2,0,0" not in bucket["cell_pattern_stats"], bucket["cell_pattern_stats"])

rows = audit_annotation.region_stat_rows(collected, 999, 1)
row = rows[0]
check("无规则：abnormal_cell_count 为 NULL", row["abnormal_cell_count"] is None, row)
check("无规则：rule_version 为 NULL", row["rule_version"] is None, row)
check(
    "cell_pattern_stats 落库为 JSON 文本",
    isinstance(row["cell_pattern_stats"], str)
    and '"0,0,0":3' in row["cell_pattern_stats"].replace(" ", ""),
    row["cell_pattern_stats"],
)

rule_v7 = {
    "rule_version": 7,
    "enabled": 1,
    "cell_red_min": 2,
    "cell_green_min": 1,
    "cell_yellow_min": None,
    "region_abnormal_ratio": 0.5,
    "region_comparator": ">=",
    "case_combine": "any",
}
rows = audit_annotation.region_stat_rows(collected, 999, 1, rule_v7)
row = rows[0]
check("有规则：异常细胞数 3（0红0绿那 3 个）", row["abnormal_cell_count"] == 3, row)
check("有规则：规则版本写入", row["rule_version"] == 7, row)

# 规则未启用时仍算未判定
rule_off = dict(rule_v7, enabled=0)
rows = audit_annotation.region_stat_rows(collected, 999, 1, rule_off)
check("规则停用：仍写 NULL", rows[0]["abnormal_cell_count"] is None, rows[0])

# 区域无细胞时不该写 0
empty_state = {
    "areaFeatures": [
        {"id": "r9", "properties": {"label": "空区域"}, "geometry": [[0, 0], [10, 0], [10, 10], [0, 10]]}
    ],
    "drawFeatures": [],
    "drawLabels": [],
}
rows = audit_annotation.region_stat_rows(audit_annotation.collect(empty_state), 999, 1, rule_v7)
check("无细胞区域：NULL 而非 0", rows[0]["abnormal_cell_count"] is None, rows[0])
check("无细胞区域：分布为空", rows[0]["cell_pattern_stats"] is None, rows[0])

# 模型与 DDL 一致性：新列若只加在库里、没加进模型类，保存标注会抛 TypeError。
# 这里真实 flush 一次再回滚，专门抓这个问题。
try:
    with A.app.app_context():
        stat_rows = audit_annotation.region_stat_rows(collected, 900001, 1, rule_v7)
        db.session.add(QptiffCaseRegionStat(created_at=datetime.utcnow(), **stat_rows[0]))
        snap = QptiffAnnotationSnapshot(case_id=900001, version=1, created_at=datetime.utcnow())
        snap.source = "ai"
        snap.ai_run_id = 1
        snap.adjusted_totals_json = "{}"
        db.session.add(snap)
        db.session.flush()
        stored = db.session.query(QptiffCaseRegionStat).filter_by(case_id=900001).first()
        model_ok = (
            stored is not None
            and stored.abnormal_cell_count == 3
            and stored.rule_version == 7
        )
        db.session.rollback()
    check("模型类含新列且能落库（region_stat / snapshot）", model_ok, model_ok)
except Exception as exc:  # noqa: BLE001
    check("模型类含新列且能落库（region_stat / snapshot）", False, repr(exc))

# ---------------------------------------------------------------- 接口
client = A.app.test_client()


def login(username, role):
    with client.session_transaction() as sess:
        sess["qptiff_username"] = username
        sess["qptiff_role"] = role


resp = client.get("/api/qptiff_probe/catalog")
check("未登录访问 401", resp.status_code == 401, resp.status_code)

login("doctor01", "doctor")
resp = client.get("/api/qptiff_probe/catalog")
check("医生访问 403（规则仅管理员）", resp.status_code == 403, resp.status_code)

login("admin01", "admin")
resp = client.get("/api/qptiff_probe/catalog")
check("管理员访问 200", resp.status_code == 200, resp.status_code)
check(
    "空字典返回空数组",
    resp.get_json()["probes"] == [] and resp.get_json()["rules"] == {},
    resp.get_json(),
)

# 写接口会真实提交：先清掉上次残留，跑完在 finally 里再清一次
cleanup()

resp = client.post("/api/qptiff_probe/dict", json={"probe_code": ""})
check("新增探针缺编码 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/dict", json={
    "probe_code": "S2TEST_A",
    "probe_name": "S2测试探针A",
    "probe_type": "S2TYPE",
    "normal_signal": "2红1绿",
    "note": "自测",
})
check("新增探针 200", resp.status_code == 200, resp.get_json())

resp = client.post("/api/qptiff_probe/dict", json={
    "probe_code": "S2TEST_A", "probe_name": "S2测试探针A-改",
})
check("修改探针缺原因 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/dict", json={
    "probe_code": "S2TEST_A", "probe_name": "S2测试探针A-改", "reason": "改个名字",
})
check("修改探针带原因 200", resp.status_code == 200, resp.get_json())
check("修改后名称已变", resp.get_json()["probe"]["probe_name"] == "S2测试探针A-改", resp.get_json())
check(
    "局部更新保留未提交字段（类型 / 正常信号）",
    resp.get_json()["probe"]["probe_type"] == "S2TYPE"
    and resp.get_json()["probe"]["normal_signal"] == "2红1绿",
    resp.get_json(),
)

# 第二个探针，用于制造类型歧义
resp = client.post("/api/qptiff_probe/dict", json={
    "probe_code": "S2TEST_B", "probe_name": "S2测试探针B", "probe_type": "S2TYPE",
})
check("新增第二个探针 200", resp.status_code == 200, resp.get_json())
check(
    "局部更新未清空探针类型",
    resp.get_json()["probe"]["probe_type"] == "S2TYPE",
    resp.get_json(),
)

# 规则校验
resp = client.post("/api/qptiff_probe/rules", json={"probe_code": "S2TEST_A"})
check("规则缺原因 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/rules", json={
    "probe_code": "NOPE", "reason": "x", "cell_red_min": 2,
})
check("探针不存在 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/rules", json={
    "probe_code": "S2TEST_A", "reason": "x",
})
check("三个颜色全空 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/rules", json={
    "probe_code": "S2TEST_A", "reason": "x", "cell_red_min": 2, "region_abnormal_ratio": 1.5,
})
check("阈值越界 400", resp.status_code == 400, resp.get_json())

resp = client.post("/api/qptiff_probe/rules", json={
    "probe_code": "S2TEST_A",
    "reason": "首版规则",
    "cell_red_min": 2,
    "cell_green_min": 1,
    "region_abnormal_ratio": 0.5,
    "region_comparator": ">=",
    "case_combine": "any",
    "enabled": True,
})
check("新增规则 v1 200", resp.status_code == 200, resp.get_json())
v1 = resp.get_json()["rule"]
check("版本号为 1", v1["rule_version"] == 1, v1)
check("启用状态回显 True", v1["enabled"] is True, v1)

resp = client.post("/api/qptiff_probe/rules", json={
    "probe_code": "S2TEST_A",
    "reason": "收紧红点下限",
    "cell_red_min": 3,
    "cell_green_min": 1,
    "enabled": True,
})
check("新增规则 v2 200", resp.status_code == 200, resp.get_json())
v2 = resp.get_json()["rule"]
check("版本号自增到 2", v2["rule_version"] == 2, v2)

catalog_after_v2 = client.get("/api/qptiff_probe/catalog").get_json()
rules_a = {item["rule_version"]: item for item in catalog_after_v2["rules"].get("S2TEST_A", [])}
check("启用 v2 后 v1 自动停用", rules_a[1]["enabled"] is False, rules_a[1])
check("启用 v2 后 active 指向 v2", catalog_after_v2["active_rule_ids"].get("S2TEST_A") == v2["id"],
      catalog_after_v2["active_rule_ids"])

resp = client.post("/api/qptiff_probe/rules/{}/toggle".format(v1["id"]), json={"enabled": True})
check("启用 v1 缺原因 400", resp.status_code == 400, resp.get_json())

resp = client.post(
    "/api/qptiff_probe/rules/{}/toggle".format(v1["id"]),
    json={"enabled": True, "reason": "回滚到首版"},
)
check("启用 v1 200", resp.status_code == 200, resp.get_json())
catalog_after_v1 = client.get("/api/qptiff_probe/catalog").get_json()
rules_a = {item["rule_version"]: item for item in catalog_after_v1["rules"].get("S2TEST_A", [])}
check("启用 v1 后 v2 自动停用", rules_a[2]["enabled"] is False, rules_a[2])

resp = client.get("/api/qptiff_probe/catalog")
body = resp.get_json()
check("catalog 含 2 个探针", len(body["probes"]) == 2, len(body["probes"]))
check(
    "active_rule_ids 指向 v1",
    body["active_rule_ids"].get("S2TEST_A") == v1["id"],
    body["active_rule_ids"],
)
check(
    "规则按版本倒序返回 2 版",
    [item["rule_version"] for item in body["rules"]["S2TEST_A"]] == [2, 1],
    body["rules"]["S2TEST_A"],
)

resp = client.get("/api/qptiff_probe/history?probe_code=S2TEST_A")
items = resp.get_json()["items"]
check("变更历史至少 6 条（字典 2 + 建规则 2 + 启停 2）", len(items) >= 6, len(items))
check(
    "历史含建规则、启停与自动停用",
    {"create", "enable", "dict_create", "dict_update", "disable_auto"}
    <= {item["action"] for item in items},
    sorted({item["action"] for item in items}),
)
check("历史 before/after 可解析", items[0]["after"] is not None, items[0])

resp = client.get("/api/qptiff_probe/candidates")
check("候选接口 200", resp.status_code == 200, resp.get_json())

# 匹配逻辑（ORM 查询需要 app context）
with A.app.app_context():
    matched, how = A._match_probe_dict("S2测试探针A-改", "")
    check("按名称精确命中", matched is not None and how == "name", (how,))
    matched, how = A._match_probe_dict("s2test_a", "")
    check("按编码大小写不敏感命中", matched is not None and how == "code", (how,))
    matched, how = A._match_probe_dict("", "S2TYPE")
    check("类型命中多条 -> type_ambiguous", matched is None and how == "type_ambiguous", (how,))
    matched, how = A._match_probe_dict("不存在的探针", "")
    check("查不到 -> no_probe_match", matched is None and how == "no_probe_match", (how,))

    # 病例 -> 规则 端到端
    case_like = type("CaseLike", (), {"probe_name": "S2测试探针A-改", "probe_type": ""})()
    rule = A._probe_rule_for_case(case_like)
    check("病例取到生效规则 v1", rule is not None and rule.rule_version == 1,
          None if rule is None else rule.rule_version)

    case_none = type("CaseLike", (), {"probe_name": "缺失", "probe_type": "缺失"})()
    check("未登记探针 -> None（未判定）", A._probe_rule_for_case(case_none) is None)

# 清理交给 atexit 里的 cleanup()
print("---")
if FAILED:
    print("FAILED:", ", ".join(FAILED))
    sys.exit(1)
print("ALL PASS")
