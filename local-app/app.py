from flask import Flask, render_template, request, jsonify , redirect, url_for, session, send_file
import os  
import json   
import hashlib
import gzip
import re
import base64
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from config import BaseConfig
from werkzeug.security import generate_password_hash, check_password_hash  
from utils.mask_generation import get_mask
from utils.mask_to_polygons_yolo import mask_to_polygons
from PIL import Image, ImageOps, ImageEnhance, ImageDraw
from utils.get_donet_results import get_donet_results
import numpy as np
import io
from io import BytesIO
import cv2
import requests
import time
import uuid
import zipfile
from threading import Lock
from functools import wraps
from sqlalchemy import inspect, text
from shapely.geometry import Polygon
from rtree import index as _index
try:
    import fitz
except ImportError:
    fitz = None

from models_tables import (
    db,
    AdminTable,
    UserTable,
    AwaitTable,
    RoleTable,
    UserRoleTable,
    AwaitRoleTable,
    QptiffUserTable,
    QptiffAwaitTable,
    QptiffWorkflowCaseTable,
    QptiffNotificationTable,
)
from models_tables import (
    QptiffAuditLog,
    QptiffAnnotationSnapshot,
    QptiffCaseRegionStat,
    QptiffCaseTimeEvent,
    QptiffReportArchive,
    QptiffProbeDict,
    QptiffProbeRule,
    QptiffProbeRuleHistory,
    QptiffCaseJudgement,
    QptiffAiRun,
    AUDIT_EXTRA_COLUMNS,
)
import audit_annotation
import audit_export
from utils.image_processor import ImageProcessor
from campus_proxy import register_campus_proxy_routes
from campus_network import campus_proxies
# import mimetypes
# # # 防止es6语法报错
# mimetypes.add_type("application/javascript", ".mjs", True)

app = Flask(__name__)  
logger = app.logger

# 会话密钥必须来自环境变量 / .env，禁止硬编码
_secret = os.environ.get("SECRET_KEY") or os.environ.get("FLASK_SECRET_KEY") or ""
if not _secret:
    if (os.environ.get("FLASK_ENV") or "").lower() == "production":
        raise RuntimeError(
            "缺少 SECRET_KEY：请在 .env 中设置 SECRET_KEY（可用 python -c \"import secrets; print(secrets.token_urlsafe(48))\" 生成）"
        )
    _secret = "dev-only-insecure-secret"
    logger.warning("SECRET_KEY 未配置，开发环境使用临时密钥；生产环境必须写入 .env")
app.secret_key = _secret
app.config.from_object(BaseConfig)
if _secret:
    app.config["SECRET_KEY"] = _secret
db.init_app(app)
image_processor = ImageProcessor()
MICROSERVICE_TIMEOUT = int(os.getenv("MICROSERVICE_TIMEOUT", "900"))
FLUORESCENCE_SERVICE_URL = os.getenv(
    "FLUORESCENCE_SERVICE_URL",
    "http://172.27.111.135:5202",
).rstrip("/")
SEGMENTATION_SERVICE_URL = os.getenv(
    "SEGMENTATION_SERVICE_URL",
    "http://172.27.111.135:15201",
).rstrip("/")
MODELSCOPE_API_URL = os.getenv(
    "MODELSCOPE_API_URL",
    "https://api-inference.modelscope.cn/v1/chat/completions",
)
MODELSCOPE_MODEL = os.getenv(
    "MODELSCOPE_MODEL",
    "Qwen/Qwen3.5-27B",
)

WORKFLOW_CJK_FONT = os.path.join(app.root_path, "static", "fonts", "STZHONGS.TTF")
if not os.path.exists(WORKFLOW_CJK_FONT):
    for candidate in (
        os.path.join(app.root_path, "static", "fonts", "hei.TTF"),
        os.path.join(app.root_path, "qptiff_workflow", "viewer", "hei.TTF"),
        os.path.join(app.root_path, "static", "fonts", "test.ttf"),
    ):
        if os.path.exists(candidate):
            WORKFLOW_CJK_FONT = candidate
            break

ROLE_LABELS = {
    "submitter": "送检人员",
    "doctor": "医生",
    "reviewer": "审核人员",
    "admin": "管理员",
}

ROLE_DESCRIPTIONS = {
    "submitter": "上传病历、提交送检单并查看进度",
    "doctor": "接收送检任务、完成判读并生成报告",
    "reviewer": "审核报告、签字并完成归档",
    "admin": "审批账户、维护基础配置",
}

ROLE_OPTIONS = [
    ("submitter", "送检人员"),
    ("doctor", "医生"),
    ("reviewer", "审核人员"),
    ("admin", "管理员"),
]

def normalize_role(role_code):
    if not role_code:
        return "submitter"
    role_code = role_code.strip().lower()
    if role_code == "user":
        return "submitter"
    return role_code if role_code in ROLE_LABELS else "submitter"


def get_role_label(role_code):
    return ROLE_LABELS.get(normalize_role(role_code), "送检人员")


def get_role_description(role_code):
    return ROLE_DESCRIPTIONS.get(normalize_role(role_code), "")


def _call_modelscope_ai(payload):
    token = os.environ.get("MODELSCOPE_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("MODELSCOPE_ACCESS_TOKEN is not configured")

    response = requests.post(
        MODELSCOPE_API_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=int(os.getenv("MODELSCOPE_TIMEOUT", "90")),
    )
    if response.status_code >= 400:
        raise RuntimeError(response.text[:1000] or f"HTTP {response.status_code}")
    return response.json()


def get_user_role(username):
    if not username:
        return None
    if db.session.query(AdminTable).filter_by(username=username).first():
        return "admin"
    role_code = UserRoleTable.get_role_code_by_username(username)
    if role_code:
        return normalize_role(role_code)
    if db.session.query(UserTable).filter_by(username=username).first():
        return "submitter"
    return None


def get_session_role():
    return normalize_role(session.get("role"))


def seed_default_roles():
    for role_code, role_name in ROLE_OPTIONS:
        role = db.session.query(RoleTable).filter_by(role_code=role_code).first()
        if not role:
            db.session.add(
                RoleTable(
                    role_code=role_code,
                    role_name=role_name,
                    role_desc=get_role_description(role_code),
                )
            )
    db.session.commit()


def _ensure_qptiff_user(username, password, role_code):
    """Create a workflow user if missing. Does not update existing passwords."""
    username = (username or "").strip()
    password = (password or "").strip()
    role_code = (role_code or "").strip()
    if not username or not password or not role_code:
        return False
    existing = QptiffUserTable.query.filter_by(username=username).first()
    if existing:
        return False
    db.session.add(
        QptiffUserTable(
            username=username,
            password=generate_password_hash(password),
            role_code=role_code,
        )
    )
    db.session.commit()
    logger.info("已创建工作流账号: %s (%s)", username, role_code)
    return True


def seed_qptiff_admin():
    username = os.getenv("QPTIFF_ADMIN_USERNAME", "qptiff_admin").strip() or "qptiff_admin"
    password = (os.getenv("QPTIFF_ADMIN_PASSWORD") or "").strip()
    if not password:
        logger.warning(
            "未设置 QPTIFF_ADMIN_PASSWORD，跳过管理员种子账号创建；请在 .env 中配置后重启"
        )
        return
    _ensure_qptiff_user(username, password, "admin")


def seed_qptiff_pilot_users():
    """Seed submitter/doctor/reviewer accounts for first deploy (create-if-missing)."""
    password = (os.getenv("QPTIFF_SEED_PASSWORD") or "").strip()
    if not password:
        logger.warning(
            "未设置 QPTIFF_SEED_PASSWORD，跳过 qptiff1/2/3 种子账号；请在 .env 中配置后重启"
        )
        return
    accounts = [
        (os.getenv("QPTIFF_SUBMITTER_USERNAME", "qptiff1"), "submitter"),
        (os.getenv("QPTIFF_DOCTOR_USERNAME", "qptiff2"), "doctor"),
        (os.getenv("QPTIFF_REVIEWER_USERNAME", "qptiff3"), "reviewer"),
    ]
    for username, role_code in accounts:
        _ensure_qptiff_user(username, password, role_code)


def ensure_qptiff_workflow_schema():
    inspector = inspect(db.engine)
    table_name = QptiffWorkflowCaseTable.__tablename__
    if table_name in inspector.get_table_names():
        existing_columns = {column["name"] for column in inspector.get_columns(table_name)}
        required_columns = {
            "assigned_doctor_username": "VARCHAR(45)",
            "assigned_reviewer_username": "VARCHAR(45)",
            "probe_name": "VARCHAR(256)",
            "probe_type": "VARCHAR(64)",
            "probe_normal_signal": "VARCHAR(64)",
            "workflow_pdf_path": "VARCHAR(512)",
            "reject_reason": "TEXT",
            "history_json": "TEXT",
        }
        for column_name, column_type in required_columns.items():
            if column_name not in existing_columns:
                db.session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"))
        db.session.commit()

    if QptiffNotificationTable.__tablename__ not in inspector.get_table_names():
        try:
            QptiffNotificationTable.__table__.create(db.engine, checkfirst=True)
        except Exception as err:
            print("创建消息通知表失败:", err)


# ---------------------------------------------------------------------------
# 审计与查询统计：建表 / 补列 / 不可篡改触发器 / 启动自检
# 设计见 docx/审计与查询统计方案-待审核.md §3、§6、§8.1
# ---------------------------------------------------------------------------

AUDIT_MODELS = (
    QptiffAuditLog,
    QptiffAnnotationSnapshot,
    QptiffCaseRegionStat,
    QptiffCaseTimeEvent,
    QptiffReportArchive,
    QptiffProbeDict,
    QptiffProbeRule,
    QptiffProbeRuleHistory,
    QptiffCaseJudgement,
    QptiffAiRun,
)

# 只追加表：禁止 UPDATE / DELETE
AUDIT_IMMUTABLE_TABLES = (
    "qptiff_audit_log",
    "qptiff_case_time_event",
    "qptiff_report_archive",
)

CASE_AUDIT_COLUMNS = {
    "submitted_at": "DATETIME(6) NULL",
    "detected_at": "DATETIME(6) NULL",
    "report_submitted_at": "DATETIME(6) NULL",
    "review_archived_at": "DATETIME(6) NULL",
    "software_version": "VARCHAR(64) NULL",
    "model_version": "VARCHAR(128) NULL",
}


def _audit_trigger_name(table_name, event):
    return f"trg_{table_name}_no_{event.lower()}"


def _existing_trigger_names():
    rows = db.session.execute(
        text(
            "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
            "WHERE TRIGGER_SCHEMA = DATABASE()"
        )
    ).fetchall()
    return {row[0] for row in rows}


def _ensure_audit_triggers():
    existing = _existing_trigger_names()
    failed = []
    for table_name in AUDIT_IMMUTABLE_TABLES:
        for event in ("UPDATE", "DELETE"):
            name = _audit_trigger_name(table_name, event)
            if name in existing:
                continue
            sql = (
                f"CREATE TRIGGER {name} BEFORE {event} ON {table_name} "
                f"FOR EACH ROW SIGNAL SQLSTATE '45000' "
                f"SET MESSAGE_TEXT = '{table_name} is append-only'"
            )
            try:
                db.session.execute(text(sql))
                db.session.commit()
                logger.info("审计触发器已创建: %s", name)
            except Exception as err:  # 权限不足等，交由自检统一拒绝启动
                db.session.rollback()
                logger.error("审计触发器创建失败 %s: %s", name, err)
                failed.append(name)
    return failed


def _can_write_table_as_current_user(table_name):
    """判断当前数据库账号对该表是否有 UPDATE / DELETE 权限。

    MySQL 8 的 information_schema.TRIGGERS 只对持有 TRIGGER 权限的账号可见，
    受限账号（如 qptiff_app）查不到触发器。此时以「账号无写权限」作为权限层已生效的证据。
    """
    try:
        rows = db.session.execute(text("SHOW GRANTS")).fetchall()
    except Exception as err:
        logger.warning("读取数据库授权失败，按有写权限处理: %s", err)
        return True
    target = f"`{table_name}`".upper()
    for row in rows:
        grant = str(row[0]).upper()
        if "ALL PRIVILEGES ON *.*" in grant:
            return True
        if "UPDATE" in grant or "DELETE" in grant:
            if "ON `CELL`.*" in grant or "ON *.*" in grant:
                return True
            if target in grant:
                return True
    return False


def _assert_audit_triggers():
    existing = _existing_trigger_names()
    missing_tables = [
        table_name
        for table_name in AUDIT_IMMUTABLE_TABLES
        if any(
            _audit_trigger_name(table_name, event) not in existing
            for event in ("UPDATE", "DELETE")
        )
    ]
    if not missing_tables:
        logger.info("审计触发器自检通过（%d 个）", len(AUDIT_IMMUTABLE_TABLES) * 2)
        return

    message = (
        "审计防篡改未生效：以下表触发器缺失且当前账号有写权限 -> "
        + ", ".join(missing_tables)
    )
    logger.critical(message)
    raise RuntimeError(message)


def _ensure_columns(table_name, columns):
    """幂等给指定表补列。只执行 ADD COLUMN，不删不改不改数据。"""
    existing = {c["name"] for c in inspect(db.engine).get_columns(table_name)}
    added = []
    for column_name, column_type in columns.items():
        if column_name in existing:
            continue
        try:
            db.session.execute(
                text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")
            )
            db.session.commit()
            added.append(column_name)
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            logger.warning(
                "表 %s 补列 %s 失败（应用账号通常无 DDL 权限，需运维执行 DDL）: %s",
                table_name,
                column_name,
                exc,
            )
    if added:
        logger.info("表 %s 补列: %s", table_name, ", ".join(added))
    return added


def ensure_audit_schema():
    """建审计表、补病例表列、建不可篡改触发器并自检。幂等，可重复执行。"""
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())

    for model in AUDIT_MODELS:
        if model.__tablename__ in existing_tables:
            continue
        try:
            model.__table__.create(db.engine, checkfirst=True)
            logger.info("审计表已创建: %s", model.__tablename__)
        except Exception as exc:  # noqa: BLE001
            # 应用账号（qptiff_app）没有 CREATE 权限，DDL 由运维用 root 执行。
            # 这里绝不能抛出去：建表失败不应让整个服务起不来。
            db.session.rollback()
            logger.warning(
                "审计表 %s 建表失败（应用账号通常无 DDL 权限，需运维执行 DDL）: %s",
                model.__tablename__,
                exc,
            )

    for extra_table, extra_columns in AUDIT_EXTRA_COLUMNS.items():
        if extra_table in existing_tables:
            _ensure_columns(extra_table, extra_columns)

    case_table = QptiffWorkflowCaseTable.__tablename__
    if case_table in existing_tables:
        existing_columns = {c["name"] for c in inspector.get_columns(case_table)}
        added = []
        for column_name, column_type in CASE_AUDIT_COLUMNS.items():
            if column_name in existing_columns:
                continue
            db.session.execute(
                text(f"ALTER TABLE {case_table} ADD COLUMN {column_name} {column_type}")
            )
            added.append(column_name)
        if added:
            db.session.commit()
            logger.info("病例表补列: %s", ", ".join(added))
        # submitted_at 回填（幂等，只补空值）
        db.session.execute(
            text(
                f"UPDATE {case_table} SET submitted_at = created_at "
                "WHERE submitted_at IS NULL"
            )
        )
        db.session.commit()

    # 触发器只由具备写权限的高权限账号（运维 root）维护：
    # 受限账号既看不到 information_schema.TRIGGERS，也没有创建触发器所需的 SUPER，
    # 强行创建只会刷 1419 错误。此时权限层（无 UPDATE/DELETE 授权）已构成防护。
    writable_tables = [
        table_name
        for table_name in AUDIT_IMMUTABLE_TABLES
        if _can_write_table_as_current_user(table_name)
    ]
    if not writable_tables:
        logger.info(
            "当前数据库账号对审计表无 UPDATE/DELETE 权限，权限层已生效，"
            "跳过触发器创建与自检"
        )
        return

    _ensure_audit_triggers()
    _assert_audit_triggers()


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _isoformat_utc(dt):
    """Serialize naive UTC datetimes with Z so browsers convert correctly."""
    utc_dt = _as_utc(dt)
    if utc_dt is None:
        return ""
    return utc_dt.isoformat().replace("+00:00", "Z")


def _create_notification(case_id, recipient_username, sender_username, role_code, type_, title, message):
    if not recipient_username:
        return
    try:
        notif = QptiffNotificationTable(
            case_id=case_id,
            recipient_username=recipient_username,
            sender_username=sender_username or "system",
            role_code=role_code or "",
            type=type_,
            title=title,
            message=message,
            is_read=False,
            created_at=datetime.utcnow(),
        )
        db.session.add(notif)
    except Exception as exc:
        print("创建通知提示失败:", exc)


def _append_case_history(case_row, actor_username, action, note=""):
    history = _json_loads_safe(case_row.history_json, default=[])
    if not isinstance(history, list):
        history = []
    history.append({
        "actor": actor_username,
        "action": action,
        "note": note,
        "timestamp": _isoformat_utc(datetime.utcnow()),
    })
    case_row.history_json = json.dumps(history, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 审计与查询统计 P2：审计写入 / 时点事件
# 设计见 docx/审计与查询统计方案-待审核.md §3.4、§4、§5.3
# ---------------------------------------------------------------------------

APP_VERSION = (os.environ.get("APP_VERSION") or "").strip() or "dev"
APP_GIT_COMMIT = (os.environ.get("GIT_COMMIT") or "").strip()
DEFAULT_MODEL_VERSION = (os.environ.get("MODEL_VERSION") or "").strip()
DEFAULT_MODEL_CHECKSUM = (os.environ.get("MODEL_CHECKSUM") or "").strip()

# 单条审计前后值上限；超限只保留哈希与长度，避免大几何撑爆审计表
AUDIT_JSON_MAX_CHARS = 20000

# 本地时区偏移（UTC+8）：统一入口，避免各处硬编码
LOCAL_TZ_OFFSET_HOURS = int(os.environ.get("QPTIFF_TZ_OFFSET", "8") or 8)
LOCAL_SHIFT = timedelta(hours=LOCAL_TZ_OFFSET_HOURS)
LOCAL_TZ = timezone(LOCAL_SHIFT)

TIME_TYPE_LABELS = {
    "submit": "送检",
    "detect": "检测完成",
    "report_submit": "提交报告",
    "review_archive": "审核归档",
}

CASE_TIME_COLUMNS = {
    "submit": "submitted_at",
    "detect": "detected_at",
    "report_submit": "report_submitted_at",
    "review_archive": "review_archived_at",
}

# 只有归档后的正式报告下载才计入 report_download（方案 §2 第 21 条）
REPORT_DOWNLOAD_AUDITED_STATUS = "reviewed"


def _software_version():
    """软件版本：构建时注入 APP_VERSION / GIT_COMMIT，缺省 dev。"""
    version = APP_VERSION
    if APP_GIT_COMMIT and APP_GIT_COMMIT.lower() not in {"unknown", "dev"}:
        version = "{}+{}".format(APP_VERSION, APP_GIT_COMMIT)
    return version[:64]


def _request_actor_ip():
    forwarded = request.headers.get("X-Forwarded-For") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.headers.get("X-Real-IP") or request.remote_addr or "")[:64]


def _audit_actor_snapshot():
    """操作人快照：用户名、user_id、角色、IP、UA。

    角色取操作当时的库内值，人员后续改角色不会污染历史记录的语义。
    """
    username = session.get("qptiff_username") or session.get("username") or ""
    role_code = get_qptiff_session_role() or (session.get("role") or "")
    user_id = None
    if username:
        row = QptiffUserTable.query.filter_by(username=username).first()
        if row:
            user_id = row.user_id
            role_code = row.role_code or role_code
    return {
        "username": username,
        "user_id": user_id,
        "role": role_code or "",
        "ip": _request_actor_ip(),
        "user_agent": (request.headers.get("User-Agent") or "")[:256],
    }


def _audit_json(payload):
    """序列化审计前后值；超过上限时降级为哈希摘要。"""
    if payload is None:
        return None
    try:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        raw = json.dumps({"_repr": str(payload)}, ensure_ascii=False)
    if len(raw) > AUDIT_JSON_MAX_CHARS:
        return json.dumps(
            {
                "_truncated": True,
                "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                "chars": len(raw),
            },
            ensure_ascii=False,
        )
    return raw


def _write_audit(case_row, category, action, target_type=None, target_id=None,
                 before=None, after=None, summary="", reason="",
                 occurred_at=None, batch_id=None, actor=None, source="live",
                 model_version=None, model_checksum=None):
    """写一条审计记录（只 INSERT）。

    审计与业务操作共用同一事务：flush 失败会抛出异常，调用方事务回滚，
    从而保证「没有审计记录的操作不会真正落库」。
    """
    actor = actor or _audit_actor_snapshot()
    now = datetime.utcnow()
    row = QptiffAuditLog(
        case_id=int(case_row.case_id) if case_row is not None and case_row.case_id else 0,
        pathology_no=((getattr(case_row, "pathology_no", None) or "")[:128] or None),
        category=(category or "")[:32],
        action=(action or "")[:64],
        target_type=((target_type or "")[:32] or None),
        target_id=(str(target_id)[:128] if target_id is not None else None),
        before_json=_audit_json(before),
        after_json=_audit_json(after),
        change_summary=((summary or "")[:512] or None),
        reason=(reason or None),
        operator_username=((actor.get("username") or "system")[:45]),
        operator_user_id=actor.get("user_id"),
        operator_role=((actor.get("role") or "")[:32] or None),
        actor_ip=actor.get("ip"),
        user_agent=actor.get("user_agent"),
        software_version=_software_version(),
        model_version=(model_version or DEFAULT_MODEL_VERSION or None),
        model_checksum=(model_checksum or DEFAULT_MODEL_CHECKSUM or None),
        occurred_at=occurred_at or now,
        recorded_at=now,
        source=source,
        batch_id=batch_id,
    )
    db.session.add(row)
    db.session.flush()
    return row


def _record_case_time(case_row, time_type, event_at=None, reason="", event_kind="confirm",
                      supersedes_event_id=None, actor=None, apply_to_case=True):
    """写业务时点事件，并同步病例表物化列。

    - confirm：只在物化列为空时写入，重复提交不会覆盖首次时间
    - correct：必须带原因，追加一条更正事件，原事件保留
    """
    actor = actor or _audit_actor_snapshot()
    when = event_at or datetime.utcnow()
    label = TIME_TYPE_LABELS.get(time_type, time_type)

    before_payload = None
    if event_kind == "correct":
        if not (reason or "").strip():
            raise ValueError("时点更正必须填写原因")
        previous = None
        if supersedes_event_id:
            previous = QptiffCaseTimeEvent.query.get(supersedes_event_id)
        if previous is None:
            previous = (
                QptiffCaseTimeEvent.query
                .filter_by(case_id=case_row.case_id, time_type=time_type, event_kind="confirm")
                .order_by(QptiffCaseTimeEvent.event_id.desc())
                .first()
            )
        if previous is None:
            raise ValueError("该时点尚无确认记录，无法更正")
        supersedes_event_id = previous.event_id
        before_payload = {
            "event_id": previous.event_id,
            "event_at": _isoformat_utc(previous.event_at),
        }

    event = QptiffCaseTimeEvent(
        case_id=case_row.case_id,
        time_type=time_type,
        event_kind=event_kind,
        event_at=when,
        reason=(reason or None),
        supersedes_event_id=supersedes_event_id,
        operator_username=((actor.get("username") or "system")[:45]),
        created_at=datetime.utcnow(),
    )
    db.session.add(event)
    db.session.flush()

    column = CASE_TIME_COLUMNS.get(time_type)
    if apply_to_case and column:
        if event_kind == "confirm":
            if not getattr(case_row, column, None):
                setattr(case_row, column, when)
        else:
            setattr(case_row, column, when)

    if event_kind == "confirm":
        summary = "确认{}时间 {}".format(label, _isoformat_utc(when))
    else:
        summary = "更正{}时间：{} -> {}".format(
            label,
            (before_payload or {}).get("event_at", ""),
            _isoformat_utc(when),
        )

    _write_audit(
        case_row,
        "time",
        "time_confirm" if event_kind == "confirm" else "time_correct",
        target_type="time",
        target_id=time_type,
        before=before_payload,
        after={"time_type": time_type, "event_at": _isoformat_utc(when)},
        summary=summary,
        reason=reason,
        occurred_at=when,
        actor=actor,
    )
    return event


def _case_audit_snapshot(case_row):
    """审计用的病例关键字段快照（不含大型 JSON 与历史列表）。"""
    if case_row is None:
        return None
    return {
        "case_id": case_row.case_id,
        "status": case_row.status or "",
        "pathology_no": case_row.pathology_no or "",
        "patient_name": case_row.patient_name or "",
        "sample_id": case_row.sample_id or "",
        "probe_name": case_row.probe_name or "",
        "probe_type": case_row.probe_type or "",
        "probe_normal_signal": case_row.probe_normal_signal or "",
        "submitter_username": case_row.submitter_username or "",
        "assigned_doctor_username": case_row.assigned_doctor_username or "",
        "assigned_reviewer_username": case_row.assigned_reviewer_username or "",
        "qptiff_name": case_row.qptiff_name or "",
        "qptiff_md5": case_row.qptiff_md5 or "",
        "workflow_pdf_path": case_row.workflow_pdf_path or "",
    }


def _signature_audit_snapshot(signature):
    """签名快照：文件名、路径、时间与内容哈希，不落 base64 原文。"""
    if not signature:
        return None
    data_url = signature.get("dataUrl") or ""
    file_path = signature.get("filePath") or ""
    file_sha256 = None
    if file_path.startswith("/static/"):
        file_sha256 = _file_sha256(os.path.join(app.root_path, file_path.lstrip("/")))
    return {
        "fileName": signature.get("fileName") or "",
        "filePath": file_path,
        "updatedAt": signature.get("updatedAt"),
        "hasDataUrl": bool(data_url),
        "fileSha256": file_sha256,
        "dataUrlSha256": hashlib.sha256(data_url.encode("utf-8")).hexdigest() if data_url else None,
    }


def _file_sha256(abs_path):
    """计算文件 SHA256；不可读时返回 None。"""
    try:
        digest = hashlib.sha256()
        with open(abs_path, "rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _parse_iso_datetime(value):
    """解析前端传入的 ISO 时间；带时区一律折算成 UTC naive（与库内口径一致）。"""
    text_value = (value or "").strip()
    if not text_value:
        return None
    try:
        parsed = datetime.fromisoformat(text_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _latest_report_archive(case_id):
    return (
        QptiffReportArchive.query
        .filter_by(case_id=case_id)
        .order_by(QptiffReportArchive.id.desc())
        .first()
    )


def _register_report_archive(case_row, pdf_sha256, file_size, audit_id=None, actor=None):
    """登记报告归档（只追加）。单文件模式下每次生成/盖章都记一条，is_final 恒 1。"""
    if not pdf_sha256:
        return None
    actor = actor or _audit_actor_snapshot()
    row = QptiffReportArchive(
        case_id=case_row.case_id,
        pdf_sha256=pdf_sha256,
        file_size=file_size,
        archived_at=datetime.utcnow(),
        archived_by=(actor.get("username") or "system")[:45],
        audit_id=audit_id,
        is_final=1,
    )
    db.session.add(row)
    db.session.flush()
    return row


def get_qptiff_session_role():
    return normalize_role(session.get("qptiff_role"))


def require_qptiff_login():
    return bool(session.get("qptiff_username"))


# 统计报表导出默认只给管理员；可用环境变量放开给医生/审核人
STAT_EXPORT_ROLES = {
    item.strip().lower()
    for item in (os.environ.get("STAT_EXPORT_ROLES") or "admin").split(",")
    if item.strip()
}


STAT_VIEW_ROLES = {"admin", "doctor", "reviewer"}


def require_roles(allowed, message=None):
    """接口级角色校验装饰器：未登录 401，角色不在白名单 403。

    用法：写在 @app.route 之下、视图函数之上，视图内不再手写 denied 分支。
    """
    allowed_roles = {str(item).strip().lower() for item in allowed if str(item).strip()}
    deny_text = message or "当前角色无权访问该接口"

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if not require_qptiff_login():
                return jsonify({"error": "Unauthorized"}), 401
            if get_qptiff_session_role() not in allowed_roles:
                return jsonify({"error": deny_text}), 403
            return func(*args, **kwargs)

        return wrapper

    return decorator


STAT_VIEW = require_roles(STAT_VIEW_ROLES, "当前角色无权查看统计报表")
STAT_EXPORT = require_roles(
    STAT_EXPORT_ROLES,
    "当前角色无权导出统计报表（可导出角色：{}）".format(
        "、".join(sorted(STAT_EXPORT_ROLES))
    ),
)


def _json_loads_safe(raw, default=None):
    if default is None:
        default = {}
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
        return parsed if (isinstance(parsed, (dict, list))) else default
    except Exception:
        return default


def _serialize_workflow_case(case_row):
    if not case_row:
        return None
    return {
        "case_id": case_row.case_id,
        "submitter_username": case_row.submitter_username,
        "assigned_doctor_username": case_row.assigned_doctor_username or "",
        "assigned_reviewer_username": case_row.assigned_reviewer_username or "",
        "pathology_no": case_row.pathology_no or "",
        "patient_name": case_row.patient_name or "",
        "gender": case_row.gender or "",
        "age": case_row.age or "",
        "outpatient_no": case_row.outpatient_no or "",
        "bed_no": case_row.bed_no or "",
        "sample_id": case_row.sample_id or "",
        "probe_name": case_row.probe_name or "",
        "probe_type": case_row.probe_type or "",
        "probe_normal_signal": case_row.probe_normal_signal or "",
        "submit_doctor": case_row.submit_doctor or "",
        "medical_pdf_name": case_row.medical_pdf_name or "",
        "medical_pdf_fields": _json_loads_safe(case_row.medical_pdf_fields_json),
        "workflow_pdf_path": case_row.workflow_pdf_path or "",
        "qptiff_name": case_row.qptiff_name or "",
        "qptiff_md5": case_row.qptiff_md5 or "",
        "qptiff_meta": _json_loads_safe(case_row.qptiff_meta_json),
        "signatures": _json_loads_safe(case_row.signatures_json),
        "reject_reason": case_row.reject_reason or "",
        "history": _json_loads_safe(case_row.history_json, default=[]),
        "status": case_row.status or "submitted",
        "created_at": _isoformat_utc(case_row.created_at),
        "updated_at": _isoformat_utc(case_row.updated_at),
        "submitted_at": _isoformat_utc(case_row.submitted_at),
        "detected_at": _isoformat_utc(case_row.detected_at),
        "report_submitted_at": _isoformat_utc(case_row.report_submitted_at),
        "review_archived_at": _isoformat_utc(case_row.review_archived_at),
        "software_version": case_row.software_version or "",
        "model_version": case_row.model_version or "",
    }


def _get_latest_workflow_case():
    return QptiffWorkflowCaseTable.query.order_by(QptiffWorkflowCaseTable.case_id.desc()).first()


def _workflow_case_query_for_current_user():
    role_code = get_qptiff_session_role()
    username = session.get("qptiff_username")
    query = QptiffWorkflowCaseTable.query
    if role_code == "submitter":
        return query.filter_by(submitter_username=username)
    if role_code == "doctor":
        return query.filter_by(assigned_doctor_username=username)
    if role_code == "reviewer":
        # 退回给医生后，从审核工作台移除；医生重新转交后 status 会回到 assigned_reviewer
        return query.filter_by(assigned_reviewer_username=username).filter(
            QptiffWorkflowCaseTable.status != "rejected_to_doctor"
        )
    if role_code == "admin":
        return query
    return query.filter(text("1=0"))


def _get_workflow_case_for_current_user(case_id=None):
    query = _workflow_case_query_for_current_user()
    if case_id:
        return query.filter_by(case_id=case_id).first()
    return query.order_by(QptiffWorkflowCaseTable.case_id.desc()).first()


def _get_workflow_signature_payload(case_row):
    case_data = _serialize_workflow_case(case_row)
    signatures = case_data.get("signatures") if case_data else {}
    return {
        "case": case_data,
        "signatures": signatures or {},
    }


def _save_workflow_signature_file(role_code, signature, case_key):
    data_url = signature.get("dataUrl") or ""
    match = re.match(r"^data:image/(png|jpeg|jpg);base64,(.+)$", data_url, re.IGNORECASE)
    if not match:
        return signature

    ext = "jpg" if match.group(1).lower() in {"jpg", "jpeg"} else "png"
    safe_role = re.sub(r"[^a-zA-Z0-9_-]+", "_", role_code)
    safe_key = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(case_key or int(time.time() * 1000)))
    file_name = f"{safe_key}_{safe_role}_{int(time.time() * 1000)}.{ext}"
    relative_dir = os.path.join("uploads", "qptiff_workflow_signatures")
    absolute_dir = os.path.join(app.root_path, "static", relative_dir)
    os.makedirs(absolute_dir, exist_ok=True)
    file_path = os.path.join(absolute_dir, file_name)
    with open(file_path, "wb") as target:
        target.write(base64.b64decode(match.group(2)))

    return {
        **signature,
        "filePath": f"/static/uploads/qptiff_workflow_signatures/{file_name}",
    }


def _load_workflow_signature_image(signature):
    if not signature:
        return None
    file_path = normalize_pdf_value(signature.get("filePath"))
    if file_path.startswith("/static/"):
        abs_path = os.path.join(app.root_path, file_path.lstrip("/"))
        if os.path.exists(abs_path):
            try:
                with open(abs_path, "rb") as source:
                    return source.read()
            except Exception:
                pass
    data_url = signature.get("dataUrl") or ""
    match = re.match(r"^data:image/(png|jpeg|jpg);base64,(.+)$", data_url, re.IGNORECASE)
    if not match:
        return None
    try:
        return base64.b64decode(match.group(2))
    except Exception:
        return None


def _workflow_report_file_name(case_id):
    return f"qptiff_workflow_case_{case_id}.pdf"


def _workflow_report_public_path(case_id):
    abs_path = _workflow_report_abs_path(case_id)
    rel = os.path.relpath(abs_path, os.path.join(app.root_path, "static")).replace("\\", "/")
    return f"/static/{rel}"


def _workflow_report_abs_path(case_id):
    """Prefer the on-disk PDF if present; default to the doctor-transfer path."""
    primary = os.path.join(
        app.root_path,
        "static",
        "uploads",
        "workflow_reports",
        f"case_{case_id}_report.pdf",
    )
    legacy = os.path.join(
        app.root_path,
        "static",
        "uploads",
        "qptiff_workflow_reports",
        _workflow_report_file_name(case_id),
    )
    if os.path.exists(primary):
        return primary
    if os.path.exists(legacy):
        return legacy
    return primary


def _save_workflow_report_pdf(case_row, trigger="自动生成"):
    pdf_bytes = _build_workflow_report_pdf(case_row)
    abs_path = _workflow_report_abs_path(case_row.case_id)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "wb") as target:
        target.write(pdf_bytes)
    case_row.workflow_pdf_path = _workflow_report_public_path(case_row.case_id)

    # 落盘即登记哈希并写审计（方案 §5.4）。case_id 尚未生成时跳过，由调用方补记。
    if case_row.case_id:
        pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        audit_row = _write_audit(
            case_row, "report", "report_generate",
            target_type="report", target_id="workflow_pdf",
            after={
                "pdf_sha256": pdf_sha256,
                "file_size": len(pdf_bytes),
                "path": case_row.workflow_pdf_path,
            },
            summary="生成报告 PDF（{}）".format(trigger),
        )
        _register_report_archive(case_row, pdf_sha256, len(pdf_bytes), audit_id=audit_row.audit_id)
    return case_row.workflow_pdf_path


def _update_existing_pdf_with_signature(case_row, role_code):
    if fitz is None:
        return False
    abs_path = _workflow_report_abs_path(case_row.case_id)
    if not os.path.exists(abs_path):
        return False
    try:
        signatures = _json_loads_safe(case_row.signatures_json)
        sig = signatures.get(role_code)
        if not sig:
            return True
        sig_bytes = _load_workflow_signature_image(sig)
        if not sig_bytes:
            return True

        doc = fitz.open(abs_path)
        # Prefer exact column labels from jsPDF; avoid short ambiguous matches first.
        role_labels = {
            "submitter": ["送检人员:", "送检人员"],
            "doctor": ["医生:", "医生"],
            "reviewer": ["审核人员:", "审核人员"],
        }
        labels = role_labels.get(role_code, ["审核人员:", "审核人员"])

        target_page = None
        target_rect = None

        for page in reversed(doc):
            for label in labels:
                rects = page.search_for(label)
                if rects:
                    target_page = page
                    target_rect = rects[-1]
                    break
            if target_rect:
                break

        if target_page and target_rect:
            # 签名画在标签下方，贴合前端 jsPDF 三列签名排版
            box = fitz.Rect(
                target_rect.x0,
                target_rect.y1 + 2,
                target_rect.x0 + 90,
                target_rect.y1 + 42,
            )
            target_page.insert_image(box, stream=sig_bytes, keep_proportion=True, overlay=True)
        else:
            page = doc[-1]
            page_w = page.rect.width
            page_h = page.rect.height
            box = fitz.Rect(page_w - 200, page_h - 90, page_w - 30, page_h - 20)
            page.insert_image(box, stream=sig_bytes, keep_proportion=True, overlay=True)

        temp_path = abs_path + ".tmp.pdf"
        doc.save(temp_path)
        doc.close()
        os.replace(temp_path, abs_path)
        case_row.workflow_pdf_path = _workflow_report_public_path(case_row.case_id)

        # 盖章后重新计算哈希并登记，用于事后校验文件是否被替换（方案 §5.4）
        if case_row.case_id:
            pdf_sha256 = _file_sha256(abs_path)
            audit_row = _write_audit(
                case_row, "signature", "signature_apply_pdf",
                target_type="report", target_id="workflow_pdf",
                after={
                    "role": role_code,
                    "pdf_sha256": pdf_sha256,
                    "path": case_row.workflow_pdf_path,
                },
                summary="{}签名写入报告 PDF".format(role_code),
            )
            if pdf_sha256:
                _register_report_archive(
                    case_row, pdf_sha256, os.path.getsize(abs_path), audit_id=audit_row.audit_id
                )
        return True
    except Exception as exc:
        print("更新已有 PDF 签名失败:", exc)
        return False


def _build_workflow_report_pdf(case_row):
    if fitz is None:
        raise RuntimeError("PyMuPDF is not installed")

    case = _serialize_workflow_case(case_row) or {}
    signatures = case.get("signatures") or {}
    page_width = 595
    page_height = 842
    margin = 40
    left = margin
    right = page_width - margin
    y = 42
    line_gap = 18

    doc = fitz.open()
    page = doc.new_page(width=page_width, height=page_height)

    def text_kwargs(size=10.5, color=(0, 0, 0)):
        return {
            "fontsize": size,
            "fontname": "china-s",
            "color": color,
        }

    def textbox_kwargs(size=10.5, color=(0, 0, 0), align=0):
        kwargs = text_kwargs(size=size, color=color)
        kwargs["align"] = align
        return kwargs

    def ensure_page(height=80):
        nonlocal page, y
        if y + height > page_height - 48:
            page = doc.new_page(width=page_width, height=page_height)
            y = 42
            page.insert_textbox(
                fitz.Rect(left, 22, right, 44),
                "审核归档报告",
                **textbox_kwargs(size=17, align=1),
            )
            y = 54

    def draw_title():
        nonlocal y
        page.insert_textbox(
            fitz.Rect(left, 20, right, 42),
            "审核归档报告",
            **textbox_kwargs(size=18, align=1),
        )
        page.insert_textbox(
            fitz.Rect(left, 46, right, 64),
            "Qptiff Workflow",
            **textbox_kwargs(size=11, align=1),
        )
        y = 78

    def draw_text(label, value):
        nonlocal y
        ensure_page(line_gap + 4)
        page.insert_text(
            (left, y),
            f"{label}: {value or ''}",
            **text_kwargs(size=10.5),
        )
        y += line_gap

    def draw_box(title, signature, placeholder):
        nonlocal y
        ensure_page(92)
        box_top = y + 2
        page.insert_text((left, box_top), f"{title}：", **text_kwargs(size=11))
        box = fitz.Rect(left + 80, box_top - 8, right, box_top + 58)
        sig_bytes = _load_workflow_signature_image(signature)
        if sig_bytes:
            page.insert_image(box, stream=sig_bytes, keep_proportion=True, overlay=True)
        else:
            page.insert_textbox(
                box,
                placeholder,
                **textbox_kwargs(size=11, color=(0.62, 0.64, 0.68), align=1),
            )
        y = box.y1 + 18

    draw_title()
    page.insert_text((left, y), "一、病例信息", **text_kwargs(size=12))
    y += 20
    draw_text("病例编号", case.get("case_id"))
    draw_text("患者姓名", case.get("patient_name") or "未填写")
    draw_text("性别", case.get("gender") or "未填写")
    draw_text("年龄", case.get("age") or "未填写")
    draw_text("门诊号", case.get("outpatient_no") or "未填写")
    draw_text("床号", case.get("bed_no") or "未填写")
    probe_text = case.get("probe_name") or "未填写"
    if case.get("probe_type") or case.get("probe_normal_signal"):
        probe_text = (
            f"{probe_text}（{case.get('probe_type') or '-'}，"
            f"正常信号：{case.get('probe_normal_signal') or '-'}）"
        )
    draw_text("探针名称", probe_text)
    draw_text("送检账号", case.get("submitter_username") or case.get("submit_doctor") or "未填写")
    draw_text("分配医生", case.get("assigned_doctor_username") or "未填写")
    draw_text("审核人员", case.get("assigned_reviewer_username") or "未分配")
    draw_text("qptiff 文件", case.get("qptiff_name") or "未填写")
    draw_text("状态", case.get("status") or "submitted")
    y += 10

    page.insert_text((left, y), "二、签字确认", **text_kwargs(size=12))
    y += 20
    draw_box("送检人员", signatures.get("submitter"), "尚未上传电子签名")
    draw_box("医生", signatures.get("doctor"), "尚未上传电子签名")
    draw_box("审核人员", signatures.get("reviewer"), "尚未上传电子签名")

    return doc.tobytes()


def extract_pdf_text(pdf_bytes):
    if fitz is None:
        raise RuntimeError("PyMuPDF is not installed")
    if not pdf_bytes:
        return ""
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        pages = []
        for page in document:
            pages.append(page.get_text("text"))
    return "\n".join(pages)


def normalize_pdf_value(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip(" ：:;；\t\r\n")


def match_pdf_field(patterns, text):
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            return normalize_pdf_value(match.group(1))
    return ""


def parse_medical_pdf_fields(text):
    normalized_text = text.replace("\x00", "")
    compact_text = re.sub(r"[ \t\u3000]+", " ", normalized_text)
    field_patterns = {
        "pathologyNo": [
            r"病理号[:：]\s*([^\n\r]+)",
            r"病理编号[:：]\s*([^\n\r]+)",
        ],
        "patientName": [
            r"姓名[:：]\s*([^\n\r]+)",
            r"患者姓名[:：]\s*([^\n\r]+)",
        ],
        "gender": [
            r"性别[:：]\s*([^\n\r]+)",
        ],
        "age": [
            r"年龄[:：]\s*([^\n\r]+)",
        ],
        "outpatientNo": [
            r"门诊号[:：]\s*([^\n\r]+)",
            r"门诊编号[:：]\s*([^\n\r]+)",
        ],
        "bedNo": [
            r"床号[:：]\s*([^\n\r]+)",
            r"床位号[:：]\s*([^\n\r]+)",
        ],
    }
    fields = {}
    for key, patterns in field_patterns.items():
        fields[key] = match_pdf_field(patterns, compact_text)
    fields["sampleId"] = fields.get("pathologyNo", "")
    fields["rawText"] = normalized_text
    return fields

register_campus_proxy_routes(app)

with app.app_context():  # 创建不存在数据库表, 需要放在类定义之后
    try:  
        db.create_all()  
        ensure_qptiff_workflow_schema()
        seed_default_roles()
        seed_qptiff_admin()
        seed_qptiff_pilot_users()
    except Exception as e:  
        print(f"Error occurred: {e}")  

# 审计 schema 单独处理：触发器缺失等同于没有防篡改，必须阻断启动
with app.app_context():
    ensure_audit_schema()

@app.route('/')  
def index():
    if 'username' in session:  
        return redirect(url_for('portal'))
    return redirect(url_for('login'))

@app.route('/portal')
def portal():
    if 'username' in session:
        return render_template('portal.html')
    return redirect(url_for('login'))

@app.route('/workspace')
def workspace():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template(
        'workspace.html',
        role=get_session_role(),
        role_label=get_role_label(get_session_role()),
        role_description=get_role_description(get_session_role()),
    )

@app.route('/home', methods=['GET'])  
def home():
    if 'username' in session:
        return render_template('index.html')
    return redirect(url_for('login'))

@app.route('/admin')
def admin_panel():
    if 'username' not in session or get_session_role() != "admin":
        return redirect(url_for('login'))
    return render_template('admin.html')

@app.route('/auth/check')
def auth_check():
    print(f"[DEBUG] Auth check requested. Session: {session}")
    if 'username' in session:
        print(f"[DEBUG] Auth check SUCCESS: user={session['username']}")
        return '', 200
    print("[DEBUG] Auth check FAILED: No username in session")
    return '', 401

@app.route('/api/qptiff_workflow/auth_check')
def qptiff_workflow_auth_check():
    if require_qptiff_login():
        return '', 200
    return '', 401

@app.route('/api/qptiff_workflow/recognize_pdf', methods=['POST'])
def recognize_qptiff_pdf():
    if not require_qptiff_login():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "Missing file"}), 400

    file = request.files['file']
    if not file or file.filename == '':
        return jsonify({"status": "error", "message": "No selected file"}), 400
    if not file.filename.lower().endswith('.pdf'):
        return jsonify({"status": "error", "message": "Only PDF files are supported"}), 400

    try:
        pdf_bytes = file.read()
        extracted_text = extract_pdf_text(pdf_bytes)
        if not extracted_text.strip():
            return jsonify({
                "status": "error",
                "message": "未从 PDF 中提取到可识别文本，请确认文件是否为文字版 PDF"
            }), 422
        fields = parse_medical_pdf_fields(extracted_text)
        return jsonify({
            "status": "success",
            "fields": fields,
            "message": "PDF 识别完成",
        })
    except RuntimeError as exc:
        return jsonify({
            "status": "error",
            "message": str(exc),
        }), 500
    except Exception as exc:
        return jsonify({
            "status": "error",
            "message": f"PDF 识别失败: {str(exc)}",
        }), 500

@app.route('/admin/awaits', methods=['GET'])  
def view_awaits():  
    if 'username' not in session or get_session_role() != "admin":
        return jsonify({"error": "Unauthorized"}), 401
    await_list = db.session.query(AwaitTable).filter_by().all()  
    return jsonify([
        {
            'username': await_user.username,
            'await_id': await_user.await_id,
            'role': normalize_role(AwaitRoleTable.get_role_code_by_username(await_user.username)),
            'role_label': get_role_label(AwaitRoleTable.get_role_code_by_username(await_user.username)),
            'role_description': get_role_description(AwaitRoleTable.get_role_code_by_username(await_user.username)),
        }
        for await_user in await_list
    ])
    # return render_template('admin.html', awaits=await_list)  

@app.route('/admin/approve/<int:approve_id>', methods=['POST'])  
def approve_await(approve_id):
    if 'username' not in session or get_session_role() != "admin":
        return redirect(url_for('login'))
    await_user = db.session.query(AwaitTable).get(approve_id)  
    if await_user:
        role_code = normalize_role(AwaitRoleTable.get_role_code_by_username(await_user.username))
        await_role = db.session.query(AwaitRoleTable).filter_by(username=await_user.username).first()
        db.session.delete(await_user)
        if await_role:
            db.session.delete(await_role)
        db.session.commit()  
        if role_code == "admin":
            new_admin = AdminTable(username=await_user.username, password=await_user.password)
            new_admin.add_user_admin()
        else:
            new_user = UserTable(username=await_user.username, password=await_user.password)
            new_user.add_user()
            UserRoleTable(username=await_user.username, role_code=role_code).add_user_role()
        return redirect(url_for('portal'))

@app.route('/admin/admin_approve/<int:approve_id>', methods=['POST'])  
def admin_approve_await(approve_id):
    await_user = db.session.query(AwaitTable).get(approve_id)
    if await_user:
        await_role = db.session.query(AwaitRoleTable).filter_by(username=await_user.username).first()
        if await_role:
            await_role.role_code = "admin"
        else:
            db.session.add(AwaitRoleTable(username=await_user.username, role_code="admin"))
        db.session.commit()
    return approve_await(approve_id)

@app.route('/admin/reject/<int:reject_id>', methods=['POST'])  
def reject_await(reject_id):
    if 'username' not in session or get_session_role() != "admin":
        return redirect(url_for('login'))
    await_user = db.session.query(AwaitTable).get(reject_id)  
    if await_user:
        print("\nwait\n")
        print(await_user.username)
        await_role = db.session.query(AwaitRoleTable).filter_by(username=await_user.username).first()
        db.session.delete(await_user)
        if await_role:
            db.session.delete(await_role)
        db.session.commit()  
    return redirect(url_for('admin_panel'))

@app.route('/about', methods=['GET'])  
def about():
    return render_template('about.html')

@app.route('/admin_register', methods = ['GET'])
def admin_register():
    return render_template("admin_register.html")

@app.route('/register_admin', methods=['POST'])
def regsiter_admin():
    print("进入regsiter_admin")
    data = request.json  
    # 验证用户名和密码的长度  
    username = data.get('username'); password = data.get('password')  
    user = db.session.query(UserTable).filter_by(username=username).first()
    await_user = db.session.query(AwaitTable).filter_by(username=username).first()
    if user or await_user:
        return jsonify({"error": "存在相同的用户名, 请修改为其它用户名"}), 400  
    hashed_password = generate_password_hash(data['password']) 
    new_await = AwaitTable(username=data['username'], password=hashed_password)
    # session = session_factory()
    new_await.add_await()
    AwaitRoleTable(username=data['username'], role_code="admin").add_await_role()
    # session.close()
    return jsonify({"message": "User registered!"})  

@app.route('/register', methods=['GET', 'POST'])  
def register():  
    if request.method == 'GET':   
        return render_template('register.html') 
    
    data = request.json  
    # 验证用户名和密码的长度  
    username = data.get('username'); password = data.get('password')
    role_code = normalize_role(data.get('role'))
    if role_code == "admin":
        return jsonify({"error": "管理员账号请走管理员注册入口"}), 400
    user = db.session.query(UserTable).filter_by(username=username).first()
    await_user = db.session.query(AwaitTable).filter_by(username=username).first()
      
    if user or await_user:
        return jsonify({"error": "存在相同的用户名, 请修改为其它用户名"}), 400 
    if not re.match(r'^[\w]{3,30}$', username):  
        return jsonify({"error": "用户名必须在3到30个字符之间，只能包含字母、数字和下划线"}), 400  
    if not re.match(r'^(?=.*[a-zA-Z])(?=.*\d|_)[\w]{8,}$', password):  
        return jsonify({"error": "密码必须至少8个字符，且包含字母、数字和下划线中的至少两种"}), 400   

    hashed_password = generate_password_hash(data['password']) 
    new_await = AwaitTable(username=data['username'], password=hashed_password)
    new_await.add_await()
    AwaitRoleTable(username=data['username'], role_code=role_code).add_await_role()
    return jsonify({"message": "User registered!"})  

@app.route('/get_user', methods=['GET'])  
def get_user():  
    if 'username' in session:  
        role_code = get_session_role()
        return jsonify({
            "username": session["username"],
            "role": role_code,
            "role_label": get_role_label(role_code),
        })
    return jsonify({"message": "Not logged in!"}), 401

@app.route('/api/qptiff_workflow/me', methods=['GET'])
def qptiff_current_user():
    if not require_qptiff_login():
        return jsonify({"message": "Not logged in"}), 401
    role_code = get_qptiff_session_role()
    return jsonify({
        "username": session["qptiff_username"],
        "role": role_code,
        "role_label": get_role_label(role_code),
    })

@app.route('/api/qptiff_workflow/login', methods=['POST'])
def qptiff_login():
    data = request.get_json(silent=True) or {}
    username = normalize_pdf_value(data.get("username"))
    password = data.get("password") or ""
    role_code = normalize_role(data.get("role"))
    if not username or not password:
        return jsonify({"error": "请输入用户名和密码"}), 400

    user = QptiffUserTable.query.filter_by(username=username).first()
    if not user or user.role_code != role_code or not check_password_hash(user.password, password):
        return jsonify({"error": "用户名、密码或角色不正确"}), 401

    session["qptiff_username"] = user.username
    session["qptiff_role"] = user.role_code
    return jsonify({
        "message": "登录成功",
        "username": user.username,
        "role": user.role_code,
        "role_label": get_role_label(user.role_code),
    })

@app.route('/api/qptiff_workflow/logout', methods=['POST'])
def qptiff_logout():
    session.pop("qptiff_username", None)
    session.pop("qptiff_role", None)
    return jsonify({"message": "已退出"})

@app.route('/api/qptiff_workflow/register', methods=['POST'])
def qptiff_register():
    data = request.get_json(silent=True) or {}
    username = normalize_pdf_value(data.get("username"))
    password = data.get("password") or ""
    role_code = normalize_role(data.get("role"))
    if role_code == "admin":
        return jsonify({"error": "管理员账号由系统初始化或线下分配"}), 400
    if not re.match(r'^[\w]{3,30}$', username):
        return jsonify({"error": "用户名必须在3到30个字符之间，只能包含字母、数字和下划线"}), 400
    if not re.match(r'^(?=.*[a-zA-Z])(?=.*\d|_)[\w]{8,}$', password):
        return jsonify({"error": "密码必须至少8个字符，且包含字母、数字和下划线中的至少两种"}), 400
    if QptiffUserTable.query.filter_by(username=username).first() or QptiffAwaitTable.query.filter_by(username=username).first():
        return jsonify({"error": "存在相同的用户名，请修改为其它用户名"}), 400

    db.session.add(
        QptiffAwaitTable(
            username=username,
            password=generate_password_hash(password),
            role_code=role_code,
        )
    )
    db.session.commit()
    return jsonify({"message": "注册申请已提交，等待 qptiff 管理员审核"})

@app.route('/api/qptiff_workflow/awaits', methods=['GET'])
def qptiff_awaits():
    if not require_qptiff_login() or get_qptiff_session_role() != "admin":
        return jsonify({"error": "Unauthorized"}), 401
    rows = QptiffAwaitTable.query.order_by(QptiffAwaitTable.await_id.desc()).all()
    return jsonify([
        {
            "await_id": row.await_id,
            "username": row.username,
            "role": row.role_code,
            "role_label": get_role_label(row.role_code),
        }
        for row in rows
    ])

@app.route('/api/qptiff_workflow/approve/<int:await_id>', methods=['POST'])
def qptiff_approve(await_id):
    if not require_qptiff_login() or get_qptiff_session_role() != "admin":
        return jsonify({"error": "Unauthorized"}), 401
    row = QptiffAwaitTable.query.get(await_id)
    if not row:
        return jsonify({"error": "申请不存在"}), 404
    db.session.add(QptiffUserTable(username=row.username, password=row.password, role_code=row.role_code))
    db.session.delete(row)
    db.session.commit()
    return jsonify({"message": "已通过注册申请"})

@app.route('/api/qptiff_workflow/reject/<int:await_id>', methods=['POST'])
def qptiff_reject(await_id):
    if not require_qptiff_login() or get_qptiff_session_role() != "admin":
        return jsonify({"error": "Unauthorized"}), 401
    row = QptiffAwaitTable.query.get(await_id)
    if not row:
        return jsonify({"error": "申请不存在"}), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify({"message": "已拒绝注册申请"})


@app.route('/api/qptiff_workflow/workflow_state', methods=['GET'])
def qptiff_workflow_state():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    case_id = request.args.get("case_id", type=int)
    case_row = _get_workflow_case_for_current_user(case_id)
    return jsonify(_get_workflow_signature_payload(case_row))


@app.route('/api/qptiff_workflow/cases', methods=['POST'])
def qptiff_workflow_submit_case():
    if not require_qptiff_login() or get_qptiff_session_role() != "submitter":
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    qptiff_info = data.get("qptiff") or {}
    signatures = data.get("signatures") or {}
    medical_pdf_fields = data.get("medical_pdf_fields") or {}

    qptiff_name = normalize_pdf_value(qptiff_info.get("name"))
    qptiff_md5 = normalize_pdf_value(qptiff_info.get("md5"))
    probe_name = normalize_pdf_value(data.get("probeName"))
    probe_type = normalize_pdf_value(data.get("probeType"))
    probe_normal_signal = normalize_pdf_value(data.get("probeNormalSignal"))
    if not qptiff_name or not qptiff_md5:
        return jsonify({"error": "?? qptiff ????????? qptiff ??"}), 400
    if not probe_name:
        return jsonify({"error": "请选择探针名称"}), 400

    signature = signatures.get("submitter") or {}
    if not signature.get("dataUrl"):
        return jsonify({"error": "????????????"}), 400
    signature = _save_workflow_signature_file("submitter", signature, qptiff_md5)
    signatures["submitter"] = signature

    assigned_doctor_username = normalize_pdf_value(data.get("assignedDoctorUsername"))
    if not assigned_doctor_username:
        return jsonify({"error": "?????????"}), 400
    assigned_doctor = QptiffUserTable.query.filter_by(username=assigned_doctor_username, role_code="doctor").first()
    if not assigned_doctor:
        return jsonify({"error": "医生不存在"}), 404

    submitter_username = session["qptiff_username"]
    case_row = QptiffWorkflowCaseTable(
        submitter_username=submitter_username,
        assigned_doctor_username=assigned_doctor_username,
        assigned_reviewer_username="",
        pathology_no=normalize_pdf_value(data.get("pathologyNo")),
        patient_name=normalize_pdf_value(data.get("patientName")),
        gender=normalize_pdf_value(data.get("gender")),
        age=normalize_pdf_value(data.get("age")),
        outpatient_no=normalize_pdf_value(data.get("outpatientNo")),
        bed_no=normalize_pdf_value(data.get("bedNo")),
        sample_id=normalize_pdf_value(data.get("sampleId")) or normalize_pdf_value(data.get("pathologyNo")),
        probe_name=probe_name,
        probe_type=probe_type,
        probe_normal_signal=probe_normal_signal,
        # 送检医生统一使用当前送检人员系统用户名，不再接受自由填写
        submit_doctor=submitter_username,
        medical_pdf_name=normalize_pdf_value(data.get("medicalPdfName")),
        medical_pdf_fields_json=json.dumps(medical_pdf_fields, ensure_ascii=False),
        qptiff_name=qptiff_name,
        qptiff_md5=qptiff_md5,
        qptiff_meta_json=json.dumps(qptiff_info, ensure_ascii=False),
        signatures_json=json.dumps(signatures, ensure_ascii=False),
        status="submitted",
    )
    case_row.software_version = _software_version()
    case_row.model_version = (DEFAULT_MODEL_VERSION or None)
    _append_case_history(case_row, submitter_username, "提交送检", f"指派医生 {assigned_doctor_username}")
    db.session.add(case_row)
    db.session.flush()

    actor = _audit_actor_snapshot()
    _write_audit(
        case_row, "workflow", "case_create",
        target_type="case", target_id=case_row.case_id,
        after=_case_audit_snapshot(case_row),
        summary="提交送检病例 #{}，指派医生 {}".format(case_row.case_id, assigned_doctor_username),
        actor=actor,
    )
    _write_audit(
        case_row, "workflow", "case_assign_doctor",
        target_type="case", target_id=case_row.case_id,
        before={"assigned_doctor_username": ""},
        after={"assigned_doctor_username": assigned_doctor_username},
        summary="指派医生 {}".format(assigned_doctor_username),
        actor=actor,
    )
    _write_audit(
        case_row, "signature", "signature_upload",
        target_type="signature", target_id="submitter",
        after=_signature_audit_snapshot(signatures.get("submitter")),
        summary="送检人员上传电子签名",
        actor=actor,
    )
    _record_case_time(case_row, "submit", reason="提交送检时自动记录", actor=actor)

    db.session.commit()
    _save_workflow_report_pdf(case_row, trigger="提交送检")

    _create_notification(
        case_id=case_row.case_id,
        recipient_username=assigned_doctor_username,
        sender_username=submitter_username,
        role_code="doctor",
        type_="submitted",
        title=f"收到新送检病例 #{case_row.case_id}",
        message=f"送检人员【{submitter_username}】提交了新病例 #{case_row.case_id}，请前往切片查看器进行标注及处理。",
    )

    db.session.commit()
    return jsonify({
        "message": "病例提交成功",
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/users', methods=['GET'])


@app.route('/api/qptiff_workflow/users', methods=['GET'])
def qptiff_workflow_users():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = normalize_role(request.args.get("role"))
    if role_code not in {"submitter", "doctor", "reviewer", "admin"}:
        return jsonify([])
    rows = QptiffUserTable.query.filter_by(role_code=role_code).order_by(QptiffUserTable.user_id.asc()).all()
    return jsonify([
        {"username": row.username, "role_code": row.role_code, "role_label": get_role_label(row.role_code)}
        for row in rows
    ])


@app.route('/api/qptiff_workflow/cases', methods=['GET'])
def qptiff_workflow_cases():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    rows = _workflow_case_query_for_current_user().order_by(QptiffWorkflowCaseTable.case_id.desc()).all()
    return jsonify([_serialize_workflow_case(row) for row in rows])


@app.route('/api/qptiff_workflow/cases/<int:case_id>', methods=['GET'])
def qptiff_workflow_case_detail(case_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在"}), 404
    return jsonify(_serialize_workflow_case(case_row))


@app.route('/api/qptiff_workflow/cases/<int:case_id>/probe', methods=['PATCH'])
def qptiff_workflow_update_case_probe(case_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code == "reviewer":
        return jsonify({"error": "审核阶段不可修改探针名称"}), 403
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在或无权操作"}), 404

    data = request.get_json(silent=True) or {}
    probe_name = normalize_pdf_value(data.get("probeName"))
    if not probe_name:
        return jsonify({"error": "请选择探针名称"}), 400

    probe_before = {
        "probe_name": case_row.probe_name or "",
        "probe_type": case_row.probe_type or "",
        "probe_normal_signal": case_row.probe_normal_signal or "",
    }
    case_row.probe_name = probe_name
    case_row.probe_type = normalize_pdf_value(data.get("probeType"))
    case_row.probe_normal_signal = normalize_pdf_value(data.get("probeNormalSignal"))
    case_row.updated_at = datetime.utcnow()
    _append_case_history(
        case_row,
        session.get("qptiff_username"),
        "修改探针名称",
        f"{case_row.probe_name}（{case_row.probe_type or '-'}，正常信号：{case_row.probe_normal_signal or '-'}）",
    )
    _write_audit(
        case_row, "workflow", "probe_update",
        target_type="probe", target_id="case_probe",
        before=probe_before,
        after={
            "probe_name": case_row.probe_name or "",
            "probe_type": case_row.probe_type or "",
            "probe_normal_signal": case_row.probe_normal_signal or "",
        },
        summary="修改探针：{} / {} / {}".format(
            case_row.probe_name or "-",
            case_row.probe_type or "-",
            case_row.probe_normal_signal or "-",
        ),
        reason=normalize_pdf_value(data.get("reason")),
    )
    db.session.commit()
    return jsonify({
        "message": "探针名称已更新",
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/cases/<int:case_id>/assign_reviewer', methods=['POST'])
def qptiff_workflow_assign_reviewer(case_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code not in {"doctor", "admin"}:
        return jsonify({"error": "未经授权的角色"}), 403
    case_row = QptiffWorkflowCaseTable.query.get(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在"}), 404
    if role_code == "doctor" and case_row.assigned_doctor_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403
    data = request.get_json(silent=True) or {}
    reviewer_username = normalize_pdf_value(data.get("reviewer_username"))
    if not reviewer_username:
        return jsonify({"error": "请选择审核人员"}), 400
    reviewer = QptiffUserTable.query.filter_by(username=reviewer_username, role_code="reviewer").first()
    if not reviewer:
        return jsonify({"error": "审核人员不存在"}), 404
    status_before = case_row.status or ""
    reviewer_before = case_row.assigned_reviewer_username or ""
    case_row.assigned_reviewer_username = reviewer_username
    doctor_username = session.get("qptiff_username") or "doctor"
    if case_row.status == "rejected_to_doctor":
        _append_case_history(case_row, doctor_username, "重新提交审核", f"转交给审核人员 {reviewer_username}")
    else:
        _append_case_history(case_row, doctor_username, "转交审核", f"指派审核人员 {reviewer_username}")
    case_row.status = "assigned_reviewer"
    case_row.updated_at = datetime.utcnow()

    pdf_data = data.get("pdf_data") or ""
    saved_custom_pdf = False
    if pdf_data and ";base64," in pdf_data:
        try:
            raw_b64 = pdf_data.split(";base64,", 1)[1]
            pdf_bytes = base64.b64decode(raw_b64)
            abs_path = _workflow_report_abs_path(case_row.case_id)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "wb") as target:
                target.write(pdf_bytes)
            case_row.workflow_pdf_path = _workflow_report_public_path(case_row.case_id)
            saved_custom_pdf = True
        except Exception as error:
            print("保存前端 PDF 失败:", error)

    if not saved_custom_pdf:
        _save_workflow_report_pdf(case_row)

    _create_notification(
        case_id=case_row.case_id,
        recipient_username=reviewer_username,
        sender_username=doctor_username,
        role_code="reviewer",
        type_="assigned",
        title=f"病例 #{case_row.case_id} 待您审核",
        message=f"医生【{doctor_username}】转交了病例 #{case_row.case_id}，请进行审核与电子签署。",
    )

    actor = _audit_actor_snapshot()
    _write_audit(
        case_row, "workflow", "case_assign_reviewer",
        target_type="case", target_id=case_row.case_id,
        before={
            "status": status_before,
            "assigned_reviewer_username": reviewer_before,
        },
        after={
            "status": case_row.status or "",
            "assigned_reviewer_username": reviewer_username,
            "pdf_saved_from_client": bool(saved_custom_pdf),
        },
        summary="{}，指派审核人员 {}".format(
            "重新提交审核" if status_before == "rejected_to_doctor" else "转交审核",
            reviewer_username,
        ),
        actor=actor,
    )
    _record_case_time(case_row, "report_submit", reason="转交审核时自动记录", actor=actor)

    db.session.commit()
    return jsonify({"message": "已转交审核", "case": _serialize_workflow_case(case_row)})


@app.route('/api/qptiff_workflow/cases/<int:case_id>/reject_to_doctor', methods=['POST'])
def qptiff_workflow_reject_to_doctor(case_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code not in {"reviewer", "admin"}:
        return jsonify({"error": "仅审核人员或管理员允许进行退回操作"}), 403
    case_row = QptiffWorkflowCaseTable.query.get(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在"}), 404
    if role_code == "reviewer" and case_row.assigned_reviewer_username != session.get("qptiff_username"):
        return jsonify({"error": "无权退回该病例"}), 403

    data = request.get_json(silent=True) or {}
    reject_reason = (data.get("reject_reason") or "").strip()
    if not reject_reason:
        return jsonify({"error": "请填写具体的退回原因"}), 400

    reviewer_username = session.get("qptiff_username") or "reviewer"
    status_before = case_row.status or ""
    case_row.status = "rejected_to_doctor"
    case_row.reject_reason = reject_reason
    case_row.updated_at = datetime.utcnow()
    _append_case_history(case_row, reviewer_username, "审核退回", reject_reason)
    _write_audit(
        case_row, "workflow", "case_reject_to_doctor",
        target_type="case", target_id=case_row.case_id,
        before={"status": status_before, "reject_reason": case_row.reject_reason or ""},
        after={"status": case_row.status or "", "reject_reason": reject_reason},
        summary="审核退回：{}".format(reject_reason[:200]),
        reason=reject_reason,
    )

    if case_row.assigned_doctor_username:
        _create_notification(
            case_id=case_row.case_id,
            recipient_username=case_row.assigned_doctor_username,
            sender_username=reviewer_username,
            role_code="doctor",
            type_="rejected",
            title=f"病例 #{case_row.case_id} 被审核人员退回",
            message=f"审核人员【{reviewer_username}】将病例退回给您修改。退回原因：{reject_reason}",
        )

    db.session.commit()
    return jsonify({
        "message": "已退回给医生修改",
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/notifications', methods=['GET'])
def qptiff_workflow_notifications():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    username = session.get("qptiff_username")
    rows = (
        QptiffNotificationTable.query
        .filter_by(recipient_username=username)
        .order_by(QptiffNotificationTable.created_at.desc())
        .limit(50)
        .all()
    )
    unread_count = (
        QptiffNotificationTable.query
        .filter_by(recipient_username=username, is_read=False)
        .count()
    )
    items = [
        {
            "notification_id": row.notification_id,
            "case_id": row.case_id,
            "recipient_username": row.recipient_username,
            "sender_username": row.sender_username,
            "role_code": row.role_code,
            "type": row.type,
            "title": row.title,
            "message": row.message,
            "is_read": row.is_read,
            "created_at": _isoformat_utc(row.created_at),
        }
        for row in rows
    ]
    return jsonify({"notifications": items, "unread_count": unread_count})


@app.route('/api/qptiff_workflow/notifications/<int:notification_id>/read', methods=['POST'])
def qptiff_workflow_mark_notification_read(notification_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    username = session.get("qptiff_username")
    row = QptiffNotificationTable.query.filter_by(notification_id=notification_id, recipient_username=username).first()
    if row:
        row.is_read = True
        db.session.commit()
    return jsonify({"message": "已标记为已读"})


@app.route('/api/qptiff_workflow/notifications/read_all', methods=['POST'])
def qptiff_workflow_mark_all_notifications_read():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    username = session.get("qptiff_username")
    QptiffNotificationTable.query.filter_by(recipient_username=username, is_read=False).update({"is_read": True})
    db.session.commit()
    return jsonify({"message": "所有通知已标记为已读"})
@app.route('/api/qptiff_workflow/cases/<int:case_id>/report.pdf', methods=['GET'])
def qptiff_workflow_case_report_pdf(case_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在"}), 404
    try:
        abs_path = _workflow_report_abs_path(case_row.case_id)
        if not os.path.exists(abs_path) or os.path.getsize(abs_path) < 1000:
            pdf_path = _save_workflow_report_pdf(case_row)
            db.session.commit()
            abs_path = _workflow_report_abs_path(case_row.case_id)
    except Exception as error:
        return jsonify({"error": f"PDF处理失败: {error}"}), 500
    as_attachment = request.args.get("download") == "1"
    file_name = f"qptiff_workflow_case_{case_id}.pdf"

    # 只审计归档后的正式报告下载（方案 §2 第 21 条）；哈希不一致仍返回文件，
    # 但带 X-Report-Integrity: MISMATCH 并留一条完整性异常审计（方案 §5.4）
    integrity_state = None
    if case_row.status == REPORT_DOWNLOAD_AUDITED_STATUS and as_attachment:
        current_sha256 = _file_sha256(abs_path)
        archive = _latest_report_archive(case_row.case_id)
        if archive is None:
            integrity_state = "NOT_ARCHIVED"
        elif current_sha256 and archive.pdf_sha256 != current_sha256:
            integrity_state = "MISMATCH"
        else:
            integrity_state = "OK"
        _write_audit(
            case_row, "report", "report_download",
            target_type="report", target_id="workflow_pdf",
            after={
                "pdf_sha256": current_sha256,
                "archived_sha256": archive.pdf_sha256 if archive else None,
                "integrity": integrity_state,
                "file_size": os.path.getsize(abs_path),
            },
            summary="下载归档报告 #{}（完整性 {}）".format(case_row.case_id, integrity_state),
        )
        if integrity_state == "MISMATCH":
            _write_audit(
                case_row, "report", "report_integrity_mismatch",
                target_type="report", target_id="workflow_pdf",
                before={"archived_sha256": archive.pdf_sha256 if archive else None},
                after={"pdf_sha256": current_sha256},
                summary="报告文件与归档哈希不一致，疑似被替换",
            )
        db.session.commit()

    response = send_file(
        abs_path,
        mimetype="application/pdf",
        as_attachment=as_attachment,
        download_name=file_name,
        max_age=0,
    )
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    if integrity_state:
        response.headers["X-Report-Integrity"] = integrity_state
    return response


@app.route('/api/qptiff_ai/analyze', methods=['POST'])
def qptiff_ai_analyze():
    if not require_qptiff_login() and not session.get("username"):
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    probe = data.get("probe") or {}
    summary = data.get("summary") or {}
    prompt = data.get("prompt")

    if not summary:
        return jsonify({"error": "缺少统计结果"}), 400
    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({"error": "请输入完整分析提示词"}), 400
    if len(prompt) > 5000:
        return jsonify({"error": "分析提示词不能超过5000个字符"}), 400

    # 将医生在界面中可见、可编辑的完整提示词原样作为 system prompt，
    # 不在服务端追加另一套会与医生要求冲突的判读规则。
    analysis_payload = {
        "probe_rule": probe,
        "statistics": summary,
    }
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(analysis_payload, ensure_ascii=False)},
    ]

    try:
        result = _call_modelscope_ai({
            "model": MODELSCOPE_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 900,
            "stream": False,
        })
        content = (
            result.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        parsed = None
        try:
            parsed = json.loads(content)
        except Exception:
            parsed = {"raw": content}
        return jsonify({
            "status": "success",
            "model": MODELSCOPE_MODEL,
            "analysis": parsed,
            "raw": content,
        })
    except Exception as exc:
        return jsonify({
            "status": "error",
            "message": f"AI分析失败: {str(exc)}",
        }), 502


@app.route('/api/qptiff_workflow/workflow_state/signature', methods=['POST'])
def qptiff_workflow_update_signature():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code not in {"submitter", "doctor", "reviewer"}:
        return jsonify({"error": "未经授权的角色"}), 403

    data = request.get_json(silent=True) or {}
    case_id = data.get("case_id")
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "未找到相关病例"}), 404
    if role_code == "doctor" and case_row.assigned_doctor_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403
    if role_code == "reviewer" and case_row.assigned_reviewer_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403
    if role_code == "submitter" and case_row.submitter_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403

    signatures = _json_loads_safe(case_row.signatures_json)
    if data.get("clear"):
        signature_before = signatures.get(role_code)
        signatures.pop(role_code, None)
        case_row.signatures_json = json.dumps(signatures, ensure_ascii=False)
        case_row.updated_at = datetime.utcnow()
        if not (case_row.workflow_pdf_path and os.path.exists(_workflow_report_abs_path(case_row.case_id))):
            _save_workflow_report_pdf(case_row, trigger="签名清空后重建")
        _write_audit(
            case_row, "signature", "signature_clear",
            target_type="signature", target_id=role_code,
            before=_signature_audit_snapshot(signature_before),
            after=None,
            summary="清空{}电子签名".format(role_code),
            reason=normalize_pdf_value(data.get("reason")),
        )
        db.session.commit()
        return jsonify({
            "message": "签名已清空",
            "case": _serialize_workflow_case(case_row),
        })

    signature = data.get("signature") or {}
    if not signature.get("dataUrl"):
        return jsonify({"error": "请提供电子签名内容"}), 400
    signature_before = signatures.get(role_code)
    signature = _save_workflow_signature_file(role_code, signature, case_row.case_id)

    signatures[role_code] = {
        "fileName": normalize_pdf_value(signature.get("fileName")),
        "dataUrl": signature.get("dataUrl"),
        "filePath": signature.get("filePath"),
        "updatedAt": int(time.time() * 1000),
    }
    case_row.signatures_json = json.dumps(signatures, ensure_ascii=False)
    if role_code == "doctor":
        case_row.status = "doctor_done"
    # 审核人员上传签名仅保存与盖章，不自动归档；归档由 /archive 接口完成
    case_row.updated_at = datetime.utcnow()

    _write_audit(
        case_row, "signature", "signature_upload",
        target_type="signature", target_id=role_code,
        before=_signature_audit_snapshot(signature_before),
        after=_signature_audit_snapshot(signatures[role_code]),
        summary="上传/更新{}电子签名".format(role_code),
        reason=normalize_pdf_value(data.get("reason")),
    )

    abs_path = _workflow_report_abs_path(case_row.case_id)
    if role_code == "reviewer":
        if os.path.exists(abs_path):
            if not _update_existing_pdf_with_signature(case_row, "reviewer"):
                print(f"审核签名写入 PDF 失败: case_id={case_row.case_id}")
        else:
            print(f"审核签名已保存，但病例 PDF 不存在: case_id={case_row.case_id}")
    elif not (case_row.workflow_pdf_path and os.path.exists(abs_path)):
        _save_workflow_report_pdf(case_row)

    db.session.commit()
    return jsonify({
        "message": "签名已更新",
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/cases/<int:case_id>/archive', methods=['POST'])
def qptiff_workflow_archive_case(case_id):
    """审核人员确认归档：要求已上传审核签名，再写入 PDF 并标记 reviewed。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code != "reviewer":
        return jsonify({"error": "仅审核人员可归档"}), 403

    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "未找到相关病例"}), 404
    if case_row.assigned_reviewer_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403
    if case_row.status == "reviewed":
        return jsonify({
            "message": "病例已归档",
            "case": _serialize_workflow_case(case_row),
        })
    if case_row.status == "rejected_to_doctor":
        return jsonify({"error": "已退回病例不可归档"}), 400

    signatures = _json_loads_safe(case_row.signatures_json)
    reviewer_sig = signatures.get("reviewer") or {}
    if not reviewer_sig.get("dataUrl") and not reviewer_sig.get("filePath"):
        return jsonify({"error": "请先上传审核签名，再确认归档"}), 400

    status_before = case_row.status or ""
    case_row.status = "reviewed"
    case_row.updated_at = datetime.utcnow()
    if not _update_existing_pdf_with_signature(case_row, "reviewer"):
        _save_workflow_report_pdf(case_row, trigger="审核归档")

    current_username = session.get("qptiff_username") or "reviewer"
    _append_case_history(case_row, current_username, "审核通过", "已确认归档最终报告")

    abs_path = _workflow_report_abs_path(case_row.case_id)
    final_pdf_sha256 = _file_sha256(abs_path)
    actor = _audit_actor_snapshot()
    audit_row = _write_audit(
        case_row, "workflow", "case_archive",
        target_type="case", target_id=case_row.case_id,
        before={"status": status_before},
        after={
            "status": case_row.status or "",
            "pdf_sha256": final_pdf_sha256,
            "pdf_path": case_row.workflow_pdf_path or "",
        },
        summary="审核通过并归档最终报告 #{}".format(case_row.case_id),
        actor=actor,
    )
    if final_pdf_sha256:
        _register_report_archive(
            case_row, final_pdf_sha256, os.path.getsize(abs_path), audit_id=audit_row.audit_id, actor=actor
        )
    _record_case_time(case_row, "review_archive", reason="审核归档时自动记录", actor=actor)
    if case_row.assigned_doctor_username:
        _create_notification(
            case_id=case_row.case_id,
            recipient_username=case_row.assigned_doctor_username,
            sender_username=current_username,
            role_code="doctor",
            type_="reviewed",
            title=f"病例 #{case_row.case_id} 审核完成",
            message=f"审核人员【{current_username}】已完成病例 #{case_row.case_id} 的审核与归档。",
        )

    db.session.commit()
    return jsonify({
        "message": "已归档",
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/cases/<int:case_id>/complete_detection', methods=['POST'])
def qptiff_workflow_complete_detection(case_id):
    """医生确认检测完成：记 detect 时点，取服务器当前时间；重复点击幂等。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code not in {"doctor", "admin"}:
        return jsonify({"error": "仅医生可确认检测完成"}), 403
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在或无权操作"}), 404
    if role_code == "doctor" and case_row.assigned_doctor_username != session.get("qptiff_username"):
        return jsonify({"error": "无权操作该病例"}), 403

    if case_row.detected_at:
        return jsonify({
            "message": "检测完成时间已记录",
            "detected_at": _isoformat_utc(case_row.detected_at),
            "case": _serialize_workflow_case(case_row),
        })

    data = request.get_json(silent=True) or {}
    _record_case_time(
        case_row, "detect",
        reason=normalize_pdf_value(data.get("reason")) or "医生确认检测完成",
    )
    case_row.updated_at = datetime.utcnow()
    _append_case_history(
        case_row,
        session.get("qptiff_username"),
        "检测完成",
        "医生确认检测完成",
    )
    db.session.commit()
    return jsonify({
        "message": "已记录检测完成时间",
        "detected_at": _isoformat_utc(case_row.detected_at),
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/api/qptiff_workflow/cases/<int:case_id>/time_events', methods=['GET'])
def qptiff_workflow_time_events(case_id):
    """查询病例的全部时点事件（含更正链）。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在或无权操作"}), 404
    rows = (
        QptiffCaseTimeEvent.query
        .filter_by(case_id=case_id)
        .order_by(QptiffCaseTimeEvent.event_id.asc())
        .all()
    )
    return jsonify({
        "case_id": case_id,
        "materialized": {
            column: _isoformat_utc(getattr(case_row, column, None))
            for column in CASE_TIME_COLUMNS.values()
        },
        "events": [
            {
                "event_id": row.event_id,
                "time_type": row.time_type,
                "time_label": TIME_TYPE_LABELS.get(row.time_type, row.time_type),
                "event_kind": row.event_kind,
                "event_at": _isoformat_utc(row.event_at),
                "reason": row.reason or "",
                "supersedes_event_id": row.supersedes_event_id,
                "operator_username": row.operator_username or "",
                "created_at": _isoformat_utc(row.created_at),
            }
            for row in rows
        ],
    })


@app.route('/api/qptiff_workflow/cases/<int:case_id>/time_events/correct', methods=['POST'])
def qptiff_workflow_correct_time_event(case_id):
    """更正已确认的时点：原事件保留，追加一条 correct 事件，原因必填。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    role_code = get_qptiff_session_role()
    if role_code not in {"reviewer", "admin"}:
        return jsonify({"error": "仅审核人员或管理员可更正时点"}), 403
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在或无权操作"}), 404

    data = request.get_json(silent=True) or {}
    time_type = normalize_pdf_value(data.get("time_type"))
    if time_type not in CASE_TIME_COLUMNS:
        return jsonify({"error": "时点类型不合法"}), 400
    reason = (data.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "更正时点必须填写原因"}), 400
    event_at = _parse_iso_datetime(data.get("event_at"))
    if event_at is None:
        return jsonify({"error": "时间格式不合法，应为 ISO 8601"}), 400

    try:
        event = _record_case_time(
            case_row, time_type,
            event_at=event_at,
            reason=reason,
            event_kind="correct",
            supersedes_event_id=data.get("supersedes_event_id"),
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    case_row.updated_at = datetime.utcnow()
    _append_case_history(
        case_row,
        session.get("qptiff_username"),
        "更正{}时间".format(TIME_TYPE_LABELS.get(time_type, time_type)),
        "{}（原因：{}）".format(_isoformat_utc(event_at), reason),
    )
    db.session.commit()
    return jsonify({
        "message": "已追加更正记录",
        "event_id": event.event_id,
        "case": _serialize_workflow_case(case_row),
    })


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        admin = db.session.query(AdminTable).filter_by(username=username).first()
        if admin and check_password_hash(admin.password, password):
            session["username"] = admin.username
            session["role"] = "admin"
            return redirect(url_for('admin_panel'))

        user = db.session.query(UserTable).filter_by(username=username).first()
        user_role = get_user_role(username)
        if user and check_password_hash(user.password, password):
            session["username"] = user.username
            session["role"] = user_role
            return redirect(url_for('portal'))
        else:
            error = 'Invalid username or password.'
            return render_template('login.html', error=error)
    
    # GET 请求：如果已登录，直接去门户
    if 'username' in session:
        return redirect(url_for('portal'))
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('username', None)
    session.pop('role', None)
    return redirect(url_for('login'))

@app.route('/imgRectDetect', methods=['POST'])
def img_rect_detect():
    if 'file' not in request.files or 'data' not in request.form:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    file = request.files['file']
    data = request.form['data']
    # image = Image.open(io.BytesIO(file.read()))
    proxies = campus_proxies()
    response = requests.post("http://172.27.111.135:5202/imgRectDetect",
                           files={'file': file},
                           data={'data': data},
                           proxies=proxies,
                           timeout=MICROSERVICE_TIMEOUT)
    return response.json()


def _campus_microservice_proxies():
    return campus_proxies()


def _forward_fluorescence_feedback(method, path, json_payload=None):
    url = f"{FLUORESCENCE_SERVICE_URL}{path}"
    try:
        response = requests.request(
            method,
            url,
            json=json_payload,
            proxies=_campus_microservice_proxies(),
            timeout=MICROSERVICE_TIMEOUT,
        )
    except requests.exceptions.Timeout:
        return jsonify({
            "status": "error",
            "message": "荧光点训练服务响应超时",
        }), 504
    except requests.exceptions.RequestException as exc:
        return jsonify({
            "status": "error",
            "message": f"荧光点训练服务连接失败: {str(exc)}",
        }), 503

    try:
        data = response.json()
    except ValueError:
        data = {
            "status": "error",
            "message": response.text,
        }
    return jsonify(data), response.status_code


def _forward_segmentation_feedback(method, path, json_payload=None):
    url = f"{SEGMENTATION_SERVICE_URL}{path}"
    try:
        response = requests.request(
            method,
            url,
            json=json_payload,
            proxies=_campus_microservice_proxies(),
            timeout=MICROSERVICE_TIMEOUT,
        )
    except requests.exceptions.Timeout:
        return jsonify({
            "status": "error",
            "message": "分割训练服务响应超时",
        }), 504
    except requests.exceptions.RequestException as exc:
        return jsonify({
            "status": "error",
            "message": f"分割训练服务连接失败: {str(exc)}",
        }), 503

    try:
        data = response.json()
    except ValueError:
        data = {
            "status": "error",
            "message": response.text,
        }
    return jsonify(data), response.status_code


FEEDBACK_MODEL_LIMIT = 5
_feedback_model_slot_locks = {
    "fluorescence": Lock(),
    "segmentation": Lock(),
}


def _create_feedback_job_with_model_limit(kind, forward, payload):
    # Serialize check/create for each training type. Pending jobs reserve a model slot.
    with _feedback_model_slot_locks[kind]:
        jobs_response, jobs_status = forward('GET', '/feedback/jobs')
        if not 200 <= jobs_status < 300:
            return jobs_response, jobs_status
        models_response, models_status = forward('GET', '/feedback/models')
        if not 200 <= models_status < 300:
            return models_response, models_status
        jobs_data = jobs_response.get_json(silent=True) or {}
        models_data = models_response.get_json(silent=True) or {}
        jobs = jobs_data.get('jobs')
        models = models_data.get('models')
        if not isinstance(jobs, list) or not isinstance(models, list):
            return jsonify({"status": "error", "message": "无法确认模型数量，请刷新后重试"}), 502
        trained = [model for model in models
                   if model.get('kind') == 'trained' and not model.get('deleted')]
        model_ids = {model.get('id') for model in trained if model.get('id')}
        pending = sum(1 for job in jobs
                      if job.get('status') in {'queued', 'running'}
                      and not job.get('deleted')
                      and job.get('model_id') not in model_ids)
        if len(trained) + pending >= FEEDBACK_MODEL_LIMIT:
            label = "荧光点" if kind == "fluorescence" else "分割"
            return jsonify({
                "status": "error",
                "code": "MODEL_LIMIT_REACHED",
                "message": f"{label}最多保留5个新训练模型（进行中的任务占用名额），请先删除旧模型后再训练。",
                "model_limit": FEEDBACK_MODEL_LIMIT,
                "trained_count": len(trained),
                "pending_count": pending,
            }), 409
        return forward('POST', '/feedback/jobs', json_payload=payload)


@app.route('/api/fluorescence_feedback/models', methods=['GET'])
def fluorescence_feedback_models():
    return _forward_fluorescence_feedback(
        'GET',
        '/feedback/models',
    )


@app.route('/api/fluorescence_feedback/models/<model_id>', methods=['DELETE'])
def fluorescence_feedback_delete_model(model_id):
    return _forward_fluorescence_feedback(
        'DELETE',
        f"/feedback/models/{model_id}",
    )


@app.route('/api/fluorescence_feedback/jobs', methods=['POST'])
def fluorescence_feedback_create_job():
    payload = request.get_json(silent=True) or {}
    return _create_feedback_job_with_model_limit(
        'fluorescence', _forward_fluorescence_feedback, payload,
    )


@app.route('/api/fluorescence_feedback/jobs', methods=['GET'])
def fluorescence_feedback_jobs():
    return _forward_fluorescence_feedback(
        'GET',
        '/feedback/jobs',
    )


@app.route('/api/fluorescence_feedback/jobs/<job_id>', methods=['GET'])
def fluorescence_feedback_job(job_id):
    return _forward_fluorescence_feedback(
        'GET',
        f"/feedback/jobs/{job_id}",
    )


@app.route('/api/fluorescence_feedback/jobs/<job_id>', methods=['DELETE'])
def fluorescence_feedback_delete_job(job_id):
    return _forward_fluorescence_feedback(
        'DELETE',
        f"/feedback/jobs/{job_id}",
    )


@app.route('/api/fluorescence_feedback/jobs/<job_id>/pause', methods=['POST'])
def fluorescence_feedback_pause_job(job_id):
    return _forward_fluorescence_feedback(
        'POST',
        f"/feedback/jobs/{job_id}/pause",
    )


@app.route('/api/segmentation_feedback/models', methods=['GET'])
def segmentation_feedback_models():
    return _forward_segmentation_feedback(
        'GET',
        '/feedback/models',
    )


@app.route('/api/segmentation_feedback/parameters', methods=['POST'])
def segmentation_feedback_parameters():
    if not require_qptiff_login():
        return jsonify({'error': '请先登录'}), 401
    return _forward_segmentation_feedback('POST', '/feedback/parameters', request.get_json(silent=True) or {})


@app.route('/api/fluorescence_feedback/parameters', methods=['POST'])
def fluorescence_feedback_parameters():
    if not require_qptiff_login():
        return jsonify({'error': '请先登录'}), 401
    return _forward_fluorescence_feedback('POST', '/feedback/parameters', request.get_json(silent=True) or {})


@app.route('/api/segmentation_feedback/models/<model_id>', methods=['DELETE'])
def segmentation_feedback_delete_model(model_id):
    return _forward_segmentation_feedback(
        'DELETE',
        f"/feedback/models/{model_id}",
    )


@app.route('/api/segmentation_feedback/jobs', methods=['POST'])
def segmentation_feedback_create_job():
    payload = request.get_json(silent=True) or {}
    return _create_feedback_job_with_model_limit(
        'segmentation', _forward_segmentation_feedback, payload,
    )


@app.route('/api/segmentation_feedback/jobs', methods=['GET'])
def segmentation_feedback_jobs():
    return _forward_segmentation_feedback(
        'GET',
        '/feedback/jobs',
    )


@app.route('/api/segmentation_feedback/jobs/<job_id>', methods=['GET'])
def segmentation_feedback_job(job_id):
    return _forward_segmentation_feedback(
        'GET',
        f"/feedback/jobs/{job_id}",
    )


@app.route('/api/segmentation_feedback/jobs/<job_id>', methods=['DELETE'])
def segmentation_feedback_delete_job(job_id):
    return _forward_segmentation_feedback(
        'DELETE',
        f"/feedback/jobs/{job_id}",
    )


@app.route('/api/segmentation_feedback/jobs/<job_id>/pause', methods=['POST'])
def segmentation_feedback_pause_job(job_id):
    return _forward_segmentation_feedback(
        'POST',
        f"/feedback/jobs/{job_id}/pause",
    )

@app.route('/imgDetect', methods=['POST'])
def img_detect():
    before = time.time()
    if 'file' not in request.files or 'data' not in request.form:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    file = request.files['file']
    data = request.form['data']
    filename = json.loads(data).get('filename')
    image = Image.open(io.BytesIO(file.read()))
    
    data = get_donet_results(image, filename)
    
    result = []
    for i, arr in enumerate(data):
        polygon_data = {
            "polygon": i + 1,
            "label": "cell",
            "coordinate": []
        }
        for points in arr:
            for point in points:
                polygon_data["coordinate"].append({
                    "x": int(float(point[0])),
                    "y": int(float(point[1]))
                })
        result.append(polygon_data)
    coordinates = [item['coordinate'] for item in result]  
    labels = [item['label'] for item in result]  
    print(time.time() - before)
    return jsonify({"status": "success", "content": coordinates, "labels": labels}), 200
    
@app.route('/chromosomeDetect', methods=['POST'])
def chromosome_detect():
    if 'file' not in request.files or 'data' not in request.form:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    file = request.files['file']
    form_data = request.form.to_dict(flat=True)
    try:
        payload = json.loads(form_data.get('data', '{}'))
    except json.JSONDecodeError:
        payload = {}

    cell_mode = (
        form_data.get('cellMode')
        or form_data.get('cellAssignmentMode')
        or payload.get('cellMode')
        or payload.get('cellAssignmentMode')
        or 'merge'
    )
    form_data['cellMode'] = cell_mode
    form_data['cellAssignmentMode'] = cell_mode

    segmentation_model_id = (
        form_data.get('segmentationModelId')
        or form_data.get('segmentation_model_id')
        or form_data.get('cellSegmentationModelId')
        or form_data.get('cell_segmentation_model_id')
        or payload.get('segmentationModelId')
        or payload.get('segmentation_model_id')
        or payload.get('cellSegmentationModelId')
        or payload.get('cell_segmentation_model_id')
        or 'base-vgdonet-amodal'
    )
    form_data['segmentationModelId'] = segmentation_model_id
    form_data['segmentation_model_id'] = segmentation_model_id
    form_data['cellSegmentationModelId'] = segmentation_model_id
    form_data['cell_segmentation_model_id'] = segmentation_model_id

    segmentation_confidence = (
        form_data.get('segmentationConfidence')
        or form_data.get('segmentation_confidence')
        or form_data.get('cellSegmentationConfidence')
        or form_data.get('cell_segmentation_confidence')
        or payload.get('segmentationConfidence')
        or payload.get('segmentation_confidence')
        or payload.get('cellSegmentationConfidence')
        or payload.get('cell_segmentation_confidence')
    )
    if segmentation_confidence is not None:
        form_data['segmentationConfidence'] = segmentation_confidence
        form_data['segmentation_confidence'] = segmentation_confidence
        form_data['cellSegmentationConfidence'] = segmentation_confidence
        form_data['cell_segmentation_confidence'] = segmentation_confidence

    fluorescence_confidence = (
        form_data.get('fluorescenceConfidence')
        or form_data.get('fluorescence_confidence')
        or form_data.get('fluorescenceScoreThreshold')
        or form_data.get('fluorescence_score_threshold')
        or payload.get('fluorescenceConfidence')
        or payload.get('fluorescence_confidence')
        or payload.get('fluorescenceScoreThreshold')
        or payload.get('fluorescence_score_threshold')
    )
    if fluorescence_confidence is not None:
        form_data['fluorescenceConfidence'] = fluorescence_confidence
        form_data['fluorescence_confidence'] = fluorescence_confidence
        form_data['fluorescenceScoreThreshold'] = fluorescence_confidence
        form_data['fluorescence_score_threshold'] = fluorescence_confidence

    proxies = campus_proxies()
    remote_url = os.getenv("CHROMOSOME_DETECT_SUPER_URL", "http://172.27.111.135:5000/chromosomeDetectSuper")
    file.stream.seek(0)
    try:
        response = requests.post(
            remote_url,
            files={'image': (file.filename, file.stream, file.mimetype or 'application/octet-stream')},
            data=form_data,
            proxies=proxies,
            timeout=MICROSERVICE_TIMEOUT
        )
    except requests.exceptions.Timeout:
        return jsonify({"status": "error", "message": "Chromosome detection service timeout"}), 504
    except requests.exceptions.RequestException as e:
        return jsonify({"status": "error", "message": f"Chromosome detection service failed: {str(e)}"}), 503

    try:
        return jsonify(response.json()), response.status_code
    except ValueError:
        return jsonify({"status": "error", "message": response.text}), response.status_code
    
@app.route('/get_need_rigion', methods=['POST'])
def get_need_rigion():
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "No file part"}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({"status": "error", "message": "No selected file"}), 400
    
    # 获取前端传递的参数
    region_count = int(request.form.get('region_count', 3))
    min_labels = int(request.form.get('min_labels', 20))
    max_labels = int(request.form.get('max_labels', 30))
    polygons_json = request.form.get('polygons', None)
    labels_json = request.form.get('labels', None)
    
    # 构建转发到微服务的数据
    file_copy = file.stream.read()
    file.stream.seek(0)  # 重置文件
    files = {'file': io.BytesIO(file_copy)}
    data = {
        'region_count': str(region_count),
        'min_labels': str(min_labels),
        'max_labels': str(max_labels)
    }
    
    if polygons_json and labels_json:
        data['polygons'] = polygons_json
        data['labels'] = labels_json
    try:
        # 调用 Regions 微服务
        proxies = campus_proxies()
        response = requests.post(
            'http://172.27.111.135:5203/get_need_rigion',
            files=files,
            data=data,
            timeout=MICROSERVICE_TIMEOUT,
            proxies=proxies
        )
        file_bytes = file.read()
        image = Image.open(io.BytesIO(file_bytes))
        image = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
        if image is None: print("读取图像失败")
        else: output_path, output_labels = image_processor.visualize_results(image, response.json()['regions'])
        return jsonify({
            'status': 'success',
            'image': output_path,
            'labels': output_labels
        })
                
    except requests.exceptions.ConnectionError:
        return jsonify({
            "status": "error",
            "message": "无法连接到区域生成微服务，请确保服务已启动"
        }), 503
    except requests.exceptions.Timeout:
        return jsonify({
            "status": "error", 
            "message": "区域生成服务响应超时"
        }), 504
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": f"调用区域生成服务失败: {str(e)}"
        }), 500


def rgb_filter(img, channels_to_remove: list) -> Image:  
    if img.mode == 'RGBA':
        r, g, b, a = img.split()
    elif img.mode == 'RGB':
        r, g, b = img.split()
    # r, g, b = img.split()  
    cnt = 0
    if 'red' in channels_to_remove:  
        r = Image.new('L', img.size)  # 移除红色通道  
        cnt += 1
    if 'green' in channels_to_remove:  
        g = Image.new('L', img.size)  # 移除绿色通道  
        cnt += 1
    if 'blue' in channels_to_remove:  
        b = Image.new('L', img.size)  # 移除蓝色通道  
        cnt += 1
    
    filtered_img = Image.merge('RGB', (r, g, b))  
    
    if cnt >= 2:  
        gray_img = filtered_img.convert('L')  # 转换为灰度图像  
        enhancer = ImageEnhance.Brightness(gray_img)  
        adjusted_img = enhancer.enhance(8)  
        return adjusted_img
            
    return filtered_img  

def Overexposure(img):
    return ImageOps.solarize(img, threshold = 135)

@app.route('/imgPreprocessing1', methods=['POST'])
def imgPreprocessing1():
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    file = request.files['file']
    img = Image.open(io.BytesIO(file.read()))
    img = rgb_filter(img, ['red', 'green'])
    img = Overexposure(img) 
    # 创建一个 BytesIO 对象以便于返回图像  
    img_byte_arr = io.BytesIO()  
    img.save(img_byte_arr, format='JPEG')  # 可以选择其他格式如 PNG 等  
    img_byte_arr.seek(0)  # 返回到流的开头  

    # 使用 send_file 返回图像  
    return send_file(img_byte_arr, mimetype='image/jpeg')

@app.route('/imgPreprocessing2', methods=['POST'])
def imgPreprocessing2():
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "Missing fields"}), 400
    file = request.files['file']
    img_path = "tmp_image.jpg"
    file.save(img_path)
    img = cv2.imread(img_path)  
    os.remove(img_path)  
    img = reduce_overexposure(img, 2.0, -30)
    img = rgb_filter(img, ['blue', 'green'])
    img = Overexposure(img) 
    # 创建一个 BytesIO 对象以便于返回图像  
    img_byte_arr = io.BytesIO()  
    img.save(img_byte_arr, format='JPEG')  # 可以选择其他格式如 PNG 等  
    img_byte_arr.seek(0)  # 返回到流的开头  

    # 使用 send_file 返回图像  
    return send_file(img_byte_arr, mimetype='image/jpeg')

def reduce_overexposure(image, gamma=0.7, beta=-50):  
    image_float = image.astype(np.float32) / 255.0  
    gamma_corrected_image = np.power(image_float, gamma)  # 应用伽马函数  
    adjusted_image = cv2.convertScaleAbs(gamma_corrected_image * 255 + beta)
    output_image = Image.fromarray(adjusted_image)   
    return output_image

# ---------------------------------------------------------------------------
# 标注审计（P3）：首次保存只记区域级 + 汇总，之后逐细胞 / 逐信号 diff
# 设计见 docx/审计与查询统计方案-待审核.md §3、§4
# ---------------------------------------------------------------------------

# 快照正文上限：小于该值直接存 JSON（便于 SQL 直查取证），超过则 gzip + base64
ANNOTATION_SNAPSHOT_RAW_LIMIT = 262144
ANNOTATION_SNAPSHOT_GZIP_PREFIX = "gz:"


def _annotation_snapshot_encode(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    encoded = raw.encode("utf-8")
    if len(encoded) <= ANNOTATION_SNAPSHOT_RAW_LIMIT:
        return raw
    compressed = gzip.compress(encoded, compresslevel=6)
    return ANNOTATION_SNAPSHOT_GZIP_PREFIX + base64.b64encode(compressed).decode("ascii")


def _annotation_snapshot_decode(stored):
    """读取快照正文；兼容 gzip 前缀与早期直接存 JSON 的数据。"""
    if not stored:
        return {}
    if isinstance(stored, bytes):
        stored = stored.decode("utf-8")
    if stored.startswith(ANNOTATION_SNAPSHOT_GZIP_PREFIX):
        raw = gzip.decompress(base64.b64decode(stored[len(ANNOTATION_SNAPSHOT_GZIP_PREFIX):]))
        return json.loads(raw.decode("utf-8"))
    return json.loads(stored)


def _annotation_probe_context(case_row):
    """审计记录里的探针信息：需求要求每条标注审计都能定位到探针。"""
    return {
        "probe_name": (getattr(case_row, "probe_name", "") or "")[:256],
        "probe_type": (getattr(case_row, "probe_type", "") or "")[:64],
    }


def _annotation_with_probe(payload, probe):
    if payload is None:
        return None
    merged = dict(payload)
    merged.update(probe)
    return merged


def _annotation_audit_save(case_id, payload, reason=""):
    """一次标注保存写入快照 / 区域统计 / 审计，返回保存结果（调用方负责 commit）。

    幂等：内容哈希与最新快照一致时什么都不写，避免「保存两次同样状态」产生审计噪音。
    """
    content_digest = audit_annotation.content_hash(payload)

    # 同一病例的并发保存串行化，避免快照 version 撞唯一键
    case_row = (
        QptiffWorkflowCaseTable.query
        .filter_by(case_id=case_id)
        .with_for_update()
        .first()
    )
    if case_row is None:
        case_row = SimpleNamespace(
            case_id=case_id, pathology_no=None, probe_name="", probe_type=""
        )

    latest = (
        QptiffAnnotationSnapshot.query
        .filter_by(case_id=case_id)
        .order_by(QptiffAnnotationSnapshot.version.desc())
        .first()
    )
    if latest is not None and latest.state_hash == content_digest:
        return {"version": latest.version, "unchanged": True, "changes": 0}

    previous_state = None
    if latest is not None:
        previous_state = _annotation_snapshot_decode(latest.state_json)
    previous = audit_annotation.collect(previous_state) if previous_state else None
    current = audit_annotation.collect(payload)
    changes = audit_annotation.build_changes(previous, current)

    actor = _audit_actor_snapshot()
    batch_id = str(uuid.uuid4())
    probe = _annotation_probe_context(case_row)
    default_reason = "首次保存标注基线" if previous is None else "查看器标注保存（界面未要求填写原因）"
    reason_text = (reason or "").strip() or default_reason

    for change in changes:
        _write_audit(
            case_row,
            "annotation",
            change["action"],
            target_type=change["kind"],
            target_id=change.get("target_id"),
            before=_annotation_with_probe(change.get("before"), probe),
            after=_annotation_with_probe(change.get("after"), probe),
            summary=change.get("summary", ""),
            reason=reason_text,
            batch_id=batch_id,
            actor=actor,
        )

    version = (latest.version + 1) if latest is not None else 1
    totals = current["totals"]
    snapshot = QptiffAnnotationSnapshot(
        case_id=case_id,
        version=version,
        state_hash=content_digest,
        state_json=_annotation_snapshot_encode(payload),
        region_count=totals["region_count"],
        cell_count=totals["cell_count"],
        signal_count=totals["signal_red"] + totals["signal_green"] + totals["signal_yellow"],
        created_by=(actor.get("username") or "system")[:45],
        created_at=datetime.utcnow(),
        audit_batch_id=batch_id,
    )
    db.session.add(snapshot)
    db.session.flush()

    now = datetime.utcnow()
    # 规则不可用时传 None：区域表的 abnormal_cell_count / rule_version 写 NULL，
    # 保持「未判定」与「0 个异常细胞」可区分
    probe_rule = _probe_rule_for_case(case_row)
    for row in audit_annotation.region_stat_rows(current, case_id, version, probe_rule):
        db.session.add(QptiffCaseRegionStat(created_at=now, **row))

    return {"version": version, "unchanged": False, "changes": len(changes), "batch_id": batch_id}

def _viewer_state_path(case_id):
    """标注状态固定路径：datasets/workflow_states/workflow_case_{id}_viewer_state.json"""
    directory = os.path.join('datasets', 'workflow_states')
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, f'workflow_case_{case_id}_viewer_state.json')


def _cleanup_legacy_viewer_states(case_id, keep_path):
    """清理历史按日期目录残留的同名标注文件，避免多副本并存"""
    import glob
    filename = f'workflow_case_{case_id}_viewer_state.json'
    keep_abs = os.path.abspath(keep_path)
    patterns = [
        os.path.join('datasets', '**', filename),
        os.path.join('uploads', '**', filename),
    ]
    for pattern in patterns:
        for path in glob.glob(pattern, recursive=True):
            try:
                if os.path.abspath(path) == keep_abs:
                    continue
                os.remove(path)
                app.logger.info(f"已清理旧标注状态文件: {path}")
            except OSError as e:
                app.logger.warning(f"清理旧标注状态失败 {path}: {e}")


@app.route('/api/qptiff_workflow/cases/<int:case_id>/viewer_state', methods=['POST'])
def save_viewer_state(case_id):
    """保存医生在 Vue 查看器中的绘制状态（区域、细胞等），用于退回后恢复。

    P3：一次保存同时落三样东西——标注快照（版本递增）、区域统计、审计记录。
    首次保存只记区域级 + 汇总，避免批量绘制时一次写出上千条审计；
    之后每次保存按区域 / 细胞 / 信号 / 人工计数调整逐条 diff。
    审计与快照在同一事务，事务失败则本次保存整体不生效。
    """
    state_path = _viewer_state_path(case_id)
    tmp_path = "{}.saving".format(state_path)
    try:
        data = request.get_json(silent=True) or {}
        with open(tmp_path, 'w', encoding='utf-8') as f:
            f.write(json.dumps(data, ensure_ascii=False))

        reason = (
            request.headers.get('X-Annotation-Reason')
            or request.args.get('reason')
            or ''
        )
        result = _annotation_audit_save(case_id, data, reason=reason)
        db.session.commit()
        # 事务成功后再原子替换正式文件，保证「有审计才有状态落盘」
        os.replace(tmp_path, state_path)
        _cleanup_legacy_viewer_states(case_id, state_path)
        app.logger.info(
            f"已保存 case {case_id} 的查看器绘制状态到 {state_path} "
            f"(快照 v{result.get('version')}, 审计 {result.get('changes')} 条, "
            f"unchanged={result.get('unchanged')})"
        )
        return jsonify({
            'status': 'success',
            'path': state_path,
            'snapshot_version': result.get('version'),
            'audit_records': result.get('changes'),
            'unchanged': bool(result.get('unchanged')),
        }), 200
    except Exception as e:
        db.session.rollback()
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        app.logger.error(f"保存查看器状态失败: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/qptiff_workflow/cases/<int:case_id>/viewer_state', methods=['GET'])
def get_viewer_state(case_id):
    """获取医生之前保存的 Vue 查看器绘制状态"""
    try:
        import glob
        state_path = _viewer_state_path(case_id)
        if os.path.isfile(state_path):
            latest = state_path
        else:
            # 兼容旧版按日期目录保存的文件
            filename = f'workflow_case_{case_id}_viewer_state.json'
            matches = glob.glob(os.path.join('datasets', '**', filename), recursive=True)
            if not matches:
                matches = glob.glob(os.path.join('uploads', '**', filename), recursive=True)
            if not matches:
                return jsonify({'status': 'not_found', 'message': '尚未保存绘制状态'}), 404
            latest = max(matches, key=os.path.getmtime)
        with open(latest, 'r', encoding='utf-8') as f:
            state_data = json.load(f)
        return jsonify({'status': 'success', 'state': state_data}), 200
    except Exception as e:
        app.logger.error(f"读取查看器状态失败: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500


def _research_annotation_directory(case_id):
    return os.path.join(app.root_path, 'datasets', 'research_annotations', f'case_{case_id}')


def _research_annotation_access(case_id):
    if not require_qptiff_login():
        return None, (jsonify({'error': 'Unauthorized'}), 401)
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return None, (jsonify({'error': '病例不存在或无权操作'}), 404)
    return case_row, None


@app.route('/api/qptiff_workflow/cases/<int:case_id>/research_annotations', methods=['POST', 'GET'])
def research_annotations(case_id):
    """研究用逐区域快照；与日常 viewer_state 完全独立，永不覆盖旧版本。"""
    case_row, error = _research_annotation_access(case_id)
    if error:
        return error
    directory = _research_annotation_directory(case_id)
    if request.method == 'GET':
        records = []
        if os.path.isdir(directory):
            for name in os.listdir(directory):
                if not name.endswith('.json'):
                    continue
                try:
                    with open(os.path.join(directory, name), encoding='utf-8') as stream:
                        record = json.load(stream)
                    summary = {key: record[key] for key in (
                        'id', 'source', 'region_id', 'region_name', 'saved_at',
                        'saved_by', 'cell_count', 'image_md5'
                    )}
                    # Viewer region IDs can be reused after reopening a slice.
                    summary['research_type'] = record.get('research_type', 'segmentation')
                    summary['roi_l0_bounds'] = record.get('roi_l0_bounds')
                    records.append(summary)
                except (OSError, ValueError, KeyError) as exc:
                    app.logger.warning('跳过损坏的研究标注快照 %s: %s', name, exc)
        records.sort(key=lambda item: item['saved_at'], reverse=True)
        return jsonify({'status': 'success', 'records': records})

    if get_qptiff_session_role() not in {'doctor', 'admin'}:
        return jsonify({'error': '仅医生或管理员可保存研究标注'}), 403
    if request.content_length and request.content_length > 25 * 1024 * 1024:
        return jsonify({'error': '标注数据超过 25 MB'}), 413
    data = request.get_json(silent=True) or {}
    research_type = data.get('research_type', 'segmentation')
    if research_type not in {'segmentation', 'detection'}:
        return jsonify({'error': '研究类型无效'}), 400
    source = data.get('source')
    region_id = str(data.get('region_id') or '').strip()
    state = data.get('state')
    if source not in {'model', 'doctor'} or not region_id or not isinstance(state, dict):
        return jsonify({'error': '缺少有效的标注来源、区域或状态'}), 400
    area_features = state.get('areaFeatures')
    draw_features = state.get('drawFeatures')
    if (not isinstance(area_features, list) or len(area_features) != 1
            or not isinstance(area_features[0], dict)
            or str(area_features[0].get('id')) != region_id
            or not isinstance(draw_features, list)
            or any(not isinstance(feature, dict) for feature in draw_features)):
        return jsonify({'error': '快照必须只包含所选的一个区域及其细胞'}), 400
    for feature in draw_features:
        properties = feature.get('properties') or {}
        if not isinstance(properties, dict):
            return jsonify({'error': '细胞标注属性格式无效'}), 400
        assigned = properties.get('regionId')
        if assigned not in (None, '', -1, '-1') and str(assigned) != region_id:
            return jsonify({'error': '快照包含其他区域的细胞'}), 400
    roi_bounds = data.get('roi_l0_bounds')
    if (not isinstance(roi_bounds, dict)
            or any(not isinstance(roi_bounds.get(key), (int, float)) for key in ('left', 'top', 'width', 'height'))
            or abs(roi_bounds['width'] - 512) > 0.01
            or abs(roi_bounds['height'] - 512) > 0.01):
        return jsonify({'error': '研究标注区域必须是 L0 512×512 像素'}), 400
    image_md5 = str(data.get('image_md5') or '').strip().lower()
    if image_md5 != (case_row.qptiff_md5 or '').lower():
        return jsonify({'error': '当前切片与病例文件不一致'}), 400
    snapshot_id = uuid.uuid4().hex
    record = {
        'id': snapshot_id,
        'research_type': research_type,
        'source': source,
        'region_id': region_id,
        'region_name': str(data.get('region_name') or region_id)[:200],
        'saved_at': datetime.now(timezone.utc).isoformat(),
        'saved_by': session.get('qptiff_username'),
        'case_id': case_id,
        'image_md5': image_md5,
        'roi_l0_bounds': roi_bounds,
        'pixel_size_um': data.get('pixel_size_um'),
        'model_note': str(data.get('model_note') or '')[:200],
        'cell_count': len(draw_features),
        'state': state,
    }
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, f'{snapshot_id}.json')
    with open(path, 'x', encoding='utf-8') as stream:
        json.dump(record, stream, ensure_ascii=False)
    return jsonify({'status': 'success', 'record': {
        key: record[key] for key in ('id', 'source', 'region_id', 'region_name',
                                    'saved_at', 'saved_by', 'cell_count', 'image_md5', 'model_note')
    }}), 201


@app.route('/api/qptiff_workflow/cases/<int:case_id>/research_annotations/<snapshot_id>', methods=['GET', 'DELETE'])
def get_research_annotation(case_id, snapshot_id):
    """Read one immutable snapshot for preview without changing viewer state."""
    case_row, error = _research_annotation_access(case_id)
    if error:
        return error
    if not re.fullmatch(r'[0-9a-f]{32}', snapshot_id):
        return jsonify({'error': '快照编号无效'}), 400
    path = os.path.join(_research_annotation_directory(case_id), f'{snapshot_id}.json')
    try:
        with open(path, encoding='utf-8') as stream:
            record = json.load(stream)
    except FileNotFoundError:
        return jsonify({'error': '快照不存在'}), 404
    except (OSError, ValueError):
        return jsonify({'error': '快照无法读取'}), 500
    if (not isinstance(record, dict) or record.get('id') != snapshot_id
            or record.get('case_id') != case_id
            or str(record.get('image_md5', '')).lower() != str(case_row.qptiff_md5 or '').lower()):
        return jsonify({'error': '快照与当前病例不一致'}), 409
    if request.method == 'DELETE':
        try:
            os.remove(path)
        except FileNotFoundError:
            return jsonify({'error': '快照不存在'}), 404
        except OSError:
            app.logger.exception('删除研究标注快照失败')
            return jsonify({'error': '删除失败，请稍后重试'}), 500
        return jsonify({'status': 'success', 'message': '研究标注快照已删除'})
    response = jsonify({'status': 'success', 'record': record})
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/api/qptiff_workflow/cases/<int:case_id>/research_annotations/export', methods=['GET'])
def export_research_annotations(case_id):
    _, error = _research_annotation_access(case_id)
    if error:
        return error
    directory = _research_annotation_directory(case_id)
    if not os.path.isdir(directory):
        return jsonify({'error': '尚无研究标注快照'}), 404
    buffer = BytesIO()
    written = 0
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(os.listdir(directory)):
            if re.fullmatch(r'[0-9a-f]{32}\.json', name):
                archive.write(os.path.join(directory, name), arcname=name)
                written += 1
    if not written:
        return jsonify({'error': '尚无研究标注快照'}), 404
    buffer.seek(0)
    return send_file(buffer, mimetype='application/zip', as_attachment=True,
                     download_name=f'case_{case_id}_research_annotations.zip')


# ---------------------------------------------------------------------------
# P4：审计查询、病例组合查询、导出与病例时间线
# 设计见 docx/审计与查询统计方案-待审核.md §7.1
# ---------------------------------------------------------------------------

AUDIT_EXPORT_MAX_ROWS = 50000
AUDIT_EXPORT_PDF_MAX_ROWS = 5000
AUDIT_PAGE_SIZE_DEFAULT = 50
AUDIT_PAGE_SIZE_MAX = 500

AUDIT_CATEGORY_LABELS = {
    "workflow": "工作流",
    "annotation": "标注",
    "signature": "签名",
    "report": "报告",
    "time": "时点",
    "audit": "审计操作",
}

AUDIT_WORKFLOW_ACTION_LABELS = {
    "case_create": "创建病例",
    "case_assign_doctor": "指派检测医生",
    "probe_update": "修改探针",
    "case_assign_reviewer": "转交审核",
    "case_reject_to_doctor": "审核退回",
    "case_archive": "审核归档",
}

AUDIT_SIGNATURE_ACTION_LABELS = {
    "signature_upload": "上传签名",
    "signature_clear": "清空签名",
    "signature_apply_pdf": "签名写入报告",
}

AUDIT_REPORT_ACTION_LABELS = {
    "report_generate": "生成报告",
    "report_download": "下载报告",
    "report_integrity_mismatch": "报告完整性异常",
}

AUDIT_TIME_ACTION_LABELS = {
    "time_confirm": "确认时点",
    "time_correct": "更正时点",
}

AUDIT_ANNOTATION_ACTION_LABELS = {
    "init": "首次保存基线",
    "save": "标注保存",
    "noop": "标注保存（无变更）",
    "add": "新增",
    "delete": "删除",
    "modify": "修改",
}

AUDIT_META_ACTION_LABELS = {
    "audit_export": "导出审计日志",
    "statistics_export": "导出统计报表",
}

AUDIT_TARGET_LABELS = {
    "case": "病例",
    "probe": "探针",
    "region": "区域",
    "cell": "细胞",
    "signal": "信号",
    "summary": "判读计数",
    "annotation": "标注汇总",
    "signature": "签名",
    "report": "报告",
    "time": "时点",
    "audit": "审计",
    "statistics": "统计报表",
}

CASE_TIME_FIELD_MAP = {
    "created": QptiffWorkflowCaseTable.created_at,
    "updated": QptiffWorkflowCaseTable.updated_at,
    "submitted": QptiffWorkflowCaseTable.submitted_at,
    "detected": QptiffWorkflowCaseTable.detected_at,
    "report_submitted": QptiffWorkflowCaseTable.report_submitted_at,
    "review_archived": QptiffWorkflowCaseTable.review_archived_at,
}

SIGNAL_COLOR_MAP = {
    "red": QptiffCaseRegionStat.signal_red,
    "green": QptiffCaseRegionStat.signal_green,
    "yellow": QptiffCaseRegionStat.signal_yellow,
}


def _audit_action_label(category, action, target_type=None):
    if category == "workflow":
        return AUDIT_WORKFLOW_ACTION_LABELS.get(action, action)
    if category == "signature":
        return AUDIT_SIGNATURE_ACTION_LABELS.get(action, action)
    if category == "report":
        return AUDIT_REPORT_ACTION_LABELS.get(action, action)
    if category == "time":
        return AUDIT_TIME_ACTION_LABELS.get(action, action)
    if category == "annotation":
        label = AUDIT_ANNOTATION_ACTION_LABELS.get(action, action)
        target = AUDIT_TARGET_LABELS.get(target_type or "", "")
        if action in ("add", "delete", "modify") and target:
            return "{}{}".format(label, target)
        return label
    if category == "audit":
        # 历史数据：统计导出曾复用 audit_export，靠 target_type 区分
        if action == "audit_export" and target_type == "statistics":
            return "导出统计报表"
        return AUDIT_META_ACTION_LABELS.get(action, action)
    return action


def _parse_query_dt(value, end_of_day=False):
    """解析查询时间参数。

    支持 `YYYY-MM-DD`、`YYYY-MM-DDTHH:MM`、带时区的 ISO8601。
    不带时区的时间按本地时间（UTC+8）解释，返回数据库使用的 naive UTC。
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if len(text) == 10 and text[4] == "-":
            parsed = datetime.strptime(text, "%Y-%m-%d")
            if end_of_day:
                parsed = parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
            parsed = parsed.replace(tzinfo=LOCAL_TZ)
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=LOCAL_TZ)
    except ValueError:
        raise ValueError("时间参数无法解析：{}".format(text))
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _query_int(name, default=None, minimum=None, maximum=None):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("参数 {} 必须是整数".format(name))
    if minimum is not None and value < minimum:
        value = minimum
    if maximum is not None and value > maximum:
        value = maximum
    return value


def _query_multi(name):
    raw = request.args.get(name) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


def _paginate(query, serializer, default_size=AUDIT_PAGE_SIZE_DEFAULT):
    page = _query_int("page", 1, 1)
    page_size = _query_int("page_size", default_size, 1, AUDIT_PAGE_SIZE_MAX)
    total = query.order_by(None).count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "items": [serializer(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if page_size else 0,
    }


def _local_text(value):
    if not value:
        return ""
    return (value + LOCAL_SHIFT).strftime("%Y-%m-%d %H:%M:%S")


def _audit_row_dict(row, with_detail=False):
    data = {
        "audit_id": row.audit_id,
        "case_id": row.case_id,
        "pathology_no": row.pathology_no or "",
        "category": row.category or "",
        "category_label": AUDIT_CATEGORY_LABELS.get(row.category or "", row.category or ""),
        "action": row.action or "",
        "action_label": _audit_action_label(row.category, row.action, row.target_type),
        "target_type": row.target_type or "",
        "target_type_label": AUDIT_TARGET_LABELS.get(row.target_type or "", row.target_type or ""),
        "target_id": row.target_id or "",
        "summary": row.change_summary or "",
        "reason": row.reason or "",
        "operator": row.operator_username or "",
        "operator_user_id": row.operator_user_id,
        "operator_role": row.operator_role or "",
        "occurred_at": _isoformat_utc(row.occurred_at),
        "occurred_at_local": _local_text(row.occurred_at),
        "software_version": row.software_version or "",
        "model_version": row.model_version or "",
        "actor_ip": row.actor_ip or "",
        "source": row.source or "live",
        "batch_id": row.batch_id or "",
    }
    if with_detail:
        data["recorded_at"] = _isoformat_utc(row.recorded_at)
        data["before_raw"] = row.before_json
        data["after_raw"] = row.after_json
        data["before"] = json.loads(row.before_json) if row.before_json else None
        data["after"] = json.loads(row.after_json) if row.after_json else None
    return data


def _apply_audit_filters(query):
    """把请求参数套到审计查询上；非管理员强制只看自己的操作与自己经手的病例。"""
    role_code = get_qptiff_session_role()
    username = session.get("qptiff_username") or ""
    if role_code != "admin":
        query = query.filter(QptiffAuditLog.operator_username == username)
        permitted_ids = [
            row[0] for row in
            _workflow_case_query_for_current_user()
            .with_entities(QptiffWorkflowCaseTable.case_id).all()
        ]
        query = query.filter(QptiffAuditLog.case_id.in_(permitted_ids or [0]))

    case_id = _query_int("case_id")
    if case_id:
        query = query.filter(QptiffAuditLog.case_id == case_id)

    pathology_no = (request.args.get("pathology_no") or "").strip()
    if pathology_no:
        query = query.filter(QptiffAuditLog.pathology_no.like("%{}%".format(pathology_no)))

    operator = (request.args.get("operator") or "").strip()
    if operator:
        query = query.filter(QptiffAuditLog.operator_username.like("%{}%".format(operator)))

    role_filter = (request.args.get("role") or "").strip()
    if role_filter:
        query = query.filter(QptiffAuditLog.operator_role == role_filter)

    categories = _query_multi("category")
    if categories:
        query = query.filter(QptiffAuditLog.category.in_(categories))

    actions = _query_multi("action")
    if actions:
        query = query.filter(QptiffAuditLog.action.in_(actions))

    target_type = (request.args.get("target_type") or "").strip()
    if target_type:
        query = query.filter(QptiffAuditLog.target_type == target_type)

    target_id = (request.args.get("target_id") or "").strip()
    if target_id:
        query = query.filter(QptiffAuditLog.target_id.like("%{}%".format(target_id)))

    source = (request.args.get("source") or "").strip()
    if source:
        query = query.filter(QptiffAuditLog.source == source)

    keyword = (request.args.get("q") or "").strip()
    if keyword:
        like = "%{}%".format(keyword)
        query = query.filter(
            db.or_(
                QptiffAuditLog.change_summary.like(like),
                QptiffAuditLog.reason.like(like),
                QptiffAuditLog.pathology_no.like(like),
                QptiffAuditLog.target_id.like(like),
            )
        )

    start = _parse_query_dt(request.args.get("start"))
    end = _parse_query_dt(request.args.get("end"), end_of_day=True)
    if start:
        query = query.filter(QptiffAuditLog.occurred_at >= start)
    if end:
        query = query.filter(QptiffAuditLog.occurred_at <= end)
    return query


def _apply_audit_sort(query):
    sort = (request.args.get("sort") or "occurred_at:desc").lower()
    field, _, direction = sort.partition(":")
    column_map = {
        "occurred_at": QptiffAuditLog.occurred_at,
        "recorded_at": QptiffAuditLog.recorded_at,
        "audit_id": QptiffAuditLog.audit_id,
    }
    column = column_map.get(field, QptiffAuditLog.occurred_at)
    if direction == "asc":
        return query.order_by(column.asc(), QptiffAuditLog.audit_id.asc())
    return query.order_by(column.desc(), QptiffAuditLog.audit_id.desc())


def _apply_case_filters(query):
    """病例组合查询：时段、探针、信号颜色、人员、状态、编号。"""
    pathology_no = (request.args.get("pathology_no") or "").strip()
    if pathology_no:
        query = query.filter(QptiffWorkflowCaseTable.pathology_no.like("%{}%".format(pathology_no)))

    patient_name = (request.args.get("patient_name") or "").strip()
    if patient_name:
        query = query.filter(QptiffWorkflowCaseTable.patient_name.like("%{}%".format(patient_name)))

    probe_name = (request.args.get("probe_name") or "").strip()
    if probe_name:
        query = query.filter(QptiffWorkflowCaseTable.probe_name.like("%{}%".format(probe_name)))

    probe_type = (request.args.get("probe_type") or "").strip()
    if probe_type:
        query = query.filter(QptiffWorkflowCaseTable.probe_type == probe_type)

    statuses = _query_multi("status")
    if statuses:
        query = query.filter(QptiffWorkflowCaseTable.status.in_(statuses))

    for key, column in (
        ("submitter", QptiffWorkflowCaseTable.submitter_username),
        ("doctor", QptiffWorkflowCaseTable.assigned_doctor_username),
        ("reviewer", QptiffWorkflowCaseTable.assigned_reviewer_username),
    ):
        value = (request.args.get(key) or "").strip()
        if value:
            query = query.filter(column == value)

    start = _parse_query_dt(request.args.get("start"))
    end = _parse_query_dt(request.args.get("end"), end_of_day=True)
    time_field = (request.args.get("time_field") or "created").strip()
    column = CASE_TIME_FIELD_MAP.get(time_field)
    if column is None:
        raise ValueError("time_field 仅支持：{}".format("、".join(CASE_TIME_FIELD_MAP)))
    if start:
        query = query.filter(column >= start)
    if end:
        query = query.filter(column <= end)

    signal_color = (request.args.get("signal_color") or "").strip()
    if signal_color:
        query = _apply_signal_color_filter(query, signal_color)
    return query


def _audit_export_rows(query):
    headers = [
        "时间(本地 UTC+8)", "时间(UTC)", "病例ID", "病例编号", "探针",
        "类别", "动作", "对象类型", "对象标识", "摘要", "原因",
        "操作人", "角色", "IP", "软件版本", "模型版本", "来源",
    ]
    rows = []
    for row in query.all():
        rows.append([
            _local_text(row.occurred_at),
            row.occurred_at.strftime("%Y-%m-%d %H:%M:%S") if row.occurred_at else "",
            row.case_id,
            row.pathology_no or "",
            _probe_from_payload(row),
            AUDIT_CATEGORY_LABELS.get(row.category or "", row.category or ""),
            _audit_action_label(row.category, row.action, row.target_type),
            AUDIT_TARGET_LABELS.get(row.target_type or "", row.target_type or ""),
            row.target_id or "",
            row.change_summary or "",
            (row.reason or "").replace("\n", " "),
            row.operator_username or "",
            row.operator_role or "",
            row.actor_ip or "",
            row.software_version or "",
            row.model_version or "",
            "迁移" if (row.source or "") == "migrated" else "实时",
        ])
    return headers, rows


def _probe_from_payload(row):
    """探针名存在审计前后值 JSON 里（审核表没有独立探针列）。"""
    for raw in (row.after_json, row.before_json):
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        if isinstance(payload, dict) and payload.get("probe_name"):
            return payload["probe_name"]
    return ""


@app.route('/api/qptiff_workflow/cases/query', methods=['GET'])
def qptiff_workflow_cases_query():
    """病例组合查询（需求 1）：时段 / 探针 / 信号颜色 / 人员 / 状态。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    try:
        query = _apply_case_filters(_workflow_case_query_for_current_user())
        sort = (request.args.get("sort") or "case_id:desc").lower()
        ascending = sort.endswith(":asc")
        query = query.order_by(
            QptiffWorkflowCaseTable.case_id.asc() if ascending else QptiffWorkflowCaseTable.case_id.desc()
        )
        result = _paginate(query, _serialize_workflow_case)
        result["filters"] = {
            key: request.args.get(key, "")
            for key in ("start", "end", "time_field", "probe_name", "probe_type",
                        "signal_color", "doctor", "reviewer", "submitter", "status", "pathology_no")
        }
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route('/api/qptiff_audit/logs', methods=['GET'])
def qptiff_audit_logs():
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    try:
        query = _apply_audit_sort(_apply_audit_filters(QptiffAuditLog.query))
        return jsonify(_paginate(query, _audit_row_dict))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route('/api/qptiff_audit/logs/<int:audit_id>', methods=['GET'])
def qptiff_audit_log_detail(audit_id):
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    row = QptiffAuditLog.query.get(audit_id)
    if row is None:
        return jsonify({"error": "审计记录不存在"}), 404
    if get_qptiff_session_role() != "admin":
        permitted_ids = [
            item[0] for item in
            _workflow_case_query_for_current_user()
            .with_entities(QptiffWorkflowCaseTable.case_id).all()
        ]
        if row.operator_username != (session.get("qptiff_username") or "") or row.case_id not in (permitted_ids or [0]):
            return jsonify({"error": "无权查看该审计记录"}), 403
    return jsonify(_audit_row_dict(row, with_detail=True))


@app.route('/api/qptiff_audit/filters', methods=['GET'])
def qptiff_audit_filters():
    """筛选下拉的可选值。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    base = _apply_audit_filters(QptiffAuditLog.query)
    sub = base.with_entities(
        QptiffAuditLog.category, QptiffAuditLog.action, QptiffAuditLog.target_type,
        QptiffAuditLog.operator_username, QptiffAuditLog.operator_role,
    ).distinct().limit(5000).all()
    categories, actions, targets, operators, roles = set(), set(), set(), set(), set()
    for category, action, target_type, operator, role in sub:
        if category:
            categories.add(category)
        if action:
            actions.add(action)
        if target_type:
            targets.add(target_type)
        if operator:
            operators.add(operator)
        if role:
            roles.add(role)
    probe_types = [
        row[0] for row in
        db.session.query(QptiffWorkflowCaseTable.probe_type).distinct().all() if row[0]
    ]
    action_labels = {}
    for category in categories:
        for action in actions:
            label = _audit_action_label(category, action, None)
            if label != action:
                action_labels.setdefault(action, label)
    return jsonify({
        "categories": [
            {"value": key, "label": label}
            for key, label in AUDIT_CATEGORY_LABELS.items() if key in categories
        ],
        "actions": [
            {"value": key, "label": action_labels.get(key, key)} for key in sorted(actions)
        ],
        "target_types": [
            {"value": key, "label": AUDIT_TARGET_LABELS.get(key, key)} for key in sorted(targets)
        ],
        "operators": sorted(operators),
        "roles": sorted(roles),
        "probe_types": sorted(probe_types),
    })


@app.route('/api/qptiff_audit/logs/export', methods=['GET'])
def qptiff_audit_export():
    """导出审计查询结果；导出动作本身也写一条审计。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    fmt = (request.args.get("format") or "csv").lower()
    if fmt not in ("csv", "xlsx", "pdf"):
        return jsonify({"error": "format 仅支持 csv / xlsx / pdf"}), 400
    try:
        query = _apply_audit_sort(_apply_audit_filters(QptiffAuditLog.query))
        total = query.count()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    limit = AUDIT_EXPORT_PDF_MAX_ROWS if fmt == "pdf" else AUDIT_EXPORT_MAX_ROWS
    if total == 0:
        return jsonify({"error": "当前条件没有可导出的记录"}), 404
    if total > limit:
        return jsonify({
            "error": "命中 {} 条，超过 {} 导出的上限 {} 条，请缩小时间范围或增加筛选条件".format(
                total, fmt.upper(), limit
            )
        }), 400

    headers, rows = _audit_export_rows(query)
    stamp = _local_text(datetime.utcnow()).replace("-", "").replace(":", "").replace(" ", "_")
    filename = "audit_logs_{}".format(stamp)

    if fmt == "csv":
        payload = audit_export.build_csv(headers, rows)
        mimetype = "text/csv; charset=utf-8"
        download_name = filename + ".csv"
    elif fmt == "xlsx":
        payload = audit_export.build_xlsx(headers, rows, sheet_name="审计日志")
        mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        download_name = filename + ".xlsx"
    else:
        payload = audit_export.build_pdf(
            "审计日志导出",
            [
                "导出时间：{}（本地 UTC+8）".format(_local_text(datetime.utcnow())),
                "导出人：{}（{}）".format(session.get("qptiff_username") or "", get_qptiff_session_role() or ""),
                "筛选条件：{}".format(request.query_string.decode("utf-8") or "无"),
                "记录数：{}".format(len(rows)),
            ],
            headers,
            rows,
        )
        mimetype = "application/pdf"
        download_name = filename + ".pdf"

    try:
        _write_audit(
            None,
            "audit",
            "audit_export",
            target_type="audit",
            target_id=fmt,
            after={
                "format": fmt,
                "rows": len(rows),
                "filters": request.args.to_dict(flat=True),
            },
            summary="导出审计日志 {} 条（{}）".format(len(rows), fmt.upper()),
            reason="审计查询导出",
        )
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        app.logger.error(f"写审计导出记录失败: {exc}")

    return send_file(
        BytesIO(payload),
        mimetype=mimetype,
        as_attachment=True,
        download_name=download_name,
    )


@app.route('/api/qptiff_audit/cases/<int:case_id>/timeline', methods=['GET'])
def qptiff_case_timeline(case_id):
    """病例全生命周期：四个时点、关键审计、报告归档哈希、最新标注快照。"""
    if not require_qptiff_login():
        return jsonify({"error": "Unauthorized"}), 401
    case_row = _get_workflow_case_for_current_user(case_id)
    if not case_row:
        return jsonify({"error": "病例不存在或无权查看"}), 404

    events = (
        QptiffCaseTimeEvent.query
        .filter_by(case_id=case_id)
        .order_by(QptiffCaseTimeEvent.event_at.asc(), QptiffCaseTimeEvent.event_id.asc())
        .all()
    )
    archives = (
        QptiffReportArchive.query
        .filter_by(case_id=case_id)
        .order_by(QptiffReportArchive.archived_at.asc(), QptiffReportArchive.id.asc())
        .all()
    )
    logs = (
        QptiffAuditLog.query
        .filter_by(case_id=case_id)
        .order_by(QptiffAuditLog.audit_id.desc())
        .limit(1000)
        .all()
    )
    snapshot = (
        QptiffAnnotationSnapshot.query
        .filter_by(case_id=case_id)
        .order_by(QptiffAnnotationSnapshot.version.desc())
        .first()
    )

    latest_archive = archives[-1] if archives else None
    current_sha = None
    if case_row.workflow_pdf_path:
        abs_path = os.path.join(app.root_path, case_row.workflow_pdf_path.lstrip("/"))
        if not os.path.isfile(abs_path):
            abs_path = case_row.workflow_pdf_path
        current_sha = _file_sha256(abs_path)

    return jsonify({
        "case": _serialize_workflow_case(case_row),
        "time_events": [
            {
                "event_id": event.event_id,
                "time_type": event.time_type,
                "time_label": TIME_TYPE_LABELS.get(event.time_type, event.time_type),
                "event_kind": event.event_kind,
                "event_at": _isoformat_utc(event.event_at),
                "event_at_local": _local_text(event.event_at),
                "reason": event.reason or "",
                "supersedes_event_id": event.supersedes_event_id,
                "operator": event.operator_username or "",
            }
            for event in events
        ],
        "report_archives": [
            {
                "id": archive.id,
                "pdf_sha256": archive.pdf_sha256,
                "file_size": archive.file_size,
                "archived_at": _isoformat_utc(archive.archived_at),
                "archived_at_local": _local_text(archive.archived_at),
                "archived_by": archive.archived_by or "",
                "audit_id": archive.audit_id,
                "is_final": archive.is_final,
            }
            for archive in archives
        ],
        "report_integrity": {
            "current_sha256": current_sha,
            "archived_sha256": latest_archive.pdf_sha256 if latest_archive else None,
            "match": bool(latest_archive and current_sha and current_sha == latest_archive.pdf_sha256),
        },
        "annotation_snapshot": None if snapshot is None else {
            "version": snapshot.version,
            "region_count": snapshot.region_count,
            "cell_count": snapshot.cell_count,
            "signal_count": snapshot.signal_count,
            "created_by": snapshot.created_by or "",
            "created_at": _isoformat_utc(snapshot.created_at),
            "audit_batch_id": snapshot.audit_batch_id,
        },
        "audit": [_audit_row_dict(row) for row in logs],
    })



# ---------------------------------------------------------------------------
# 探针字典与判读规则（F33 第二批 S2）
#
# 规则只增不改：调整判读条件 = 新增 rule_version，历史版本永久保留；
# 启用新版本时同探针的其它版本自动停用，保证任一时刻至多一版生效。
# 规则未配置 / 未启用 = 未判定，统计上不进阳性率分母，绝不默认阴性。
# ---------------------------------------------------------------------------

PROBE_ADMIN = require_roles({"admin"}, "仅管理员可维护探针与判读规则")

PROBE_MATCH_LABELS = {
    "code": "按探针编码匹配",
    "name": "按探针名称匹配",
    "type": "按探针类型匹配",
    "type_ambiguous": "探针类型命中多条字典，无法确定规则",
    "no_probe_dict": "探针字典为空",
    "no_probe_match": "病例探针未登记在字典中",
}

PROBE_COMPARATORS = (">", ">=")
PROBE_COMBINE_MODES = ("any", "all")


def _probe_dict_snapshot(row):
    if row is None:
        return None
    return {
        "probe_code": row.probe_code,
        "probe_name": row.probe_name,
        "probe_type": row.probe_type,
        "normal_signal": row.normal_signal,
        "enabled": bool(row.enabled),
        "sort_order": row.sort_order,
        "note": row.note,
    }


def _probe_rule_snapshot(row):
    if row is None:
        return None
    return {
        "probe_code": row.probe_code,
        "rule_version": row.rule_version,
        "cell_red_min": row.cell_red_min,
        "cell_green_min": row.cell_green_min,
        "cell_yellow_min": row.cell_yellow_min,
        "region_abnormal_ratio": (
            float(row.region_abnormal_ratio) if row.region_abnormal_ratio is not None else None
        ),
        "region_comparator": row.region_comparator,
        "case_combine": row.case_combine,
        "enabled": bool(row.enabled),
        "effective_from": _isoformat_utc(row.effective_from) if row.effective_from else None,
        "reason": row.reason,
    }


def _probe_rule_json(row):
    data = _probe_rule_snapshot(row) or {}
    data.update({
        "id": row.id,
        "created_by": row.created_by or "",
        "created_at": _isoformat_utc(row.created_at) if row.created_at else None,
    })
    return data


def _match_probe_row(rows, probe_name, probe_type):
    """在给定的字典行里匹配病例探针。只认精确匹配（忽略大小写），不做模糊猜测。"""
    folded_name = (probe_name or "").strip().casefold()
    folded_type = (probe_type or "").strip().casefold()

    if folded_name:
        for row in rows:
            if (row.probe_code or "").strip().casefold() == folded_name:
                return row, "code"
        for row in rows:
            if (row.probe_name or "").strip().casefold() == folded_name:
                return row, "name"

    if folded_type:
        hits = [row for row in rows if (row.probe_type or "").strip().casefold() == folded_type]
        if len(hits) == 1:
            return hits[0], "type"
        if len(hits) > 1:
            return None, "type_ambiguous"

    return None, "no_probe_match"


def _match_probe_dict(probe_name, probe_type):
    rows = QptiffProbeDict.query.filter_by(enabled=1).all()
    if not rows:
        return None, "no_probe_dict"
    return _match_probe_row(rows, probe_name, probe_type)


def _active_probe_rule(probe_code, at=None):
    if not probe_code:
        return None
    moment = at or datetime.utcnow()
    return (
        QptiffProbeRule.query
        .filter(QptiffProbeRule.probe_code == probe_code)
        .filter(QptiffProbeRule.enabled == 1)
        .filter(db.or_(
            QptiffProbeRule.effective_from.is_(None),
            QptiffProbeRule.effective_from <= moment,
        ))
        .order_by(QptiffProbeRule.rule_version.desc())
        .first()
    )


def _probe_rule_for_case(case_row):
    """病例当前生效的规则。任何异常都退化为 None（未判定），不能挡住标注保存。"""
    try:
        probe, _reason = _match_probe_dict(
            getattr(case_row, "probe_name", ""), getattr(case_row, "probe_type", "")
        )
        if probe is None:
            return None
        return _active_probe_rule(probe.probe_code)
    except Exception as exc:  # 表缺失 / 库异常时不影响标注保存
        logger.warning("获取探针规则失败，按未判定处理：%s", exc)
        return None


def _probe_history_json(raw):
    """历史表的 before / after。空值必须返回 None，不能返回 {}。"""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _write_probe_history(probe_code, rule_version, action, before, after, reason):
    db.session.add(QptiffProbeRuleHistory(
        probe_code=(probe_code or "")[:64],
        rule_version=rule_version,
        action=(action or "update")[:16],
        before_json=json.dumps(before, ensure_ascii=False) if before is not None else None,
        after_json=json.dumps(after, ensure_ascii=False) if after is not None else None,
        operator_username=(session.get("qptiff_username") or "")[:45] or None,
        reason=(reason or "").strip() or None,
        occurred_at=datetime.utcnow(),
    ))


def _probe_int_field(payload, key, label, required=False):
    value = payload.get(key)
    if value is None or str(value).strip() == "":
        if required:
            raise ValueError("{}不能为空".format(label))
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("{}必须是整数".format(label))
    if number < 0:
        raise ValueError("{}不能为负数".format(label))
    return number


def _probe_effective_from(payload):
    """前端 datetime-local 值 -> UTC naive。带时区的按 UTC 换算，不带时区的按 UTC 处理。"""
    text = (payload.get("effective_from") or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("生效时间格式不正确")
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def _probe_disable_others(probe_code, keep_rule_id, reason=""):
    """启用某版本时停用同探针其它版本，保证至多一版生效。

    自动停用同样要留痕：不写历史的话，事后只看规则表无法知道旧版本
    是谁、什么时候、因为什么被停掉的。
    """
    others = (
        QptiffProbeRule.query
        .filter(
            QptiffProbeRule.probe_code == probe_code,
            QptiffProbeRule.id != keep_rule_id,
            QptiffProbeRule.enabled == 1,
        )
        .all()
    )
    for other in others:
        before = _probe_rule_snapshot(other)
        other.enabled = 0
        db.session.flush()
        _write_probe_history(
            probe_code, other.rule_version, "disable_auto",
            before, _probe_rule_snapshot(other),
            reason or "启用其它版本，自动停用本版本",
        )
    return len(others)


@app.route('/api/qptiff_probe/catalog', methods=['GET'])
@PROBE_ADMIN
def qptiff_probe_catalog():
    """探针字典 + 各探针全部规则版本 + 病例用量。空字典返回空数组，不报错。"""
    probes = (
        QptiffProbeDict.query
        .order_by(QptiffProbeDict.sort_order.asc(), QptiffProbeDict.probe_code.asc())
        .all()
    )
    rules_by_code = {}
    active_by_code = {}
    rule_rows = (
        QptiffProbeRule.query
        .order_by(QptiffProbeRule.probe_code.asc(), QptiffProbeRule.rule_version.desc())
        .all()
    )
    for rule in rule_rows:
        rules_by_code.setdefault(rule.probe_code, []).append(_probe_rule_json(rule))
        if rule.enabled and rule.probe_code not in active_by_code:
            active_by_code[rule.probe_code] = rule.id

    # 病例用量：同一套匹配规则算「这个探针能管到多少病例」
    usage = {}
    enabled_rows = [row for row in probes if row.enabled]
    if enabled_rows:
        combos = (
            db.session.query(
                QptiffWorkflowCaseTable.probe_name,
                QptiffWorkflowCaseTable.probe_type,
                db.func.count(QptiffWorkflowCaseTable.case_id),
            )
            .group_by(QptiffWorkflowCaseTable.probe_name, QptiffWorkflowCaseTable.probe_type)
            .all()
        )
        for probe_name, probe_type, count in combos:
            matched, _how = _match_probe_row(enabled_rows, probe_name, probe_type)
            if matched is not None:
                usage[matched.probe_code] = usage.get(matched.probe_code, 0) + int(count or 0)

    return jsonify({
        "probes": [
            dict(_probe_dict_snapshot(row), case_count=usage.get(row.probe_code, 0))
            for row in probes
        ],
        "rules": rules_by_code,
        "active_rule_ids": active_by_code,
        "match_labels": PROBE_MATCH_LABELS,
        "comparators": list(PROBE_COMPARATORS),
        "combine_modes": list(PROBE_COMBINE_MODES),
    })


@app.route('/api/qptiff_probe/candidates', methods=['GET'])
@PROBE_ADMIN
def qptiff_probe_candidates():
    """从病例表取探针名称 / 类型候选值，用于新增探针时选填。"""
    names = [
        row[0].strip()
        for row in db.session.query(QptiffWorkflowCaseTable.probe_name).distinct().all()
        if (row[0] or "").strip()
    ]
    types = [
        row[0].strip()
        for row in db.session.query(QptiffWorkflowCaseTable.probe_type).distinct().all()
        if (row[0] or "").strip()
    ]
    return jsonify({"probe_names": sorted(set(names)), "probe_types": sorted(set(types))})


@app.route('/api/qptiff_probe/dict', methods=['POST'])
@PROBE_ADMIN
def qptiff_probe_dict_save():
    """新增或更新探针。改已有探针必须填原因；停用用 enabled=0，不提供删除。"""
    payload = request.get_json(silent=True) or {}
    probe_code = (payload.get("probe_code") or "").strip()
    if not probe_code:
        return jsonify({"error": "探针编码不能为空"}), 400
    if len(probe_code) > 64:
        return jsonify({"error": "探针编码不能超过 64 个字符"}), 400

    reason = (payload.get("reason") or "").strip()
    row = QptiffProbeDict.query.filter_by(probe_code=probe_code).first()
    action = "create" if row is None else "update"
    if action == "update" and not reason:
        return jsonify({"error": "修改探针必须填写变更原因"}), 400

    before = _probe_dict_snapshot(row)
    if row is None:
        row = QptiffProbeDict(probe_code=probe_code, created_at=datetime.utcnow())
        row.created_by = (session.get("qptiff_username") or "")[:45] or None
        db.session.add(row)

    # 只有显式提交的字段才覆盖：前端局部保存（只改名）不会把类型 / 正常信号清空
    for field, maxlen in (
        ("probe_name", 128),
        ("probe_type", 64),
        ("normal_signal", 32),
    ):
        if field in payload:
            setattr(row, field, (payload.get(field) or "").strip()[:maxlen] or None)
    if "note" in payload:
        row.note = (payload.get("note") or "").strip() or None
    if "enabled" in payload:
        row.enabled = 1 if payload.get("enabled") else 0
    if "sort_order" in payload:
        try:
            row.sort_order = _probe_int_field(payload, "sort_order", "排序值") or 0
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    row.updated_at = datetime.utcnow()

    db.session.flush()
    after = _probe_dict_snapshot(row)
    _write_probe_history(probe_code, None, "dict_" + action, before, after, reason)
    db.session.commit()
    return jsonify({"ok": True, "action": action, "probe": dict(after, case_count=0)})


def _probe_rule_payload(payload):
    red_min = _probe_int_field(payload, "cell_red_min", "红点下限")
    green_min = _probe_int_field(payload, "cell_green_min", "绿点下限")
    yellow_min = _probe_int_field(payload, "cell_yellow_min", "黄点下限")
    if red_min is None and green_min is None and yellow_min is None:
        raise ValueError("至少配置一个颜色下限，否则规则无法判定任何细胞")

    ratio_raw = payload.get("region_abnormal_ratio")
    if ratio_raw is None or str(ratio_raw).strip() == "":
        ratio = 0.5
    else:
        try:
            ratio = float(str(ratio_raw).strip())
        except (TypeError, ValueError):
            raise ValueError("异常细胞占比阈值必须是数字")
        if not (0.0 <= ratio <= 1.0):
            raise ValueError("异常细胞占比阈值必须在 0 ~ 1 之间")

    comparator = (payload.get("region_comparator") or ">=").strip()
    if comparator not in PROBE_COMPARATORS:
        raise ValueError("比较符仅支持 > 或 >=")
    combine = (payload.get("case_combine") or "any").strip().lower()
    if combine not in PROBE_COMBINE_MODES:
        raise ValueError("病例合成方式仅支持 any 或 all")

    return {
        "cell_red_min": red_min,
        "cell_green_min": green_min,
        "cell_yellow_min": yellow_min,
        "region_abnormal_ratio": ratio,
        "region_comparator": comparator,
        "case_combine": combine,
        "enabled": 1 if payload.get("enabled") else 0,
        "effective_from": _probe_effective_from(payload),
    }


@app.route('/api/qptiff_probe/rules', methods=['POST'])
@PROBE_ADMIN
def qptiff_probe_rule_create():
    """新增规则版本。规则不改旧版：同一探针版本号自动 +1。"""
    payload = request.get_json(silent=True) or {}
    probe_code = (payload.get("probe_code") or "").strip()
    reason = (payload.get("reason") or "").strip()
    if not probe_code:
        return jsonify({"error": "探针编码不能为空"}), 400
    if not reason:
        return jsonify({"error": "新增规则必须填写变更原因"}), 400

    probe = QptiffProbeDict.query.filter_by(probe_code=probe_code).first()
    if probe is None:
        return jsonify({"error": "探针 {} 不在字典中，请先新增探针".format(probe_code)}), 400

    try:
        values = _probe_rule_payload(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    current_max = (
        db.session.query(db.func.max(QptiffProbeRule.rule_version))
        .filter(QptiffProbeRule.probe_code == probe_code)
        .scalar()
    )
    version = int(current_max or 0) + 1

    row = QptiffProbeRule(
        probe_code=probe_code,
        rule_version=version,
        created_by=(session.get("qptiff_username") or "")[:45] or None,
        created_at=datetime.utcnow(),
        reason=reason,
        **values
    )
    db.session.add(row)
    db.session.flush()
    after = _probe_rule_snapshot(row)
    _write_probe_history(
        probe_code, version, "create", None, after,
        "{}（新建 v{}）".format(reason, version),
    )
    if row.enabled:
        _probe_disable_others(
            probe_code, row.id, "启用新建的 v{}，自动停用旧版本".format(version)
        )
    try:
        db.session.commit()
    except Exception as exc:  # 并发下可能撞 (probe_code, rule_version) 唯一键
        db.session.rollback()
        return jsonify({"error": "规则版本冲突，请刷新后重试：{}".format(exc)}), 409
    return jsonify({"ok": True, "rule": _probe_rule_json(row)})


@app.route('/api/qptiff_probe/rules/<int:rule_id>/toggle', methods=['POST'])
@PROBE_ADMIN
def qptiff_probe_rule_toggle(rule_id):
    """启用 / 停用某个规则版本。启用时同探针其它版本自动停用。"""
    payload = request.get_json(silent=True) or {}
    reason = (payload.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "启用或停用规则必须填写原因"}), 400

    row = QptiffProbeRule.query.filter_by(id=rule_id).first()
    if row is None:
        return jsonify({"error": "规则不存在"}), 404

    enable = bool(payload.get("enabled"))
    before = _probe_rule_snapshot(row)
    if enable and row.enabled:
        return jsonify({"error": "该版本已是启用状态"}), 400
    if not enable and not row.enabled:
        return jsonify({"error": "该版本已是停用状态"}), 400

    row.enabled = 1 if enable else 0
    db.session.flush()
    after = _probe_rule_snapshot(row)
    _write_probe_history(
        row.probe_code, row.rule_version,
        "enable" if enable else "disable", before, after, reason,
    )
    if row.enabled:
        _probe_disable_others(
            row.probe_code, row.id,
            "启用 v{}，自动停用旧版本".format(row.rule_version),
        )
    db.session.commit()
    return jsonify({"ok": True, "rule": _probe_rule_json(row)})


@app.route('/api/qptiff_probe/history', methods=['GET'])
@PROBE_ADMIN
def qptiff_probe_history():
    """规则 / 探针变更历史，最近 200 条。"""
    probe_code = (request.args.get("probe_code") or "").strip()
    query = QptiffProbeRuleHistory.query
    if probe_code:
        query = query.filter(QptiffProbeRuleHistory.probe_code == probe_code)
    rows = (
        query.order_by(
            QptiffProbeRuleHistory.occurred_at.desc(),
            QptiffProbeRuleHistory.id.desc(),
        )
        .limit(200)
        .all()
    )
    return jsonify({
        "items": [
            {
                "id": row.id,
                "probe_code": row.probe_code,
                "rule_version": row.rule_version,
                "action": row.action,
                "before": _probe_history_json(row.before_json),
                "after": _probe_history_json(row.after_json),
                "operator": row.operator_username or "",
                "reason": row.reason or "",
                "occurred_at": _isoformat_utc(row.occurred_at) if row.occurred_at else None,
            }
            for row in rows
        ]
    })


@app.route('/api/qptiff_probe/case/<int:case_id>/rule', methods=['GET'])
@PROBE_ADMIN
def qptiff_probe_case_rule(case_id):
    """排查用：这个病例当前会套哪条规则，没套上是为什么。"""
    case_row = QptiffWorkflowCaseTable.query.filter_by(case_id=case_id).first()
    if case_row is None:
        return jsonify({"error": "病例不存在"}), 404
    probe, how = _match_probe_dict(case_row.probe_name, case_row.probe_type)
    rule = _active_probe_rule(probe.probe_code) if probe is not None else None
    return jsonify({
        "case_id": case_id,
        "probe_name": case_row.probe_name or "",
        "probe_type": case_row.probe_type or "",
        "matched": probe is not None,
        "match": how,
        "match_label": PROBE_MATCH_LABELS.get(how, how),
        "probe_code": probe.probe_code if probe is not None else None,
        "rule": _probe_rule_json(rule) if rule is not None else None,
    })


# ---------------------------------------------------------------------------
# 统计报表（P5）
# ---------------------------------------------------------------------------

STAT_TIME_FEATURES = (
    ("submitted", "送检"),
    ("detected", "检测完成"),
    ("report_submitted", "提交报告"),
    ("review_archived", "审核归档"),
)

STAT_FEATURE_COLUMNS = {
    "submitted": QptiffWorkflowCaseTable.submitted_at,
    "detected": QptiffWorkflowCaseTable.detected_at,
    "report_submitted": QptiffWorkflowCaseTable.report_submitted_at,
    "review_archived": QptiffWorkflowCaseTable.review_archived_at,
}

STAT_GRANULARITIES = ("day", "week", "month")
STAT_GRANULARITY_LABELS = {"day": "按日", "week": "按周", "month": "按月"}
STAT_DEFAULT_DAYS = 30
STAT_MAX_BUCKETS = 400
STAT_SCOPE_NOTE = "统计范围为四个时点任一落入所选时段的病例（并满足探针、人员、信号筛选）"
STAT_SCOPE_NOTE_SINGLE = (
    "按「{label}」筛选命中病例（并满足探针、人员、信号筛选）；"
    "四时点分布为该病例集在各时点的实际发生数量"
)
STAT_SIGNAL_LABELS = (("red", "红色"), ("green", "绿色"), ("yellow", "黄色"))

# 时间口径：all 保持四时点任一命中的旧语义；指定后只按该时点过滤
STAT_TIME_TYPE_TOKEN_LABELS = {
    "all": "全部时点",
    "submitted": "送检时间",
    "detected": "检测完成时间",
    "report_submitted": "报告提交时间",
    "review_archived": "审核归档时间",
}
STAT_CARD_REPEAT_NOTE = "四个时点卡片可重复计数：同一病例在多个时点落入区间时会被多次统计，卡片之和大于命中病例数属正常。"


def _stat_time_type():
    """解析时间口径参数，非法值直接报错，避免静默退化成 all。"""
    value = (request.args.get("time_type") or "all").strip().lower()
    if value not in STAT_TIME_TYPE_TOKEN_LABELS:
        raise ValueError(
            "time_type 仅支持：{}".format(" / ".join(STAT_TIME_TYPE_TOKEN_LABELS))
        )
    return value


def _stat_scope_note(time_type):
    if time_type == "all":
        return STAT_SCOPE_NOTE
    return STAT_SCOPE_NOTE_SINGLE.format(label=STAT_TIME_TYPE_TOKEN_LABELS[time_type])


def _stat_time_filter(query, time_type, start_utc, end_utc):
    """按时间口径过滤：all 用 OR，指定时点只过滤该列。"""
    if time_type == "all":
        return query.filter(db.or_(*[
            db.and_(column.isnot(None), column >= start_utc, column <= end_utc)
            for column in STAT_FEATURE_COLUMNS.values()
        ]))
    column = STAT_FEATURE_COLUMNS[time_type]
    return query.filter(column.isnot(None), column >= start_utc, column <= end_utc)


def _stat_actor_time_event_filter(query, username, time_type):
    """按「谁确认了某个时点」过滤；数据在 qptiff_case_time_event，不额外加病例表列。"""
    if not username:
        return query
    exists = (
        db.session.query(QptiffCaseTimeEvent.case_id)
        .filter(
            QptiffCaseTimeEvent.case_id == QptiffWorkflowCaseTable.case_id,
            QptiffCaseTimeEvent.time_type == time_type,
            QptiffCaseTimeEvent.operator_username == username,
        )
        .exists()
    )
    return query.filter(exists)


def _apply_signal_color_filter(query, signal_color):
    """只保留「最新快照版本中该颜色信号数 > 0」的病例。"""
    column = SIGNAL_COLOR_MAP.get(signal_color)
    if column is None:
        raise ValueError("signal_color 仅支持 red / green / yellow")
    latest_versions = (
        db.session.query(
            QptiffAnnotationSnapshot.case_id.label("case_id"),
            db.func.max(QptiffAnnotationSnapshot.version).label("version"),
        )
        .group_by(QptiffAnnotationSnapshot.case_id)
        .subquery()
    )
    matched = (
        db.session.query(QptiffCaseRegionStat.case_id)
        .join(
            latest_versions,
            db.and_(
                QptiffCaseRegionStat.case_id == latest_versions.c.case_id,
                QptiffCaseRegionStat.snapshot_version == latest_versions.c.version,
            ),
        )
        .filter(column > 0)
        .distinct()
        .subquery()
    )
    return query.filter(
        QptiffWorkflowCaseTable.case_id.in_(db.session.query(matched.c.case_id))
    )


def _statistics_range():
    """解析时段；缺省为最近 30 天（本地 UTC+8）。"""
    start_utc = _parse_query_dt(request.args.get("start"))
    end_utc = _parse_query_dt(request.args.get("end"), end_of_day=True)
    defaulted = False
    now_local = datetime.utcnow() + LOCAL_SHIFT

    if end_utc is None:
        end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=0)
        defaulted = True
    else:
        end_local = end_utc + LOCAL_SHIFT
    if start_utc is None:
        start_local = (now_local - timedelta(days=STAT_DEFAULT_DAYS - 1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        defaulted = True
    else:
        start_local = start_utc + LOCAL_SHIFT

    if start_local > end_local:
        raise ValueError("开始时间不能晚于结束时间")
    return start_local, end_local, defaulted


def _stat_bucket_key(local_dt, granularity):
    if granularity == "week":
        iso = local_dt.isocalendar()
        return "{:04d}-W{:02d}".format(iso[0], iso[1])
    if granularity == "month":
        return local_dt.strftime("%Y-%m")
    return local_dt.strftime("%Y-%m-%d")


def _stat_bucket_label(key, granularity):
    if granularity == "day":
        return key[5:]
    if granularity == "week":
        return key.split("-")[-1]
    return key


def _stat_bucket_cursor(start_local, end_local, granularity):
    """生成连续桶（含无数据的空桶），返回 [(start_date, key, label)]。"""
    start_day = start_local.date()
    end_day = end_local.date()
    cursors = []
    if granularity == "month":
        cursor = start_day.replace(day=1)
        while cursor <= end_day:
            cursors.append(cursor)
            cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    elif granularity == "week":
        cursor = start_day - timedelta(days=start_day.weekday())
        while cursor <= end_day:
            cursors.append(cursor)
            cursor += timedelta(days=7)
    else:
        cursor = start_day
        while cursor <= end_day:
            cursors.append(cursor)
            cursor += timedelta(days=1)

    buckets = []
    for cursor in cursors:
        key = _stat_bucket_key(datetime(cursor.year, cursor.month, cursor.day), granularity)
        buckets.append((cursor, key, _stat_bucket_label(key, granularity)))
    # 跨年时 W01 会重复出现（2025-W01 与 2026-W01 都显示 W01），补年份区分
    if granularity == "week" and len({item[0].isocalendar()[0] for item in buckets}) > 1:
        buckets = [(cursor, key, key) for cursor, key, _label in buckets]
    return buckets


def _like_contains(column, keyword):
    """LIKE 包含匹配；转义 % _ \\，避免用户输入被当成通配符（如 100% 会匹配全部）。"""
    escaped = (
        keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    return column.like("%{}%".format(escaped), escape="\\")


def _statistics_scope_query():
    query = _workflow_case_query_for_current_user()
    probe_name = (request.args.get("probe_name") or "").strip()
    if probe_name:
        query = query.filter(_like_contains(QptiffWorkflowCaseTable.probe_name, probe_name))
    probe_type = (request.args.get("probe_type") or "").strip()
    if probe_type:
        query = query.filter(QptiffWorkflowCaseTable.probe_type == probe_type)
    for key, column in (
        ("doctor", QptiffWorkflowCaseTable.assigned_doctor_username),
        ("reviewer", QptiffWorkflowCaseTable.assigned_reviewer_username),
    ):
        value = (request.args.get(key) or "").strip()
        if value:
            query = query.filter(column == value)
    
    # 判读结果过滤 (阳性/阴性/未判定)
    judgement_filter = (request.args.get("judgement") or "").strip()
    if judgement_filter:
        subq = (
            db.session.query(db.func.max(QptiffCaseJudgement.id))
            .filter(QptiffCaseJudgement.case_id == QptiffWorkflowCaseTable.case_id)
            .correlate(QptiffWorkflowCaseTable)
            .as_scalar()
        )
        if judgement_filter == "未判定":
            # 不存在明确判为阴阳性的记录（未判定或空）
            has_judgement = db.session.query(QptiffCaseJudgement.id).filter(
                QptiffCaseJudgement.case_id == QptiffWorkflowCaseTable.case_id,
                QptiffCaseJudgement.id == subq,
                QptiffCaseJudgement.verdict != "未判定"
            ).exists()
            query = query.filter(~has_judgement)
        else:
            has_judgement = db.session.query(QptiffCaseJudgement.id).filter(
                QptiffCaseJudgement.case_id == QptiffWorkflowCaseTable.case_id,
                QptiffCaseJudgement.id == subq,
                QptiffCaseJudgement.verdict == judgement_filter
            ).exists()
            query = query.filter(has_judgement)

    # 检测确认人 / 判读人员
    detector = (request.args.get("detector") or "").strip()
    judge = (request.args.get("judge") or "").strip()
    if detector and judge and detector != judge:
        raise ValueError(
            "判读人员当前与检测确认人等价（均为「检测完成」的确认人），"
            "请只填写其中一项"
        )
    actor = detector or judge
    if actor:
        query = _stat_actor_time_event_filter(query, actor, "detect")
    signal_color = (request.args.get("signal_color") or "").strip()
    if signal_color:
        query = _apply_signal_color_filter(query, signal_color)
    return query


def _statistics_collect():
    """按请求参数汇总统计；返回可直接 jsonify 的字典。"""
    granularity = (request.args.get("granularity") or "day").strip().lower()
    if granularity not in STAT_GRANULARITIES:
        raise ValueError("granularity 仅支持 day / week / month")
    time_type = _stat_time_type()

    start_local, end_local, defaulted = _statistics_range()
    buckets = _stat_bucket_cursor(start_local, end_local, granularity)
    if len(buckets) > STAT_MAX_BUCKETS:
        raise ValueError(
            "所选时段在「{}」粒度下会生成 {} 个时间桶，超过上限 {}，请缩短时段或改用周/月粒度".format(
                STAT_GRANULARITY_LABELS[granularity], len(buckets), STAT_MAX_BUCKETS
            )
        )

    start_utc = start_local - LOCAL_SHIFT
    end_utc = end_local - LOCAL_SHIFT

    scope = (
        _stat_time_filter(_statistics_scope_query(), time_type, start_utc, end_utc)
        .with_entities(
            QptiffWorkflowCaseTable.case_id.label("case_id"),
            QptiffWorkflowCaseTable.probe_name.label("probe_name"),
            QptiffWorkflowCaseTable.probe_type.label("probe_type"),
            QptiffWorkflowCaseTable.submitted_at.label("submitted"),
            QptiffWorkflowCaseTable.detected_at.label("detected"),
            QptiffWorkflowCaseTable.report_submitted_at.label("report_submitted"),
            QptiffWorkflowCaseTable.review_archived_at.label("review_archived"),
        )
        .subquery()
    )
    rows = db.session.query(scope).all()

    bucket_rows = {}
    for cursor, key, label in buckets:
        item = {
            "key": key,
            "label": label,
            "bucket_start": cursor.strftime("%Y-%m-%d"),
        }
        for feature, _ in STAT_TIME_FEATURES:
            item[feature] = 0
        bucket_rows[key] = item

    # 时间口径只决定「命中哪些病例」；四时点分布仍按该病例集的实际发生时点统计，
    # 否则指定口径后其余三张卡片恒为 0，看起来像数据丢失。
    for row in rows:
        for feature, _ in STAT_TIME_FEATURES:
            value = getattr(row, feature)
            if not value or value < start_utc or value > end_utc:
                continue
            local = value + LOCAL_SHIFT
            key = _stat_bucket_key(local, granularity)
            if key in bucket_rows:
                bucket_rows[key][feature] += 1

    totals = {feature: 0 for feature, _ in STAT_TIME_FEATURES}
    for item in bucket_rows.values():
        for feature, _ in STAT_TIME_FEATURES:
            totals[feature] += item[feature]

    case_count = len(rows)
    name_counter = {}
    type_counter = {}
    for row in rows:
        name = (row.probe_name or "").strip() or "未填写"
        probe_kind = (row.probe_type or "").strip() or "未填写"
        name_counter[name] = name_counter.get(name, 0) + 1
        type_counter[probe_kind] = type_counter.get(probe_kind, 0) + 1

    def _distribution(counter):
        items = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
        return [
            {
                "name": name,
                "count": count,
                "ratio": round(count / case_count, 4) if case_count else 0,
            }
            for name, count in items
        ]

    signal_totals = {"red": 0, "green": 0, "yellow": 0}
    cases_with_annotation = 0
    cell_total = 0
    cells_without_signal = 0
    if case_count:
        latest = (
            db.session.query(
                QptiffAnnotationSnapshot.case_id.label("case_id"),
                db.func.max(QptiffAnnotationSnapshot.version).label("version"),
            )
            .filter(
                QptiffAnnotationSnapshot.case_id.in_(db.session.query(scope.c.case_id))
            )
            .group_by(QptiffAnnotationSnapshot.case_id)
            .subquery()
        )
        summed = (
            db.session.query(
                db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_red), 0),
                db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_green), 0),
                db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_yellow), 0),
                db.func.count(db.func.distinct(QptiffCaseRegionStat.case_id)),
                db.func.coalesce(db.func.sum(QptiffCaseRegionStat.cell_count), 0),
                db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_abnormal), 0),
            )
            .join(
                latest,
                db.and_(
                    QptiffCaseRegionStat.case_id == latest.c.case_id,
                    QptiffCaseRegionStat.snapshot_version == latest.c.version,
                ),
            )
            .one()
        )
        signal_totals = {
            "red": int(summed[0] or 0),
            "green": int(summed[1] or 0),
            "yellow": int(summed[2] or 0),
        }
        cases_with_annotation = int(summed[3] or 0)
        cell_total = int(summed[4] or 0)
        cells_without_signal = int(summed[5] or 0)

    signal_total = sum(signal_totals.values())
    signals = {
        "red": signal_totals["red"],
        "green": signal_totals["green"],
        "yellow": signal_totals["yellow"],
        "total": signal_total,
        "ratio": {
            key: (round(value / signal_total, 4) if signal_total else 0)
            for key, value in signal_totals.items()
        },
        "cases_with_annotation": cases_with_annotation,
        "cases_without_annotation": case_count - cases_with_annotation,
        "cells": cell_total,
        "cells_without_signal": cells_without_signal,
        "cells_by_case": (
            round(cell_total / cases_with_annotation, 2) if cases_with_annotation else 0
        ),
        "basis": "取每个病例最新 snapshot_version 的区域统计求和",
        "cells_basis": "细胞数按标签解析，未含人工计数调整。",
    }

    # 计算判读结果（阳性/阴性）与AI一致性、修改率
    positive_cases = 0
    negative_cases = 0
    ai_match_count = 0
    manual_modified_count = 0
    cases_with_judgement = 0

    if case_count > 0:
        judgements = (
            db.session.query(
                QptiffCaseJudgement.case_id,
                QptiffCaseJudgement.verdict,
            )
            .filter(QptiffCaseJudgement.case_id.in_(db.session.query(scope.c.case_id)))
            .order_by(QptiffCaseJudgement.case_id, QptiffCaseJudgement.id.asc())
            .all()
        )

        case_judgements = {}
        for j in judgements:
            case_judgements.setdefault(j.case_id, []).append(j.verdict)

        for cid, verdicts in case_judgements.items():
            cases_with_judgement += 1
            ai_verdict = verdicts[0]
            final_verdict = verdicts[-1]

            if final_verdict == '阳性':
                positive_cases += 1
            elif final_verdict == '阴性':
                negative_cases += 1

            if final_verdict == ai_verdict:
                ai_match_count += 1

            if len(verdicts) > 1:
                manual_modified_count += 1

        modified_by_snapshot = (
            db.session.query(QptiffAnnotationSnapshot.case_id)
            .filter(QptiffAnnotationSnapshot.case_id.in_(db.session.query(scope.c.case_id)))
            .group_by(QptiffAnnotationSnapshot.case_id)
            .having(db.func.max(QptiffAnnotationSnapshot.version) > 1)
            .subquery()
        )
        modified_by_snapshot_count = (
            db.session.query(db.func.count(modified_by_snapshot.c.case_id)).scalar() or 0
        )
        manual_modified_count = max(manual_modified_count, modified_by_snapshot_count)

    return {
        "quality": {
            "ai_consistency_rate": ai_match_count / cases_with_judgement if cases_with_judgement else 0,
            "manual_modification_rate": manual_modified_count / case_count if case_count else 0,
            "basis": "一致性对比最初的 AI 结果与最终结果；修改率统计了改结论或增删改细胞点的病例。"
        },
        "range": {
            "start": _isoformat_utc(start_utc),
            "end": _isoformat_utc(end_utc),
            "start_local": start_local.strftime("%Y-%m-%d %H:%M:%S"),
            "end_local": end_local.strftime("%Y-%m-%d %H:%M:%S"),
            "granularity": granularity,
            "granularity_label": STAT_GRANULARITY_LABELS[granularity],
            "time_type": time_type,
            "time_type_label": STAT_TIME_TYPE_TOKEN_LABELS[time_type],
            "defaulted": defaulted,
            "bucket_count": len(buckets),
        },
        "scope": {
            "case_count": case_count,
            "positive_cases": positive_cases,
            "negative_cases": negative_cases,
            "role": get_qptiff_session_role(),
            "note": _stat_scope_note(time_type),
            "time_type": time_type,
            "time_type_label": STAT_TIME_TYPE_TOKEN_LABELS[time_type],
            "card_note": STAT_CARD_REPEAT_NOTE,
            "judge_equivalent_to_detector": True,
            "filters": {
                key: request.args.get(key, "")
                for key in (
                    "probe_name", "probe_type", "signal_color",
                    "doctor", "reviewer", "detector", "judge",
                )
            },
        },
        "time_features": [
            {"key": feature, "label": label} for feature, label in STAT_TIME_FEATURES
        ],
        "buckets": list(bucket_rows.values()),
        "totals": totals,
        "probes": {
            "by_name": _distribution(name_counter),
            "by_type": _distribution(type_counter),
            "basis": "病例表 probe_name（模糊）/ probe_type（精确）字段",
        },
        "signals": signals,
        "generated_at": _isoformat_utc(datetime.utcnow()),
    }


def _ratio_text(value):
    try:
        return "{:.2%}".format(float(value or 0))
    except (TypeError, ValueError):
        return ""


def _statistics_export_rows(data):
    """统计结果摊平成「分区 / 项目 / 指标 / 数值 / 占比」长表，复用 P4 三格式生成器。"""
    headers = ["分区", "项目", "指标", "数值", "占比"]
    rows = [
        ["概要", "统计时段", "开始（本地 UTC+8）", data["range"]["start_local"], ""],
        ["概要", "统计时段", "结束（本地 UTC+8）", data["range"]["end_local"], ""],
        ["概要", "统计时段", "粒度", data["range"]["granularity_label"], ""],
        ["概要", "统计时段", "时间口径", data["range"]["time_type_label"], ""],
        ["概要", "统计范围", "命中病例", data["scope"]["case_count"], ""],
    ]
    for feature, label in STAT_TIME_FEATURES:
        rows.append(["时段量合计", label, "病例数", data["totals"][feature], ""])
    for bucket in data["buckets"]:
        for feature, label in STAT_TIME_FEATURES:
            rows.append(["时段量", bucket["key"], label, bucket[feature], ""])
    for item in data["probes"]["by_name"]:
        rows.append(["探针分布(名称)", item["name"], "病例数", item["count"], _ratio_text(item["ratio"])])
    for item in data["probes"]["by_type"]:
        rows.append(["探针分布(类型)", item["name"], "病例数", item["count"], _ratio_text(item["ratio"])])
    for key, label in STAT_SIGNAL_LABELS:
        rows.append([
            "信号分布", label, "信号点数", data["signals"][key],
            _ratio_text(data["signals"]["ratio"][key]),
        ])
    rows.append(["信号分布", "合计", "信号点数", data["signals"]["total"], ""])
    rows.append(["细胞计数", "全部区域", "细胞数（标签解析）", data["signals"]["cells"], ""])
    rows.append([
        "细胞计数", "无荧光信号", "细胞数", data["signals"]["cells_without_signal"], "",
    ])
    rows.append([
        "细胞计数", "覆盖情况", "已标注病例平均细胞数",
        data["signals"]["cells_by_case"], "",
    ])
    rows.append([
        "信号分布", "覆盖情况", "已标注病例", data["signals"]["cases_with_annotation"], "",
    ])
    rows.append([
        "信号分布", "覆盖情况", "未标注病例", data["signals"]["cases_without_annotation"], "",
    ])
    return headers, rows


@app.route('/api/qptiff_statistics/summary', methods=['GET'])
@STAT_VIEW
def qptiff_statistics_summary():
    """统计报表（需求 1）：时段量 / 探针分布 / 信号颜色分布。"""
    try:
        return jsonify(_statistics_collect())
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route('/api/qptiff_statistics/export', methods=['GET'])
@STAT_EXPORT
def qptiff_statistics_export():
    """导出统计报表；导出动作写一条审计。"""
    fmt = (request.args.get("format") or "csv").lower()
    if fmt not in ("csv", "xlsx", "pdf"):
        return jsonify({"error": "format 仅支持 csv / xlsx / pdf"}), 400
    try:
        data = _statistics_collect()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    headers, rows = _statistics_export_rows(data)
    stamp = _local_text(datetime.utcnow()).replace("-", "").replace(":", "").replace(" ", "_")
    filename = "qptiff_statistics_{}".format(stamp)
    range_text = "{} ~ {}（{}）".format(
        data["range"]["start_local"], data["range"]["end_local"], data["range"]["granularity_label"]
    )

    if fmt == "csv":
        payload = audit_export.build_csv(headers, rows)
        mimetype = "text/csv"
        download_name = filename + ".csv"
    elif fmt == "xlsx":
        payload = audit_export.build_xlsx(headers, rows, sheet_name="统计报表")
        mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        download_name = filename + ".xlsx"
    else:
        payload = audit_export.build_pdf(
            "统计报表导出",
            [
                "导出时间：{}（本地 UTC+8）".format(_local_text(datetime.utcnow())),
                "导出人：{}（{}）".format(
                    session.get("qptiff_username") or "", get_qptiff_session_role() or ""
                ),
                "统计时段：{}".format(range_text),
                "时间口径：{}".format(data["range"]["time_type_label"]),
                "命中病例：{} 例".format(data["scope"]["case_count"]),
                "口径：{}".format(data["scope"]["note"]),
            ],
            headers,
            rows,
        )
        mimetype = "application/pdf"
        download_name = filename + ".pdf"

    try:
        _write_audit(
            None,
            "audit",
            "statistics_export",
            target_type="statistics",
            target_id=fmt,
            after={
                "format": fmt,
                "rows": len(rows),
                "case_count": data["scope"]["case_count"],
                "range": data["range"],
                "filters": data["scope"]["filters"],
            },
            summary="导出统计报表 {} 行（{}，命中 {} 例）".format(
                len(rows), fmt.upper(), data["scope"]["case_count"]
            ),
            reason="统计报表导出",
        )
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        app.logger.error(f"写统计导出记录失败: {exc}")

    return send_file(
        BytesIO(payload),
        mimetype=mimetype,
        as_attachment=True,
        download_name=download_name,
    )


STAT_CASE_FEATURES = ("all", "submitted", "detected", "report_submitted",
                      "review_archived", "signals", "positive", "negative")

STAT_CASE_STATUS_LABELS = {
    "submitted": "已送检",
    "doctor_done": "医生已完成",
    "assigned_reviewer": "待审核",
    "rejected_to_doctor": "已退回",
    "reviewed": "已归档",
}

STAT_CASE_FEATURE_LABELS = {
    "all": "全部命中",
    "signals": "有信号点",
    "positive": "阳性病例",
    "negative": "阴性病例",
    "submitted": "送检",
    "detected": "检测完成",
    "report_submitted": "报告提交",
    "review_archived": "审核归档",
}

STAT_CASE_EXPORT_HEADERS = [
    "病例号", "病理号", "患者姓名", "性别", "年龄", "探针名称", "探针类型", "状态",
    "送检时间", "检测完成时间", "报告提交时间", "审核归档时间",
    "细胞数", "红色信号", "绿色信号", "黄色信号", "无信号细胞", "报告",
]


def _stat_case_export_rows(case_rows, cell_totals):
    rows = []
    for row in case_rows:
        totals = cell_totals.get(row.case_id) or {}
        rows.append([
            row.case_id,
            row.pathology_no or "",
            row.patient_name or "",
            row.gender or "",
            row.age or "",
            row.probe_name or "",
            row.probe_type or "",
            STAT_CASE_STATUS_LABELS.get(row.status or "submitted", row.status or ""),
            _local_text(row.submitted_at),
            _local_text(row.detected_at),
            _local_text(row.report_submitted_at),
            _local_text(row.review_archived_at),
            totals.get("cell_count", 0),
            totals.get("signal_red", 0),
            totals.get("signal_green", 0),
            totals.get("signal_yellow", 0),
            totals.get("signal_abnormal", 0),
            "有" if row.workflow_pdf_path else "无",
        ])
    return rows


def _stat_latest_region_stats(case_ids=None):
    """每个病例最新版本的区域统计子查询；case_ids 为空时不额外过滤。"""
    query = db.session.query(
        QptiffAnnotationSnapshot.case_id.label("case_id"),
        db.func.max(QptiffAnnotationSnapshot.version).label("version"),
    )
    if case_ids is not None:
        query = query.filter(QptiffAnnotationSnapshot.case_id.in_(case_ids))
    return query.group_by(QptiffAnnotationSnapshot.case_id).subquery()


def _stat_cell_totals(case_ids):
    """按病例聚合最新版本的细胞 / 信号计数，供明细导出使用。"""
    if not case_ids:
        return {}
    latest = _stat_latest_region_stats(case_ids)
    rows = (
        db.session.query(
            QptiffCaseRegionStat.case_id,
            db.func.coalesce(db.func.sum(QptiffCaseRegionStat.cell_count), 0),
            db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_red), 0),
            db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_green), 0),
            db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_yellow), 0),
            db.func.coalesce(db.func.sum(QptiffCaseRegionStat.signal_abnormal), 0),
        )
        .join(
            latest,
            db.and_(
                QptiffCaseRegionStat.case_id == latest.c.case_id,
                QptiffCaseRegionStat.snapshot_version == latest.c.version,
            ),
        )
        .group_by(QptiffCaseRegionStat.case_id)
        .all()
    )
    return {
        row[0]: {
            "cell_count": int(row[1] or 0),
            "signal_red": int(row[2] or 0),
            "signal_green": int(row[3] or 0),
            "signal_yellow": int(row[4] or 0),
            "signal_abnormal": int(row[5] or 0),
        }
        for row in rows
    }


def _stat_cases_query(feature, start_utc, end_utc, time_type="all"):
    """下钻列表与明细导出共用的病例查询。"""
    query = _statistics_scope_query()
    if feature == "all":
        return _stat_time_filter(query, time_type, start_utc, end_utc)
    if feature in ("signals", "positive", "negative"):
        latest = _stat_latest_region_stats()
        if feature == "signals":
            condition = (
                db.session.query(QptiffCaseRegionStat.case_id)
                .join(
                    latest,
                    db.and_(
                        QptiffCaseRegionStat.case_id == latest.c.case_id,
                        QptiffCaseRegionStat.snapshot_version == latest.c.version,
                    ),
                )
                .filter(
                    QptiffCaseRegionStat.case_id == QptiffWorkflowCaseTable.case_id,
                    (QptiffCaseRegionStat.signal_red
                     + QptiffCaseRegionStat.signal_green
                     + QptiffCaseRegionStat.signal_yellow) > 0,
                )
                .exists()
            )
        else:
            target_verdict = "阳性" if feature == "positive" else "阴性"
            subq = (
                db.session.query(db.func.max(QptiffCaseJudgement.id))
                .filter(QptiffCaseJudgement.case_id == QptiffWorkflowCaseTable.case_id)
                .correlate(QptiffWorkflowCaseTable)
                .as_scalar()
            )
            condition = (
                db.session.query(QptiffCaseJudgement.id).filter(
                    QptiffCaseJudgement.case_id == QptiffWorkflowCaseTable.case_id,
                    QptiffCaseJudgement.id == subq,
                    QptiffCaseJudgement.verdict == target_verdict
                ).exists()
            )
        return _stat_time_filter(query.filter(condition), time_type, start_utc, end_utc)

    column = STAT_FEATURE_COLUMNS[feature]
    return query.filter(column.isnot(None), column >= start_utc, column <= end_utc)


def _stat_case_row_dict(case_row):
    """统计下钻列表用的精简字段：不含签名 base64、历史与切片元数据。"""
    if case_row is None:
        return None
    return {
        "case_id": case_row.case_id,
        "pathology_no": case_row.pathology_no or "",
        "patient_name": case_row.patient_name or "",
        "gender": case_row.gender or "",
        "age": case_row.age or "",
        "probe_name": case_row.probe_name or "",
        "probe_type": case_row.probe_type or "",
        "status": case_row.status or "submitted",
        "created_at": _isoformat_utc(case_row.created_at),
        "submitted_at": _isoformat_utc(case_row.submitted_at),
        "detected_at": _isoformat_utc(case_row.detected_at),
        "report_submitted_at": _isoformat_utc(case_row.report_submitted_at),
        "review_archived_at": _isoformat_utc(case_row.review_archived_at),
        "has_report": bool(case_row.workflow_pdf_path),
    }


def _dedupe_folded(values):
    """按 strip + casefold 归一化去重；保留首次出现的原写法，并返回疑似重复分组。"""
    groups = {}
    for raw in values:
        text = (raw or "").strip()
        if not text:
            continue
        groups.setdefault(text.casefold(), []).append(text)
    unique = []
    duplicates = []
    for items in groups.values():
        distinct = []
        for item in items:
            if item not in distinct:
                distinct.append(item)
        unique.append(distinct[0])
        if len(distinct) > 1:
            duplicates.append(distinct)
    unique.sort()
    duplicates.sort()
    return unique, duplicates


@app.route('/api/qptiff_statistics/options', methods=['GET'])
@STAT_VIEW
def qptiff_statistics_options():
    """统计页可搜索下拉的候选值；探针值归一化去重并标记疑似重复。"""
    probe_names, name_dupes = _dedupe_folded(
        row[0] for row in
        db.session.query(QptiffWorkflowCaseTable.probe_name).distinct().all()
    )
    probe_types, type_dupes = _dedupe_folded(
        row[0] for row in
        db.session.query(QptiffWorkflowCaseTable.probe_type).distinct().all()
    )

    role_users = {"doctor": set(), "reviewer": set()}
    for username, role_code in db.session.query(
        QptiffUserTable.username, QptiffUserTable.role_code
    ).all():
        role = normalize_role(role_code)
        if role in role_users and (username or "").strip():
            role_users[role].add(username.strip())
    for key, column in (
        ("doctor", QptiffWorkflowCaseTable.assigned_doctor_username),
        ("reviewer", QptiffWorkflowCaseTable.assigned_reviewer_username),
    ):
        for row in db.session.query(column).distinct().all():
            value = (row[0] or "").strip()
            if value:
                role_users[key].add(value)
    # 检测确认人：时点事件里确认过 detect 的操作人
    for row in (
        db.session.query(QptiffCaseTimeEvent.operator_username)
        .filter(QptiffCaseTimeEvent.time_type == "detect")
        .distinct()
        .all()
    ):
        value = (row[0] or "").strip()
        if value:
            role_users["doctor"].add(value)

    detectors = sorted(role_users["doctor"])
    probe_duplicates = (
        [{"kind": "name", "values": items} for items in name_dupes]
        + [{"kind": "type", "values": items} for items in type_dupes]
    )

    return jsonify({
        "probe_names": probe_names,
        "probe_types": probe_types,
        "probe_duplicates": probe_duplicates,
        "doctors": sorted(role_users["doctor"]),
        "reviewers": sorted(role_users["reviewer"]),
        "detectors": detectors,
        "judges": detectors,
    })


@app.route('/api/qptiff_statistics/cases', methods=['GET'])
@STAT_VIEW
def qptiff_statistics_cases():
    """统计卡片下钻：按统计口径返回对应病例列表。"""
    feature = (request.args.get("feature") or "all").strip().lower()
    if feature not in STAT_CASE_FEATURES:
        return jsonify({
            "error": "feature 仅支持：{}".format("、".join(STAT_CASE_FEATURES))
        }), 400

    try:
        start_local, end_local, _defaulted = _statistics_range()
        time_type = _stat_time_type()
        start_utc = start_local - LOCAL_SHIFT
        end_utc = end_local - LOCAL_SHIFT
        query = _stat_cases_query(feature, start_utc, end_utc, time_type)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    sort = (request.args.get("sort") or "case_id:desc").lower()
    query = query.order_by(
        QptiffWorkflowCaseTable.case_id.asc()
        if sort.endswith(":asc")
        else QptiffWorkflowCaseTable.case_id.desc()
    )
    result = _paginate(query, _stat_case_row_dict, default_size=20)
    # 当前页的细胞 / 信号计数：卡片点进来要能看到数字来源，不能只有病例信息
    page_totals = _stat_cell_totals([item["case_id"] for item in result["items"]])
    for item in result["items"]:
        totals = page_totals.get(item["case_id"]) or {}
        item["cells"] = totals.get("cell_count", 0)
        item["signals"] = (
            totals.get("signal_red", 0)
            + totals.get("signal_green", 0)
            + totals.get("signal_yellow", 0)
        )
        item["signals_without"] = totals.get("signal_abnormal", 0)
    result["feature"] = feature
    result["range"] = {
        "start_local": start_local.strftime("%Y-%m-%d %H:%M:%S"),
        "end_local": end_local.strftime("%Y-%m-%d %H:%M:%S"),
        "time_type": time_type,
        "time_type_label": STAT_TIME_TYPE_TOKEN_LABELS[time_type],
    }
    return jsonify(result)


@app.route('/api/qptiff_statistics/cases/export', methods=['GET'])
@STAT_EXPORT
def qptiff_statistics_cases_export():
    """导出统计口径下的病例明细；与 /cases 共用 _stat_cases_query，避免两套口径。"""
    fmt = (request.args.get("format") or "csv").lower()
    if fmt not in ("csv", "xlsx", "pdf"):
        return jsonify({"error": "format 仅支持 csv / xlsx / pdf"}), 400
    feature = (request.args.get("feature") or "all").strip().lower()
    if feature not in STAT_CASE_FEATURES:
        return jsonify({
            "error": "feature 仅支持：{}".format("、".join(STAT_CASE_FEATURES))
        }), 400
    try:
        start_local, end_local, _defaulted = _statistics_range()
        time_type = _stat_time_type()
        start_utc = start_local - LOCAL_SHIFT
        end_utc = end_local - LOCAL_SHIFT
        query = _stat_cases_query(feature, start_utc, end_utc, time_type)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    total = query.count()
    limit = AUDIT_EXPORT_PDF_MAX_ROWS if fmt == "pdf" else AUDIT_EXPORT_MAX_ROWS
    if total == 0:
        return jsonify({"error": "当前条件没有可导出的病例"}), 404
    if total > limit:
        return jsonify({
            "error": "命中 {} 例，超过 {} 导出的上限 {} 例，请缩小时间范围或增加筛选条件".format(
                total, fmt.upper(), limit
            )
        }), 400

    case_rows = query.order_by(QptiffWorkflowCaseTable.case_id.desc()).all()
    cell_totals = _stat_cell_totals([row.case_id for row in case_rows])
    rows = _stat_case_export_rows(case_rows, cell_totals)

    stamp = _local_text(datetime.utcnow()).replace("-", "").replace(":", "").replace(" ", "_")
    filename = "qptiff_statistics_cases_{}".format(stamp)
    feature_label = STAT_CASE_FEATURE_LABELS.get(feature, feature)

    note_lines = [
        "导出时间：{}（本地 UTC+8）".format(_local_text(datetime.utcnow())),
        "导出人：{}（{}）".format(
            session.get("qptiff_username") or "", get_qptiff_session_role() or ""
        ),
        "统计时段：{} ~ {}（时间口径：{}）".format(
            start_local.strftime("%Y-%m-%d %H:%M:%S"),
            end_local.strftime("%Y-%m-%d %H:%M:%S"),
            STAT_TIME_TYPE_TOKEN_LABELS[time_type],
        ),
        "下钻口径：{}".format(feature_label),
        "细胞数说明：取最新标注版本区域统计求和，人工计数调整不参与",
        "数据安全：含患者姓名与病理号，请按院内数据安全要求保管",
    ]

    if fmt == "csv":
        payload = audit_export.build_csv(
            STAT_CASE_EXPORT_HEADERS, rows, note_lines=note_lines
        )
        mimetype = "text/csv"
        download_name = filename + ".csv"
    elif fmt == "xlsx":
        payload = audit_export.build_xlsx(
            STAT_CASE_EXPORT_HEADERS, rows, sheet_name="病例明细", note_lines=note_lines
        )
        mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        download_name = filename + ".xlsx"
    else:
        payload = audit_export.build_pdf(
            "统计病例明细导出",
            note_lines + ["病例数：{}".format(len(rows))],
            STAT_CASE_EXPORT_HEADERS,
            rows,
        )
        mimetype = "application/pdf"
        download_name = filename + ".pdf"

    try:
        _write_audit(
            None,
            "audit",
            "statistics_export",
            target_type="statistics_case",
            target_id=fmt,
            after={
                "format": fmt,
                "rows": len(rows),
                "feature": feature,
                "range": {
                    "start_local": start_local.strftime("%Y-%m-%d %H:%M:%S"),
                    "end_local": end_local.strftime("%Y-%m-%d %H:%M:%S"),
                    "time_type": time_type,
                },
                "filters": {
                    key: request.args.get(key, "")
                    for key in (
                        "probe_name", "probe_type", "signal_color",
                        "doctor", "reviewer", "detector", "judge",
                    )
                },
            },
            summary="导出统计病例明细 {} 例（{}）".format(len(rows), fmt.upper()),
            reason="统计病例明细导出",
        )
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        app.logger.error(f"写统计明细导出记录失败: {exc}")

    return send_file(
        BytesIO(payload),
        mimetype=mimetype,
        as_attachment=True,
        download_name=download_name,
    )


if __name__ == '__main__':  
    # print(app.url_map)
    app.run(host='0.0.0.0', port=5200)
