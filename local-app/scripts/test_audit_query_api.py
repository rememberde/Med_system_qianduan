"""P4 接口自测：空库跑真实 SQL，导出用桩数据验证文件生成，不写任何审计行。"""
import io
import sys
import types

sys.path.insert(0, "/app")
import app as A  # noqa: E402
from models_tables import db  # noqa: E402


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        raise SystemExit(1)


client = A.app.test_client()


def login(username, role):
    with client.session_transaction() as sess:
        sess["qptiff_username"] = username
        sess["qptiff_role"] = role


# 0) 未登录
resp = client.get("/api/qptiff_audit/logs")
check("未登录 401", resp.status_code == 401, resp.status_code)

login("admin01", "admin")

# 1) 病例组合查询（空库）
resp = client.get("/api/qptiff_workflow/cases/query?page=1&page_size=10")
check("病例查询 200", resp.status_code == 200, resp.get_json())
body = resp.get_json()
check("返回分页结构", set(["items", "total", "page", "page_size", "pages"]) <= set(body), list(body))

resp = client.get(
    "/api/qptiff_workflow/cases/query"
    "?time_field=detected&start=2026-01-01&end=2026-12-31"
    "&probe_type=FISH&probe_name=BCR&signal_color=red&status=submitted,reviewed"
    "&doctor=doctor01&reviewer=review01&pathology_no=P2026"
)
check("病例查询多条件 200", resp.status_code == 200, resp.get_json())

resp = client.get("/api/qptiff_workflow/cases/query?time_field=bad_field")
check("非法 time_field 返回 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_workflow/cases/query?signal_color=purple")
check("非法 signal_color 返回 400", resp.status_code == 400, resp.get_json())

# 2) 审计查询
resp = client.get("/api/qptiff_audit/logs?page=1&page_size=20")
check("审计查询 200", resp.status_code == 200, resp.get_json())
check("审计空库 total=0", resp.get_json()["total"] == 0, resp.get_json())

resp = client.get(
    "/api/qptiff_audit/logs"
    "?case_id=1&pathology_no=P2026&operator=doctor&role=doctor"
    "&category=annotation,signature&action=add,delete&target_type=cell"
    "&target_id=r1&q=细胞&source=live&sort=occurred_at:asc&page=2&page_size=5"
)
check("审计多条件 200", resp.status_code == 200, resp.get_json())

resp = client.get("/api/qptiff_audit/logs?start=2026-13-01")
check("非法日期 400", resp.status_code == 400, resp.get_json())

resp = client.get("/api/qptiff_audit/logs/999999")
check("审计详情不存在 404", resp.status_code == 404, resp.status_code)

# 3) 筛选项
resp = client.get("/api/qptiff_audit/filters")
check("筛选项 200", resp.status_code == 200, resp.get_json())
check("筛选项字段齐全",
      set(["categories", "actions", "target_types", "operators", "roles", "probe_types"]) == set(resp.get_json()),
      list(resp.get_json()))

# 4) 空结果导出 / 时间线
resp = client.get("/api/qptiff_audit/logs/export?format=csv")
check("空结果导出 404", resp.status_code == 404, resp.get_json())

resp = client.get("/api/qptiff_workflow/cases/query")
resp = client.get("/api/qptiff_audit/cases/999999/timeline")
check("时间线 病例不存在 404", resp.status_code == 404, resp.get_json())

# 5) 非管理员：强制只看本人
login("doctor01", "doctor")
resp = client.get("/api/qptiff_audit/logs")
check("医生查询 200（仅本人）", resp.status_code == 200, resp.get_json())
resp = client.get("/api/qptiff_audit/filters")
check("医生筛选项 200", resp.status_code == 200, resp.get_json())

# 6) 导出文件生成（桩数据，不落库）
login("admin01", "admin")
fake_rows = [
    types.SimpleNamespace(
        audit_id=i, case_id=1, pathology_no="P2026001", category="annotation",
        action="add", target_type="cell", target_id="r1#10.0,20.0",
        change_summary="新增细胞 r1#10.0,20.0（2红）", reason="标注保存",
        operator_username="doctor01", operator_role="doctor", actor_ip="10.0.0.8",
        software_version="2026.11.09-p3", model_version="", source="live",
        occurred_at=A.datetime(2026, 11, 9, 11, 0, i), recorded_at=A.datetime(2026, 11, 9, 11, 0, i),
        before_json=None, after_json='{"probe_name": "BCR/ABL", "cell_count": 1}',
        batch_id="b1",
    )
    for i in range(3)
]


class FakeQuery:
    def count(self):
        return len(fake_rows)

    def order_by(self, *args, **kwargs):
        return self

    def all(self):
        return fake_rows


A._apply_audit_filters = lambda query: FakeQuery()
A._apply_audit_sort = lambda query: query
A._write_audit = lambda *args, **kwargs: types.SimpleNamespace(audit_id=1)
A.db.session.commit = lambda: None
A.db.session.rollback = lambda: None

for fmt, magic, mime in (
    ("csv", b"\xef\xbb\xbf", "text/csv"),
    ("xlsx", b"PK\x03\x04", "spreadsheetml"),
    ("pdf", b"%PDF", "pdf"),
):
    resp = client.get("/api/qptiff_audit/logs/export?format=" + fmt)
    ok = resp.status_code == 200 and resp.data.startswith(magic)
    check("导出 {} 成功".format(fmt.upper()), ok, (resp.status_code, len(resp.data), resp.data[:8]))
    print("   文件名:", resp.headers.get("Content-Disposition", "")[:80])

# 探针列取到了 after_json 里的 probe_name
headers, rows = A._audit_export_rows(FakeQuery())
check("导出含探针列", "探针" in headers and rows[0][4] == "BCR/ABL", rows[0][4])
check("时间列本地化", rows[0][0] == "2026-11-09 19:00:00", rows[0][0])

print("\n全部通过")
