from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects import mysql as mysql_dialect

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


class InfoTable(db.Model):
    __tablename__ = "info_table"

    info_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True, unique=True)
    user_id = db.Column(db.Integer, nullable=False, unique=True)
    info_picture_id = db.Column(db.Integer, nullable=False, unique=True)  
    info_rect_id = db.Column(db.Integer, unique=True)  
    info_polygons_id = db.Column(db.Integer, unique=True)  
    info_mask_id = db.Column(db.Integer, unique=True)  
    
    def add_info(self):
        db.session.add(self)
        db.session.commit()

    def __repr__(self):
        return f'--------------------\n<User {self.info_id, self.user_id}>\n--------------------'

class InfoRectTable(db.Model):  
    __tablename__ = 'info_rect_table'  
    info_rect_id = db.Column(db.Integer, primary_key=True, autoincrement=True)  
    coordinate_rect_id = db.Column(db.Integer, nullable=False, unique=True)  
    yolo_rect_id = db.Column(db.Integer, nullable=False, unique=True)  

class InfoPolygonsTable(db.Model):  
    __tablename__ = 'info_polygons_table'  
    info_polygons_id = db.Column(db.Integer, primary_key=True, autoincrement=True)  
    coordinate_polygons_id = db.Column(db.Integer, nullable=False, unique=True)  
    yolo_polygons_id = db.Column(db.Integer, nullable=False, unique=True)  

    def add_info_polygons(self):
        db.session.add(self)
        db.session.commit()
        return self.info_polygons_id

class MaskTable(db.Model):
    __tablename__ = 'mask_table'  
    mask_id = db.Column(db.Integer, primary_key=True, unique=True, autoincrement=True)  
    picture_id = db.Column(db.Integer, unique=True)  
    picture_url = db.Column(db.String(512))  
    mask_url = db.Column(db.String(512))  

    def add_mask(self):
        existing_mask = MaskTable.query.filter_by(picture_id=self.picture_id).first()  
        if existing_mask:
            existing_mask.mask_url = self.mask_url
            existing_mask.picture_url = self.picture_url
        else: 
            db.session.add(self)
        db.session.commit()
        return self.mask_id
  
class PictureTable(db.Model):
    __tablename__ = "picture_table"

    picture_id = db.Column(db.Integer, primary_key=True, autoincrement=True)  
    picture_name = db.Column(db.String(45), nullable=False)  
    picture_url = db.Column(db.String(512))
    
    def add_picture(self):  
        existing_picture = PictureTable.query.filter_by(picture_name=self.picture_name).first()  
        if existing_picture:  
            return existing_picture.picture_id 
        db.session.add(self)  
        db.session.commit()  
        return self.picture_id  
    
    @classmethod  
    def get_picture_id_by_name(cls, picture_name):  
        picture = cls.query.filter_by(picture_name=picture_name).first()  
        return picture.picture_id if picture else None  

    def __repr__(self):
        return f'--------------------\n<User {self.picture_id, self.picture_name}>\n--------------------'

class YoloRectTable(db.Model):
    __tablename__ = "yolo_rect_table"
    yolo_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True, unique=True)
    picture_id = db.Column(db.Integer, nullable=False, unique=True)
    yolo_url = db.Column(db.String(512))  
    
    def add_yolo_rect(self):
        existing_rects = YoloRectTable.query.filter_by(picture_id=self.picture_id).first()  
        if existing_rects:
            existing_rects.yolo_url = self.yolo_url
        else: 
            db.session.add(self)
        db.session.commit()
        return self.yolo_id

    def __repr__(self):
        return f'--------------------\n<User {self.yolo_id}>\n--------------------' 
    
class YoloPolygonsTable(db.Model):  
    __tablename__ = 'yolo_polygons_table' 

    yolo_id = db.Column(db.Integer, primary_key=True, autoincrement=True)  
    picture_id = db.Column(db.Integer, nullable=False, unique=True)  
    yolo_url = db.Column(db.String(512))  

    def add_yolo_polygons(self):
        existing_polygons = YoloPolygonsTable.query.filter_by(picture_id=self.picture_id).first()  
        if existing_polygons:
            existing_polygons.yolo_url = self.yolo_url
        else: 
            db.session.add(self)
        db.session.commit()
        return self.yolo_id
    
class CoordinateRectTable(db.Model):
    __tablename__ = "coordinate_table"

    rect_id = db.Column(db.Integer, nullable=False, primary_key=True, autoincrement=True, unique=True)
    picture_id = db.Column(db.Integer, nullable=False)  
    rect_url = db.Column(db.String(512))  

    def add_coordinate_rects(self):
        existing_rects = CoordinateRectTable.query.filter_by(picture_id=self.picture_id).first()
        if existing_rects:
            existing_rects.rect_url = self.rect_url
        else: 
            db.session.add(self)
        db.session.commit()
        return self.rect_id
    
    @classmethod
    def get_rect_url_by_picture_id(cls, picture_id):
        rects = cls.query.filter_by(picture_id=picture_id).first()  
        return rects.rect_url if rects else None  

    def __repr__(self):
        return f'--------------------\n<User {self.rect_id}>\n--------------------' 
    
class CoordinatePolygonsTable(db.Model):  
    __tablename__ = 'coordinate_polygons_table'  

    polygons_id = db.Column(db.Integer, primary_key=True, autoincrement=True)  
    picture_id = db.Column(db.Integer, nullable=False)  
    polygons_url = db.Column(db.String(512)) 

    def add_coordinate_polygons(self):  
        existing_polygons = CoordinatePolygonsTable.query.filter_by(picture_id=self.picture_id).first()  
        if existing_polygons:  
            existing_polygons.polygons_url = self.polygons_url
        else: 
            db.session.add(self)  
        db.session.commit()  
        return self.polygons_id
    
    @classmethod  
    def get_polygons_url_by_picture_id(cls, picture_id):  
        polygons = cls.query.filter_by(picture_id=picture_id).first()  
        return polygons.polygons_url if polygons else None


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
