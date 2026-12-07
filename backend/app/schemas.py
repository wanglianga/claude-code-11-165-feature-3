"""Pydantic 请求/响应模式。"""
from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any


# --- 认证 -------------------------------------------------------------------

class LoginIn(BaseModel):
    user_name: str


# --- 缺陷 -------------------------------------------------------------------

class DefectCreate(BaseModel):
    product_id: int
    title: str
    affected_versions: list[str]
    config: str = ""
    repro_steps: str
    expected_result: str
    actual_result: str


class ReproIn(BaseModel):
    verdict: str  # reproduced | failed_pending_info
    note: str = ""


class MessageIn(BaseModel):
    kind: str  # internal | public
    body: str


class AttachmentIn(BaseModel):
    filename: str
    content: str = ""
    owner_customer: str


class GrantIn(BaseModel):
    attachment_id: int
    user_id: int


# --- 改动与构建 --------------------------------------------------------------

class ChangeIn(BaseModel):
    defect_id: int
    description: str


class BuildIn(BaseModel):
    change_id: int
    # 虚构代码行为：{config_key: {test_input: actual_output}}
    code_edition: dict[str, dict[str, str]] = Field(default_factory=dict)
    config_summary: dict[str, str] = Field(default_factory=dict)


# --- 支持配置修订 -------------------------------------------------------------

class SupportConfigIn(BaseModel):
    product_id: int
    config_keys: list[str]
    reason: str = ""


# --- QA 测试用例 --------------------------------------------------------------

class TestCaseIn(BaseModel):
    defect_id: int
    title: str
    config_key: str
    test_input: str
    expected_output: str
    steps: list[dict[str, Any]] = Field(default_factory=list)


class TestCaseEdit(BaseModel):
    test_input: str | None = None
    expected_output: str | None = None
    steps: list[dict[str, Any]] | None = None
    edit_reason: str = ""


# --- 运行与演示注入 -----------------------------------------------------------

class RunCreate(BaseModel):
    build_id: int
    delay_minutes: int = 0
    contamination_config: str | None = None
    timeout_config: str | None = None


class TimeoutResolveIn(BaseModel):
    result_id: int
    verdict: str  # passed | failed
    note: str = ""


# --- 候选批准与安装 -----------------------------------------------------------

class ApproveIn(BaseModel):
    note: str = ""


class InstallIn(BaseModel):
    build_id: int
    target_customer: str
    target_version: str
    requested_config: str
    # 模拟目标机实际回传（允许故意装错以演示 mismatch）
    returned_build_no: str | None = None
    returned_config: str | None = None
    force_fail: bool = False


class ClockTickIn(BaseModel):
    minutes: int = 1


# --- 制品签发与信任轮换 -------------------------------------------------------

class IdentityRegisterIn(BaseModel):
    product_id: int
    display_name: str
    valid_from: int
    valid_until: int
    note: str = ""


class IdentityRevokeIn(BaseModel):
    reason: str = ""


class ArtifactIn(BaseModel):
    build_id: int
    content_ref: str
    content: str
    note: str = ""


class SignArtifactIn(BaseModel):
    artifact_id: int
    identity_id: int
    # 签发员核对实际待发文件后回填的摘要；与端内实际摘要不符即拒签
    actual_digest: str
    # 演示回执：acknowledged（默认，通道正常回执）| pending_receipt | receipt_unknown
    simulate_receipt: str = "acknowledged"
    note: str = ""


class ReceiptUnknownIn(BaseModel):
    note: str = ""


class ReceiptResolveIn(BaseModel):
    state: str  # acknowledged | failed
    note: str = ""


class StatusDocIn(BaseModel):
    identity_id: int
    valid_until: int
    state_attested: str = "trusted"  # trusted | revoked
    note: str = ""


class TrustDeclIn(BaseModel):
    device_id: int
    challenge_id: int
    identity_id: int
    state_attested: str = "trusted"
    valid_until: int | None = None
    note: str = ""


class DeviceOnlineIn(BaseModel):
    online: bool


class ObtainStatusDocIn(BaseModel):
    rts_id: int


class ApplyTrustIn(BaseModel):
    rts_id: int


class ClientImportIn(BaseModel):
    device_id: int
    artifact_id: int
    method: str = "offline_file"  # offline_file | online_fetch
    # 注入演示：传入即代表设备上实际文件被换（默认导入端内登记的原始文件）
    tamper_content: str | None = None


class ClientVerifyIn(BaseModel):
    device_id: int
    artifact_id: int
    # 演示注入：把一条“来自另构建”的签名记录当作包内附带签名参与核验，必被拒
    foreign_signature_id: int | None = None
