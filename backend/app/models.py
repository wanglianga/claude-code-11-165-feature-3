"""领域模型。

设计原则：
- 构建、测试结果、安装事实都是**只增不可变**的证据；状态变化通过新行 + 事件日志表达。
- 不保存任何“缺陷已解决”布尔标签；缺陷是否可放行完全由当前有效证据推导。
- 支持配置集合按生效时间版本化，构建快照其创建时的必验集合，二者不一致即阻断批准。
"""
from __future__ import annotations

from sqlalchemy import (
    Integer, String, Text, ForeignKey, Boolean, JSON, Index, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone

from .db import Base


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- 角色与组织 -------------------------------------------------------------

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    # reporter | developer | qa | release | support
    role: Mapped[str] = mapped_column(String(32))
    customer: Mapped[str | None] = mapped_column(String(128), nullable=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    current_version: Mapped[str] = mapped_column(String(32))


class ProductConfig(Base):
    """产品的支持配置目录（如 Chrome/Win、Safari/macOS、移动端）。"""
    __tablename__ = "product_configs"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("product_id", "key"),)


class SupportConfigRevision(Base):
    """支持配置集合的版本化修订；current = effective_from 最大的一行。"""
    __tablename__ = "support_config_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    effective_from: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    config_keys: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(Text, default="")
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


# --- 缺陷报告 ---------------------------------------------------------------

class Defect(Base):
    __tablename__ = "defects"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(16), unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    title: Mapped[str] = mapped_column(String(256))
    affected_versions: Mapped[list] = mapped_column(JSON, default=list)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    config: Mapped[str] = mapped_column(Text, default="")
    repro_steps: Mapped[str] = mapped_column(Text)
    expected_result: Mapped[str] = mapped_column(Text)
    actual_result: Mapped[str] = mapped_column(Text)
    # OPEN | NEED_INFO | REPRODUCED | IN_FIX | QA_REJECTED | CANDIDATE_APPROVED |
    # PARTIALLY_CLOSED | CLOSED
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    created_at: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    close_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class DefectClosure(Base):
    """一次经安装事实证实的版本范围关闭。只覆盖 [version_from, version_to]。"""
    __tablename__ = "defect_closures"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    version_from: Mapped[str] = mapped_column(String(32))
    version_to: Mapped[str] = mapped_column(String(32))
    installation_id: Mapped[int] = mapped_column(ForeignKey("installations.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class ReproAttempt(Base):
    __tablename__ = "repro_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    triager_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # reproduced | failed_pending_info
    verdict: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # internal = 内部技术讨论（报告人不可见）；public = 对报告人公开回复
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    filename: Mapped[str] = mapped_column(String(256))
    content: Mapped[str] = mapped_column(Text, default="")
    owner_customer: Mapped[str] = mapped_column(String(128))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class AttachmentGrant(Base):
    """跨客户附件仅对获授权处理人可见。"""
    __tablename__ = "attachment_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    attachment_id: Mapped[int] = mapped_column(ForeignKey("attachments.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("attachment_id", "user_id"),)


# --- 修复改动与不可变构建 ----------------------------------------------------

class Change(Base):
    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_no: Mapped[str] = mapped_column(String(16), unique=True)  # CHG-n
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Build(Base):
    __tablename__ = "builds"
    id: Mapped[int] = mapped_column(primary_key=True)
    build_no: Mapped[str] = mapped_column(String(16), unique=True)  # B-n
    change_id: Mapped[int] = mapped_column(ForeignKey("changes.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 不可变快照：必验配置集合 + 虚构组件版本摘要
    required_configs: Mapped[list] = mapped_column(JSON, default=list)
    config_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    # 代码行为清单（虚构二进制）：{config_key: {input: output}}
    code_edition: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[int] = mapped_column(Integer)
    # none | approved | rejected
    candidate_state: Mapped[str] = mapped_column(String(16), default="none")
    candidate_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


# --- QA 测试用例（可执行虚构步骤） -------------------------------------------

class TestCase(Base):
    __tablename__ = "test_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(256))
    config_key: Mapped[str] = mapped_column(String(64))
    test_input: Mapped[str] = mapped_column(Text)
    expected_output: Mapped[str] = mapped_column(Text)
    # 可执行 DSL：[{"op":"prepare"|"send_input"|"invoke"|"read", ...}]
    steps: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    edited_from_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    edit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


# --- 环境槽位与执行（共享环境串行协议） ---------------------------------------

class EnvironmentSlot(Base):
    __tablename__ = "environment_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)
    # free | occupied
    state: Mapped[str] = mapped_column(String(16), default="free")
    run_id: Mapped[int | None] = mapped_column(ForeignKey("environment_runs.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occupied_since: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EnvironmentRun(Base):
    """一个候选构建独占一个槽位、内部逐配置串行的一次运行。"""
    __tablename__ = "environment_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_no: Mapped[str] = mapped_column(String(16), unique=True)  # RUN-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("environment_slots.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # queued | running | passed | failed | timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queued_note: Mapped[str] = mapped_column(Text, default="")
    # 演示注入：迟回分钟数 / 下一配置清场污染 / 超时配置
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    contamination_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timeout_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 该运行独占数据域内的“实时”环境记录（可变）；证据快照落在各 RunConfigResult
    live_records: Mapped[list] = mapped_column(JSON, default=list)

    config_results: Mapped[list["RunConfigResult"]] = relationship(
        back_populates="run", order_by="RunConfigResult.seq")


class RunConfigResult(Base):
    __tablename__ = "run_config_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("environment_runs.id"))
    config_key: Mapped[str] = mapped_column(String(64))
    seq: Mapped[int] = mapped_column(Integer)  # 串行序号，从 0 开始
    # pending | clearing_installing | testing | passed | failed |
    # timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    phase_entered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    install_clear_minutes: Mapped[int] = mapped_column(Integer, default=2)
    test_minutes: Mapped[int] = mapped_column(Integer, default=4)
    test_case_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    # 本环境本配置留下的记录（含数据域标记）
    records: Mapped[list] = mapped_column(JSON, default=list)
    actual_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    isolation_check: Mapped[dict] = mapped_column(JSON, default=dict)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("run_id", "config_key"),)

    run: Mapped["EnvironmentRun"] = relationship(back_populates="config_results")


# --- 模拟安装 ---------------------------------------------------------------

class Installation(Base):
    __tablename__ = "installations"
    id: Mapped[int] = mapped_column(primary_key=True)
    install_no: Mapped[str] = mapped_column(String(16), unique=True)  # INST-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    target_customer: Mapped[str] = mapped_column(String(128))
    target_version: Mapped[str] = mapped_column(String(32))
    requested_config: Mapped[str] = mapped_column(String(64))
    # 模拟目标机回传的“真实”构建号与配置
    returned_build_no: Mapped[str | None] = mapped_column(String(16), nullable=True)
    returned_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | success | mismatch | failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    matched: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


# --- 制品签发与客户端信任轮换（本地模拟，不使用真实密钥/密码学） ----------------
# 设计原则：
# - 签名是端内受控操作产生的**签发记录**，绑定制品内容摘要、签发身份与有效期；
#   客户端只接受端内可查的签名，且摘要必须与实际文件一致，手填字符串不算签名。
# - 签发身份由签发主管登记有效期与撤销；独立签发员核对获批构建与实际待发制品后签发，
#   构建开发者不能自批自签。
# - 根身份独立既有；根签的身份状态说明（可离线、带有效期）与本机挑战绑定的信任更新声明
#   是信任变更的唯一来源。受信集合只能在线核验根声明后变更，制品包附带文件无权改信任。
# - 全部表只增；撤销/到期通过新行表达，历史安装保留当时依据。


class RootIdentity(Base):
    """独立既有的模拟根身份（信任锚）。不参与制品签发，只签发信任/状态声明。"""
    __tablename__ = "root_identities"
    id: Mapped[int] = mapped_column(primary_key=True)
    root_no: Mapped[str] = mapped_column(String(16), unique=True)  # ROOT-n
    display_name: Mapped[str] = mapped_column(String(128))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class SigningIdentity(Base):
    """签发身份：签发主管登记旧/新身份、可用期间与撤销。"""
    __tablename__ = "signing_identities"
    id: Mapped[int] = mapped_column(primary_key=True)
    identity_no: Mapped[str] = mapped_column(String(16), unique=True)  # SIG-n
    display_name: Mapped[str] = mapped_column(String(128))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    # active | revoked | expired（到期由校验时按 valid_until 推导，撤销为显式新事实）
    state: Mapped[str] = mapped_column(String(16), default="active")
    valid_from: Mapped[int] = mapped_column(Integer)
    valid_until: Mapped[int] = mapped_column(Integer)
    registered_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    registered_at: Mapped[int] = mapped_column(Integer)
    revoked_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revoked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class ReleaseArtifact(Base):
    """待发制品：对应一个已批准构建，带实际虚构文件内容与模拟内容摘要。"""
    __tablename__ = "release_artifacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    artifact_no: Mapped[str] = mapped_column(String(16), unique=True)  # ART-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    content_ref: Mapped[str] = mapped_column(String(128))  # 虚构文件名/包引用
    content: Mapped[str] = mapped_column(Text)            # 虚构文件实际内容
    content_digest: Mapped[str] = mapped_column(String(128))  # 受控模拟摘要
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")


class ArtifactSignature(Base):
    """一次独立制品签发记录（双签 = 同制品两个身份各一行）。只增不可变。"""
    __tablename__ = "artifact_signatures"
    id: Mapped[int] = mapped_column(primary_key=True)
    sig_no: Mapped[str] = mapped_column(String(16), unique=True)  # SIGREC-n
    artifact_id: Mapped[int] = mapped_column(ForeignKey("release_artifacts.id"))
    identity_id: Mapped[int] = mapped_column(ForeignKey("signing_identities.id"))
    signer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 绑定时的三要素：实际内容摘要、来源构建、身份有效期快照
    digest_bound: Mapped[str] = mapped_column(String(128))
    build_id_bound: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    build_no_bound: Mapped[str] = mapped_column(String(16))
    identity_valid_from: Mapped[int] = mapped_column(Integer)
    identity_valid_until: Mapped[int] = mapped_column(Integer)
    sig_value: Mapped[str] = mapped_column(String(256))  # 受控模拟签名字串（非密码学）
    # pending_receipt | receipt_unknown | acknowledged | failed
    receipt_state: Mapped[str] = mapped_column(String(24), default="pending_receipt")
    receipt_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    acknowledged_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("artifact_id", "identity_id"),)


class RootTrustStatement(Base):
    __tablename__ = "root_trust_statements"
    id: Mapped[int] = mapped_column(primary_key=True)
    stmt_no: Mapped[str] = mapped_column(String(16), unique=True)  # RTS-n
    root_id: Mapped[int] = mapped_column(ForeignKey("root_identities.id"))
    # status_doc = 身份状态说明（产品范围、可离线持有、带有效期）；
    # trust_declaration = 绑定本机挑战的信任更新声明（仅单台设备范围）
    kind: Mapped[str] = mapped_column(String(24))
    target_identity_id: Mapped[int] = mapped_column(ForeignKey("signing_identities.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    # trusted | revoked
    state_attested: Mapped[str] = mapped_column(String(16), default="trusted")
    valid_from: Mapped[int] = mapped_column(Integer)
    valid_until: Mapped[int] = mapped_column(Integer)
    # 仅 trust_declaration 使用：绑定设备与本机即时挑战
    client_device_id: Mapped[int | None] = mapped_column(
        ForeignKey("client_devices.id"), nullable=True)
    challenge_id: Mapped[int | None] = mapped_column(
        ForeignKey("client_challenges.id"), nullable=True)
    challenge_nonce: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    root_signature: Mapped[str] = mapped_column(String(256))
    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")


class ClientDevice(Base):
    """模拟客户端设备；online 仅表示此刻能否连接已认证管理端。"""
    __tablename__ = "client_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_no: Mapped[str] = mapped_column(String(16), unique=True)  # CL-n
    name: Mapped[str] = mapped_column(String(128))
    customer: Mapped[str] = mapped_column(String(128))
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")


class ClientChallenge(Base):
    """本机即时挑战：仅在线、经认证管理端可产生；声明必须回填同一 nonce。"""
    __tablename__ = "client_challenges"
    id: Mapped[int] = mapped_column(primary_key=True)
    nonce: Mapped[str] = mapped_column(String(64), unique=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    # open | consumed | expired
    state: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[int] = mapped_column(Integer)
    consumed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consumed_by_rts_id: Mapped[int | None] = mapped_column(
        ForeignKey("root_trust_statements.id"), nullable=True)


class ClientTrustEntry(Base):
    """设备本地受信身份集合的只增变更行；只能由在线核验根声明产生。"""
    __tablename__ = "client_trust_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    identity_id: Mapped[int] = mapped_column(ForeignKey("signing_identities.id"))
    # trusted | revoked
    state: Mapped[str] = mapped_column(String(16))
    source_rts_id: Mapped[int | None] = mapped_column(
        ForeignKey("root_trust_statements.id"), nullable=True)
    effective_at: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")


class ClientStatusDocHold(Base):
    """设备持有的根签身份状态说明（离线可用，按其有效期约束离线验证）。"""
    __tablename__ = "client_status_doc_holds"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    rts_id: Mapped[int] = mapped_column(ForeignKey("root_trust_statements.id"))
    obtained_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("device_id", "rts_id"),)


class ClientSignatureCache(Base):
    """端内可查签名缓存：随制品包导入或在线取得；它不是受信集合，不能改信任。"""
    __tablename__ = "client_signature_cache"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    signature_id: Mapped[int] = mapped_column(ForeignKey("artifact_signatures.id"))
    # import_package（离线导入既有接口） | online_fetch
    source: Mapped[str] = mapped_column(String(24))
    cached_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("device_id", "signature_id"),)


class ClientImport(Base):
    """管理员把制品文件导入设备的记录（既有接口：支持离线文件导入）。

    导入只落实际文件与端内签名缓存，不修改受信集合。
    """
    __tablename__ = "client_imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_no: Mapped[str] = mapped_column(String(16), unique=True)  # IMP-n
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    artifact_id: Mapped[int] = mapped_column(ForeignKey("release_artifacts.id"))
    # offline_file | online_fetch
    method: Mapped[str] = mapped_column(String(24))
    actual_content: Mapped[str] = mapped_column(Text)
    actual_digest: Mapped[str] = mapped_column(String(128))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")


class InstallReport(Base):
    """客户端验证与安装回告（只增；重复回告标记 duplicate 并关联首报）。"""
    __tablename__ = "install_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_no: Mapped[str] = mapped_column(String(16), unique=True)  # RPT-n
    device_id: Mapped[int] = mapped_column(ForeignKey("client_devices.id"))
    artifact_id: Mapped[int] = mapped_column(ForeignKey("release_artifacts.id"))
    # accepted | rejected | pending_verification
    decision: Mapped[str] = mapped_column(String(24))
    installed: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    matched_signature_id: Mapped[int | None] = mapped_column(
        ForeignKey("artifact_signatures.id"), nullable=True)
    installed_build_no: Mapped[str | None] = mapped_column(String(16), nullable=True)
    installed_digest: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 判定时的完整依据快照（身份状态、状态说明有效期、逐条签名核验），历史可解释
    basis: Mapped[dict] = mapped_column(JSON, default=dict)
    # first | duplicate
    report_state: Mapped[str] = mapped_column(String(16), default="first")
    duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("install_reports.id"), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)


# --- 全局事件日志（历史解释） -------------------------------------------------

class EventLog(Base):
    __tablename__ = "event_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(48))
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
