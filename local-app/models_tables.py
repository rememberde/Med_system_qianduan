from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy import text

db = SQLAlchemy()

class AdminTable(db.Model):
    __tablename__ = "admin_table"

    admin_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False) 
    password = db.Column(db.String(512), nullable=False)

    def add_user_admin(self):
        db.session.add(self)
        db.session.commit()

    @classmethod
    def check_username_and_password(cls, username, password):
        user = db.session.query(cls).filter_by(username=username, password=password).first()  
        return user is not None

class UserTable(db.Model):
    __tablename__ = "user_table"

    user_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    password = db.Column(db.String(512), nullable=False)
    
    def add_user(self):
        db.session.add(self)
        db.session.commit()
        
    @classmethod
    def check_username_and_password(cls, username, password):
        user = db.session.query(cls).filter_by(username=username, password=password).first()  
        return user is not None
    
    @classmethod
    def get_user_id_by_username(cls, username):
        user_id = cls.query.filter_by(username=username).first()
        return user_id.user_id if user_id else None

class AwaitTable(db.Model):
    __tablename__ = "await_table"

    await_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    password = db.Column(db.String(512), nullable=False)
    
    def add_await(self):
        db.session.add(self)
        db.session.commit()
        
    @classmethod
    def check_username_and_password(cls, username, password):
        user = db.session.query(cls).filter_by(username=username, password=password).first()  
        return user is not None

class RoleTable(db.Model):
    __tablename__ = "role_table"

    role_code = db.Column(db.String(32), primary_key=True)
    role_name = db.Column(db.String(64), nullable=False, unique=True)
    role_desc = db.Column(db.String(255))

    def add_role(self):
        db.session.add(self)
        db.session.commit()
        return self.role_code

class UserRoleTable(db.Model):
    __tablename__ = "user_role_table"

    user_role_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    role_code = db.Column(db.String(32), nullable=False)

    def add_user_role(self):
        existing = UserRoleTable.query.filter_by(username=self.username).first()
        if existing:
            existing.role_code = self.role_code
        else:
            db.session.add(self)
        db.session.commit()
        return self.user_role_id

    @classmethod
    def get_role_code_by_username(cls, username):
        row = cls.query.filter_by(username=username).first()
        return row.role_code if row else None

class AwaitRoleTable(db.Model):
    __tablename__ = "await_role_table"

    await_role_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    role_code = db.Column(db.String(32), nullable=False)

    def add_await_role(self):
        existing = AwaitRoleTable.query.filter_by(username=self.username).first()
        if existing:
            existing.role_code = self.role_code
        else:
            db.session.add(self)
        db.session.commit()
        return self.await_role_id

    @classmethod
    def get_role_code_by_username(cls, username):
        row = cls.query.filter_by(username=username).first()
        return row.role_code if row else None

class QptiffUserTable(db.Model):
    __tablename__ = "qptiff_user_table"

    user_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    password = db.Column(db.String(512), nullable=False)
    role_code = db.Column(db.String(32), nullable=False)

class QptiffAwaitTable(db.Model):
    __tablename__ = "qptiff_await_table"

    await_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(45), nullable=False, unique=True)
    password = db.Column(db.String(512), nullable=False)
    role_code = db.Column(db.String(32), nullable=False)


class QptiffWorkflowCaseTable(db.Model):
    __tablename__ = "qptiff_workflow_case_table"

    case_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    submitter_username = db.Column(db.String(45), nullable=False)
    assigned_doctor_username = db.Column(db.String(45))
    assigned_reviewer_username = db.Column(db.String(45))
    pathology_no = db.Column(db.String(128))
    patient_name = db.Column(db.String(128))
    gender = db.Column(db.String(32))
    age = db.Column(db.String(32))
    outpatient_no = db.Column(db.String(128))
    bed_no = db.Column(db.String(128))
    sample_id = db.Column(db.String(128))
    probe_name = db.Column(db.String(256))
    probe_type = db.Column(db.String(64))
    probe_normal_signal = db.Column(db.String(64))
    submit_doctor = db.Column(db.String(128))
    medical_pdf_name = db.Column(db.String(256))
    medical_pdf_fields_json = db.Column(db.Text)
    workflow_pdf_path = db.Column(db.String(512))
    qptiff_name = db.Column(db.String(256), nullable=False)
    qptiff_md5 = db.Column(db.String(64), nullable=False)
    qptiff_meta_json = db.Column(db.Text)
    signatures_json = db.Column(db.Text)
    reject_reason = db.Column(db.Text)
    history_json = db.Column(db.Text)
    status = db.Column(db.String(32), nullable=False, default="submitted")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    # 审计与统计用物化时点（可由 qptiff_case_time_event 重算，允许 UPDATE）
    submitted_at = db.Column(db.DateTime)
    detected_at = db.Column(db.DateTime)
    report_submitted_at = db.Column(db.DateTime)
    review_archived_at = db.Column(db.DateTime)
    software_version = db.Column(db.String(64))
    model_version = db.Column(db.String(128))


class QptiffNotificationTable(db.Model):
    __tablename__ = "qptiff_notification_table"

    notification_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    recipient_username = db.Column(db.String(45), nullable=False)
    sender_username = db.Column(db.String(45), nullable=False)
    role_code = db.Column(db.String(32))
    type = db.Column(db.String(32), nullable=False)
    title = db.Column(db.String(256), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# 审计与查询统计（只追加 / 不可篡改）
# 设计见 docx/审计与查询统计方案-待审核.md §3
# ---------------------------------------------------------------------------


class QptiffAuditLog(db.Model):
    """审计主表。只允许 INSERT，禁止 UPDATE / DELETE（触发器 + 账号权限双重保障）。"""

    __tablename__ = "qptiff_audit_log"

    audit_id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    pathology_no = db.Column(db.String(128))
    category = db.Column(db.String(32), nullable=False)
    action = db.Column(db.String(64), nullable=False)
    target_type = db.Column(db.String(32))
    target_id = db.Column(db.String(128))
    before_json = db.Column(mysql_dialect.LONGTEXT)
    after_json = db.Column(mysql_dialect.LONGTEXT)
    change_summary = db.Column(db.String(512))
    reason = db.Column(db.Text)
    operator_username = db.Column(db.String(45), nullable=False)
    operator_user_id = db.Column(db.Integer)
    operator_role = db.Column(db.String(32))
    actor_ip = db.Column(db.String(64))
    user_agent = db.Column(db.String(256))
    software_version = db.Column(db.String(64))
    model_version = db.Column(db.String(128))
    model_checksum = db.Column(db.String(64))
    occurred_at = db.Column(mysql_dialect.DATETIME(fsp=6), nullable=False)
    recorded_at = db.Column(mysql_dialect.DATETIME(fsp=6), nullable=False)
    source = db.Column(db.String(16), nullable=False, default="live")
    batch_id = db.Column(db.String(36))

    __table_args__ = (
        db.Index("idx_audit_case_time", "case_id", "occurred_at"),
        db.Index("idx_audit_oper_time", "operator_username", "occurred_at"),
        db.Index("idx_audit_action_time", "action", "occurred_at"),
        db.Index("idx_audit_patho", "pathology_no"),
    )


class QptiffAnnotationSnapshot(db.Model):
    """标注快照。每次保存生成一个新 version，永不更新、永不删除。"""

    __tablename__ = "qptiff_annotation_snapshot"

    snapshot_id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1)
    state_hash = db.Column(db.String(64))
    state_json = db.Column(mysql_dialect.LONGTEXT)
    region_count = db.Column(db.Integer, default=0)
    cell_count = db.Column(db.Integer, default=0)
    signal_count = db.Column(db.Integer, default=0)
    created_by = db.Column(db.String(45))
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    audit_batch_id = db.Column(db.String(36))
    source = db.Column(
        db.String(8), nullable=False, default="manual",
        server_default=text("'manual'"),
    )
    ai_run_id = db.Column(db.BigInteger)
    adjusted_totals_json = db.Column(mysql_dialect.LONGTEXT)

    __table_args__ = (
        db.UniqueConstraint("case_id", "version", name="uq_snapshot_case_version"),
        db.Index("idx_snapshot_case_ver", "case_id", "version"),
    )


class QptiffCaseRegionStat(db.Model):
    """区域 / 信号物化统计，按快照版本写入，统计页只读最新版本。"""

    __tablename__ = "qptiff_case_region_stat"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    snapshot_version = db.Column(db.Integer, nullable=False)
    region_id = db.Column(db.String(64))
    cell_count = db.Column(db.Integer, default=0)
    signal_red = db.Column(db.Integer, default=0)
    signal_green = db.Column(db.Integer, default=0)
    signal_yellow = db.Column(db.Integer, default=0)
    signal_abnormal = db.Column(db.Integer, default=0)
    cell_pattern_stats = db.Column(mysql_dialect.LONGTEXT)
    abnormal_cell_count = db.Column(db.Integer)
    rule_version = db.Column(db.Integer)
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))

    __table_args__ = (
        db.Index("idx_regionstat_case_ver", "case_id", "snapshot_version"),
        db.Index("idx_regionstat_region", "region_id"),
    )


class QptiffCaseTimeEvent(db.Model):
    """业务时点事件。只追加，更正通过新增 correct 事件表达。"""

    __tablename__ = "qptiff_case_time_event"

    event_id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    time_type = db.Column(db.String(32), nullable=False)
    event_kind = db.Column(db.String(16), nullable=False, default="confirm")
    event_at = db.Column(mysql_dialect.DATETIME(fsp=6), nullable=False)
    reason = db.Column(db.Text)
    supersedes_event_id = db.Column(db.BigInteger)
    operator_username = db.Column(db.String(45))
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))

    __table_args__ = (
        db.Index("idx_timeevent_case_type", "case_id", "time_type"),
    )


class QptiffReportArchive(db.Model):
    """报告归档登记。只追加，用于事后校验当前 PDF 是否被替换。"""

    __tablename__ = "qptiff_report_archive"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    pdf_sha256 = db.Column(db.String(64))
    file_size = db.Column(db.BigInteger)
    archived_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    archived_by = db.Column(db.String(45))
    audit_id = db.Column(db.BigInteger)
    is_final = db.Column(db.SmallInteger, default=1)

    __table_args__ = (
        db.Index("idx_reportarchive_case", "case_id"),
    )

# ---------------------------------------------------------------------------
# F33 第二批：探针规则 / 判读结论 / AI 运行记录
# 设计见 docx/F33-第二批-实施方案-待审核.md §4
# ---------------------------------------------------------------------------


class QptiffProbeDict(db.Model):
    """探针主数据。本轮不预置任何数据，表初始为空（由 admin 逐条维护）。"""

    __tablename__ = "qptiff_probe_dict"

    probe_code = db.Column(db.String(64), primary_key=True)
    probe_name = db.Column(db.String(128))
    probe_type = db.Column(db.String(64))
    normal_signal = db.Column(db.String(32))
    enabled = db.Column(db.SmallInteger, nullable=False, default=1, server_default=text("1"))
    sort_order = db.Column(db.Integer, default=0)
    note = db.Column(db.Text)
    created_by = db.Column(db.String(45))
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    updated_at = db.Column(mysql_dialect.DATETIME(fsp=6))

    __table_args__ = (
        db.Index("idx_probedict_type", "probe_type"),
    )


class QptiffProbeRule(db.Model):
    """版本化判读规则。同一探针的 rule_version 只增不改，历史版本保留。

    默认 enabled=0：新建规则不显式启用就不参与判定（不内置医学阈值）。
    region_comparator 默认 '>='：异常细胞占比正好等于阈值时判阳性。
    """

    __tablename__ = "qptiff_probe_rule"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    probe_code = db.Column(db.String(64), nullable=False)
    rule_version = db.Column(db.Integer, nullable=False)
    cell_red_min = db.Column(db.Integer)
    cell_green_min = db.Column(db.Integer)
    cell_yellow_min = db.Column(db.Integer)
    region_abnormal_ratio = db.Column(db.Numeric(6, 4), default=0.5, server_default=text("0.5000"))
    region_comparator = db.Column(db.String(4), default=">=", server_default=text("'>='"))
    case_combine = db.Column(db.String(8), default="any", server_default=text("'any'"))
    enabled = db.Column(db.SmallInteger, nullable=False, default=0, server_default=text("0"))
    effective_from = db.Column(mysql_dialect.DATETIME(fsp=6))
    created_by = db.Column(db.String(45))
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    reason = db.Column(db.Text)

    __table_args__ = (
        db.UniqueConstraint("probe_code", "rule_version", name="uq_proberule_code_version"),
        db.Index("idx_proberule_code", "probe_code", "rule_version"),
    )


class QptiffProbeRuleHistory(db.Model):
    """规则变更历史。只追加。

    不复用 qptiff_audit_log：那张表的 case_id 是 NOT NULL，规则变更没有病例可挂。
    """

    __tablename__ = "qptiff_probe_rule_history"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    probe_code = db.Column(db.String(64), nullable=False)
    rule_version = db.Column(db.Integer)
    action = db.Column(db.String(16), nullable=False, default="update")
    before_json = db.Column(mysql_dialect.LONGTEXT)
    after_json = db.Column(mysql_dialect.LONGTEXT)
    operator_username = db.Column(db.String(45))
    reason = db.Column(db.Text)
    occurred_at = db.Column(mysql_dialect.DATETIME(fsp=6), nullable=False)

    __table_args__ = (
        db.Index("idx_proberulehist_code", "probe_code", "occurred_at"),
    )


class QptiffCaseJudgement(db.Model):
    """病例判读结论。多来源多版本，不覆盖。

    取值优先级：manual 最新 > review_override 最新 > ai > 无（未判定）。
    """

    __tablename__ = "qptiff_case_judgement"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, nullable=False)
    source = db.Column(db.String(16), nullable=False)
    verdict = db.Column(db.String(16), nullable=False)
    raw_score = db.Column(db.Numeric(10, 4))
    abnormal_cells = db.Column(db.Integer)
    total_cells = db.Column(db.Integer)
    rule_version = db.Column(db.Integer)
    ai_run_id = db.Column(db.BigInteger)
    snapshot_version = db.Column(db.Integer)
    region_summary_json = db.Column(mysql_dialect.LONGTEXT)
    operator_username = db.Column(db.String(45))
    decided_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    note = db.Column(db.Text)

    __table_args__ = (
        db.UniqueConstraint(
            "case_id", "source", "rule_version", name="uq_judgement_case_source_rule"
        ),
        db.Index("idx_judgement_case", "case_id", "decided_at"),
        db.Index("idx_judgement_verdict", "verdict", "decided_at"),
    )


class QptiffAiRun(db.Model):
    """AI 推理调用记录。未经真实切片校准，calibrated 恒为 0。"""

    __tablename__ = "qptiff_ai_run"

    run_id = db.Column(db.String(36), primary_key=True)
    case_id = db.Column(db.Integer, nullable=False)
    snapshot_version = db.Column(db.Integer)
    endpoint = db.Column(db.String(64), default="/imgRectDetect")
    model_version = db.Column(db.String(128))
    model_path = db.Column(db.String(512))
    request_hash = db.Column(db.String(64))
    response_json = db.Column(mysql_dialect.LONGTEXT)
    total_objects = db.Column(db.Integer)
    red_count = db.Column(db.Integer)
    green_count = db.Column(db.Integer)
    yellow_count = db.Column(db.Integer)
    assignment_failed = db.Column(db.SmallInteger, default=0, server_default=text("0"))
    truncated = db.Column(db.SmallInteger, default=0, server_default=text("0"))
    calibrated = db.Column(db.SmallInteger, default=0, server_default=text("0"))
    verdict = db.Column(db.String(16))
    created_by = db.Column(db.String(45))
    created_at = db.Column(mysql_dialect.DATETIME(fsp=6))
    duration_ms = db.Column(db.Integer)

    __table_args__ = (
        db.Index("idx_airun_case", "case_id", "created_at"),
        db.Index("idx_airun_hash", "request_hash"),
    )
# ---------------------------------------------------------------------------
# 第二批新增列（region_stat / snapshot）。app.py 与运维 DDL 脚本共用此定义，
# 避免启动自动加列与手工执行的结构不一致。
# 只做 ADD COLUMN，不删不改不改数据。
# ---------------------------------------------------------------------------

AUDIT_EXTRA_COLUMNS = {
    "qptiff_case_region_stat": {
        "cell_pattern_stats": "LONGTEXT NULL",
        "abnormal_cell_count": "INT NULL",
        "rule_version": "INT NULL",
    },
    "qptiff_annotation_snapshot": {
        "source": "VARCHAR(8) NOT NULL DEFAULT 'manual'",
        "ai_run_id": "BIGINT NULL",
        "adjusted_totals_json": "LONGTEXT NULL",
    },
}
