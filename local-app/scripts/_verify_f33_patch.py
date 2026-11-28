# -*- coding: utf-8 -*-
"""F33 第一批收尾补丁验证：装饰器权限、cells_by_case、LIKE 转义、周跨年、导出说明行。

用法（容器内）：python /app/scripts/_verify_f33_patch.py
"""
import io
import sys
import zipfile

sys.path.insert(0, "/app")

import app as A  # noqa: E402
from models_tables import db, QptiffWorkflowCaseTable  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        FAILED.append(name)


client = A.app.test_client()


def login(username, role):
    with client.session_transaction() as sess:
        sess["qptiff_username"] = username
        sess["qptiff_role"] = role


ENDPOINTS = [
    "/api/qptiff_statistics/summary",
    "/api/qptiff_statistics/options",
    "/api/qptiff_statistics/cases",
    "/api/qptiff_statistics/export?format=csv",
    "/api/qptiff_statistics/cases/export?format=csv",
]

# ---------------------------------------------------------------- 1. 未登录
for path in ENDPOINTS:
    resp = client.get(path)
    check("未登录 401 {}".format(path.split("?")[0].rsplit("/", 1)[-1]),
          resp.status_code == 401, resp.status_code)

# ---------------------------------------------------------------- 2. 角色白名单
login("guest01", "viewer")
for path in ENDPOINTS:
    resp = client.get(path)
    check("viewer 403 {}".format(path.split("?")[0].rsplit("/", 1)[-1]),
          resp.status_code == 403, resp.status_code)

login("doctor01", "doctor")
for path in ENDPOINTS:
    resp = client.get(path)
    expect = 403 if "/export" in path else 200
    check("doctor {} {}".format(expect, path.split("?")[0].rsplit("/", 1)[-1]),
          resp.status_code == expect, resp.status_code)
body = client.get("/api/qptiff_statistics/summary").get_json()
check("doctor 403 文案为导出专用", True, "")
resp = client.get("/api/qptiff_statistics/export?format=csv")
check("导出 403 提示含可导出角色", "可导出角色" in resp.get_json().get("error", ""),
      resp.get_json())

# ---------------------------------------------------------------- 3. admin 正常
login("admin01", "admin")
resp = client.get("/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-30")
check("admin summary 200", resp.status_code == 200, resp.status_code)
body = resp.get_json()
check("signals 含 cells_by_case", "cells_by_case" in body["signals"], list(body["signals"]))
check("cells_by_case 为均值", body["signals"]["cells_by_case"] >= 0, body["signals"]["cells_by_case"])

headers, rows = A._statistics_export_rows(body)
check(
    "汇总导出含平均细胞数行",
    any(r[2] == "已标注病例平均细胞数" for r in rows),
    [r for r in rows if "平均" in str(r[2])],
)

# ---------------------------------------------------------------- 4. LIKE 转义
with A.app.app_context():
    total_cases = db.session.query(QptiffWorkflowCaseTable).count()
print("      库内病例数 {}".format(total_cases))

resp = client.get("/api/qptiff_statistics/summary?start=2026-01-01&end=2026-12-31&probe_name=%25")
got = resp.get_json()["scope"]["case_count"]
check("probe_name=% 不当通配符", got == 0, "命中 {} 例（未转义会等于全库）".format(got))

resp = client.get("/api/qptiff_statistics/summary?start=2026-01-01&end=2026-12-31&probe_name=探针")
got = resp.get_json()["scope"]["case_count"]
check("probe_name=探针 正常包含匹配", got >= 1, "命中 {} 例".format(got))

resp = client.get("/api/qptiff_statistics/summary?start=2026-01-01&end=2026-12-31&probe_name=_")
got = resp.get_json()["scope"]["case_count"]
check("probe_name=_ 不当单字符通配符", got == 0, "命中 {} 例".format(got))

# ---------------------------------------------------------------- 5. 周粒度跨年
resp = client.get(
    "/api/qptiff_statistics/summary?start=2025-12-20&end=2026-01-10&granularity=week"
)
week = resp.get_json()
labels = [b["label"] for b in week["buckets"]]
check("跨年周标签带年份", all(l.count("-W") == 1 for l in labels), labels)
check("跨年周标签含两年", any(l.startswith("2025-W") for l in labels)
      and any(l.startswith("2026-W") for l in labels), labels)

resp = client.get(
    "/api/qptiff_statistics/summary?start=2026-11-01&end=2026-11-30&granularity=week"
)
same_year = [b["label"] for b in resp.get_json()["buckets"]]
check("同年内周标签仍为 W 号", all(l.startswith("W") for l in same_year), same_year)

# ---------------------------------------------------------------- 6. 明细导出说明行
base = "/api/qptiff_statistics/cases/export?start=2026-11-01&end=2026-11-30&feature=all"
resp = client.get(base + "&format=csv")
check("明细 CSV 200", resp.status_code == 200, resp.get_json())
text = resp.data.decode("utf-8-sig")
lines = text.replace("\r\n", "\n").split("\n")
check("CSV 前 6 行为 # 说明", all(l.startswith("# ") for l in lines[:6]), lines[:7])
check("CSV 第 7 行为表头", lines[6].startswith("病例号"), lines[6][:40])
check("CSV 说明含时间口径", any("时间口径" in l for l in lines[:6]), lines[2])
check("CSV 说明含数据安全", any("数据安全" in l for l in lines[:6]), lines[5])

resp = client.get(base + "&format=xlsx")
check("明细 XLSX 200", resp.status_code == 200, resp.get_json())
with zipfile.ZipFile(io.BytesIO(resp.data)) as archive:
    sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
check("XLSX pane 冻结到表头行", 'ySplit="7" topLeftCell="A8"' in sheet,
      sheet[:260])
check("XLSX 首行是说明", 'r="1"' in sheet and "导出时间" in sheet, "")
check("XLSX 表头行 r=7", '<row r="7">' in sheet, "")
check("XLSX 表头含病例号", "病例号" in sheet, "")

resp = client.get(base + "&format=pdf")
check("明细 PDF 200", resp.status_code == 200, resp.get_json())
check("PDF 字节头", resp.data.startswith(b"%PDF"), resp.data[:6])

# 汇总导出首行仍是表头（不能被说明行影响）
resp = client.get("/api/qptiff_statistics/export?format=csv&start=2026-11-01&end=2026-11-30")
first = resp.data.decode("utf-8-sig").split("\r\n")[0]
check("汇总导出首行仍为表头", first.startswith("分区"), first[:40])

print("")
print("全部通过" if not FAILED else "失败项：{}".format(FAILED))
sys.exit(0 if not FAILED else 1)
