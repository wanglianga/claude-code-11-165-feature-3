"""制品签发与根信任声明（本地模拟，不使用真实密钥或密码学）。

核心立场：
- 模拟“签名”是端内受控操作产生的**签发记录**，绑定制品内容摘要、签发身份与有效期；
  客户端只接受端内可查的签名，且摘要必须与实际文件一致。页面手填一串“有效”不是签名。
- 摘要用受控的确定性函数模拟（不是 SHA 等密码学实现），但对内容变化敏感：
  换一个字节即得到不同摘要，可如实演示“制品内容被换”。
- 角色分离：签发主管（signing_admin）登记/撤销签发身份；独立签发员（signer）核对
  获批构建与实际待发制品后提交签发；构建开发者不能自批自己的制品。
- 根身份（root）独立既有，只签发两类声明：
  status_doc（身份状态说明，产品范围、可离线持有、带有效期）与
  trust_declaration（绑定设备本机挑战的信任更新声明，仅单台设备范围）。
"""
from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no

# 本例产品策略：旧身份只允许再使用 7 日（演示日 = 60 模拟分钟）。
# 这样一次完整 QA 运行（18 模拟分钟）仍落在第 0 日内，第 N 日的时间线可确定性回放。
SIM_MINUTES_PER_DAY = 60
LEGACY_GRACE_DAYS = 7


def day_start(day: int) -> int:
    """第 day 日的起始模拟分钟（第 0 日从 0 开始）。"""
    return day * SIM_MINUTES_PER_DAY


def day_end(day: int) -> int:
    """第 day 日的最后一个模拟分钟（含）。"""
    return (day + 1) * SIM_MINUTES_PER_DAY - 1


def simulated_digest(content: str) -> str:
    """受控模拟内容摘要。

    明确不是密码学实现：仅用 sha256 做一个确定性、对内容变化敏感的内容指纹，
    平台不持有任何真实密钥，也不做真实签名验签。
    """
    return "sim:" + hashlib.sha256(content.encode("utf-8")).hexdigest()[:32]


def simulated_signature(prefix: str, *parts: object) -> str:
    """受控模拟签名字串：把受控操作的关键要素折叠成可核对的记录标识。"""
    material = "|".join(str(p) for p in parts)
    return f"{prefix}:" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]


def root_status_doc_sig(root_no: str, identity_no: str, state_attested: str,
                        valid_from: int, valid_until: int) -> str:
    """状态说明的根签名要素（签发与验签共用，保证可复核）。"""
    return simulated_signature(
        "ROOTSIG", root_no, "status_doc", identity_no, state_attested,
        valid_from, valid_until)


def root_trust_decl_sig(root_no: str, device_no: str, nonce: str,
                        identity_no: str, state_attested: str) -> str:
    """本机挑战信任声明的根签名要素（签发与验签共用）。"""
    return simulated_signature(
        "ROOTSIG", root_no, "trust_decl", device_no, nonce,
        identity_no, state_attested)


# --- 签发身份登记 / 撤销 ------------------------------------------------------

def register_identity(db: Session, user: m.User, data) -> m.SigningIdentity:
    """签发主管登记旧/新签发身份及可用期间。"""
    if user.role != "signing_admin":
        raise PermissionError("只有签发主管可以登记签发身份")
    product = db.get(m.Product, data.product_id)
    if product is None:
        raise LookupError("产品不存在")
    if data.valid_until <= data.valid_from:
        raise ValueError("有效期结束必须晚于开始")
    identity = m.SigningIdentity(
        identity_no=next_no(db, m.SigningIdentity, "identity_no", "SIG"),
        display_name=data.display_name, product_id=product.id,
        state="active", valid_from=data.valid_from, valid_until=data.valid_until,
        registered_by=user.id, registered_at=clock.now(), note=data.note or "",
    )
    db.add(identity)
    db.flush()
    log(db, "signing",
        f"签发主管 {user.name} 登记签发身份 {identity.identity_no}（{identity.display_name}）"
        f"有效期 {identity.valid_from}..{identity.valid_until}",
        user.id, {"identity_id": identity.id, "product_id": product.id})
    db.commit()
    return identity


def revoke_identity(db: Session, user: m.User, identity_id: int, reason: str) -> m.SigningIdentity:
    """撤销是显式新事实（只增）；撤销后该身份的新签名不再被任何新安装接受。"""
    if user.role != "signing_admin":
        raise PermissionError("只有签发主管可以撤销签发身份")
    identity = db.get(m.SigningIdentity, identity_id)
    if identity is None:
        raise LookupError("签发身份不存在")
    if identity.state == "revoked":
        raise ValueError("该身份已撤销，不可重复撤销")
    identity.state = "revoked"
    identity.revoked_at = clock.now()
    identity.revoked_by = user.id
    identity.revoke_reason = reason or "签发主管登记撤销"
    db.flush()
    log(db, "signing",
        f"签发身份 {identity.identity_no} 于模拟分钟 {identity.revoked_at} 被撤销：{identity.revoke_reason}"
        "（离线客户端在取得新的根签状态前不承诺得知该撤销）",
        user.id, {"identity_id": identity.id})
    db.commit()
    return identity


def identity_effective(identity: m.SigningIdentity, at_minute: int) -> tuple[bool, str]:
    """推导身份在某时刻是否有效（撤销优先，其次期间）。"""
    if identity.state == "revoked":
        return False, f"身份 {identity.identity_no} 已撤销（撤销于 {identity.revoked_at}）"
    if at_minute < identity.valid_from:
        return False, f"身份 {identity.identity_no} 尚未到生效时间 {identity.valid_from}"
    if at_minute > identity.valid_until:
        return False, (f"身份 {identity.identity_no} 已于第 {identity.valid_until} 日到期"
                       "（旧身份宽限期结束，新安装不能只凭旧签名通过）")
    return True, "有效"


# --- 待发制品与独立核签 -------------------------------------------------------

def create_artifact(db: Session, user: m.User, data) -> m.ReleaseArtifact:
    """把一个已批准构建的实际待发文件登记为制品，并计算受控内容摘要。"""
    if user.role not in ("release", "signer", "signing_admin"):
        raise PermissionError("发布/签发角色才能登记待发制品")
    build = db.get(m.Build, data.build_id)
    if build is None:
        raise LookupError("构建不存在")
    if build.candidate_state != "approved":
        raise PermissionError("只能为已通过 QA 且已批准的构建制作发布制品")
    defect = db.get(m.Defect, build.defect_id)
    artifact = m.ReleaseArtifact(
        artifact_no=next_no(db, m.ReleaseArtifact, "artifact_no", "ART"),
        build_id=build.id, product_id=defect.product_id,
        content_ref=data.content_ref, content=data.content,
        content_digest=simulated_digest(data.content),
        created_by=user.id, created_at=clock.now(), note=data.note or "",
    )
    db.add(artifact)
    db.flush()
    log(db, "artifact",
        f"{artifact.artifact_no} 绑定构建 {build.build_no}，实际文件 {artifact.content_ref} "
        f"内容摘要 {artifact.content_digest}",
        user.id, {"artifact_id": artifact.id, "build_id": build.id,
                  "digest": artifact.content_digest})
    db.commit()
    return artifact


def sign_artifact(db: Session, user: m.User, data) -> m.ArtifactSignature:
    """独立签发员核对“获批构建 + 实际待发制品摘要”后提交签发。

    门禁：
    - 仅独立签发员（signer）可签发；构建开发者本人不能签自己的制品。
    - 制品对应构建必须已批准；提交的待发摘要必须与端内登记的实际文件摘要一致，
      否则视为“实际制品与获批构建不符 / 文件被换”，拒绝签发。
    - 签名记录绑定摘要、构建号与身份有效期快照；同一身份对同一制品只允许一条。
    """
    if user.role != "signer":
        raise PermissionError("只有独立签发员可以提交制品签发；开发者不能自批自签")
    artifact = db.get(m.ReleaseArtifact, data.artifact_id)
    if artifact is None:
        raise LookupError("制品不存在")
    identity = db.get(m.SigningIdentity, data.identity_id)
    if identity is None:
        raise LookupError("签发身份不存在")
    build = db.get(m.Build, artifact.build_id)

    # 职责分离：独立签发员不能是该制品构建的开发者
    if user.id == build.developer_id:
        raise PermissionError(
            f"签发员 {user.name} 正是构建 {build.build_no} 的开发者，"
            "构建开发者不能签发自己的制品，需由独立签发员核对")

    if build.candidate_state != "approved":
        raise PermissionError(f"构建 {build.build_no} 尚未批准，不能签发")

    # 摘要核对：签发员必须核对实际待发文件，手填摘要与端内实际摘要不符即拒
    actual_digest = data.actual_digest or ""
    if actual_digest != artifact.content_digest:
        raise PermissionError(
            "提交的待发文件摘要与端内登记的实际制品摘要不一致："
            f"提交 {actual_digest} ≠ 实际 {artifact.content_digest}；"
            "实际制品可能被换或与获批构建不符，拒绝签发")

    ok, why = identity_effective(identity, clock.now())
    if not ok:
        raise PermissionError(f"不能用该身份签发：{why}")
    if identity.product_id != artifact.product_id:
        raise PermissionError("签发身份与制品不属于同一产品")

    exists = db.execute(select(m.ArtifactSignature).where(
        m.ArtifactSignature.artifact_id == artifact.id,
        m.ArtifactSignature.identity_id == identity.id)).scalar_one_or_none()
    if exists is not None:
        raise ValueError(f"身份 {identity.identity_no} 已对该制品签发过，不可重复签发")

    receipt = getattr(data, "simulate_receipt", "acknowledged") or "acknowledged"
    if receipt not in ("acknowledged", "pending_receipt", "receipt_unknown"):
        raise ValueError("simulate_receipt 只能是 acknowledged/pending_receipt/receipt_unknown")
    init_receipt = "acknowledged" if receipt == "acknowledged" else receipt
    sig = m.ArtifactSignature(
        sig_no=next_no(db, m.ArtifactSignature, "sig_no", "SIGREC"),
        artifact_id=artifact.id, identity_id=identity.id, signer_id=user.id,
        digest_bound=artifact.content_digest, build_id_bound=build.id,
        build_no_bound=build.build_no,
        identity_valid_from=identity.valid_from, identity_valid_until=identity.valid_until,
        sig_value=simulated_signature(
            "ARTSIG", artifact.id, identity.identity_no, artifact.content_digest,
            build.build_no, identity.valid_from, identity.valid_until),
        receipt_state=init_receipt, created_at=clock.now(),
        acknowledged_at=clock.now() if receipt == "acknowledged" else None,
        receipt_note=None if receipt == "acknowledged"
        else ("签发通道尚未回执" if receipt == "pending_receipt"
              else "签发操作回执未知，需经原操作查询恢复，不自动重发"),
    )
    db.add(sig)
    db.flush()
    log(db, "signing",
        f"独立签发员 {user.name} 核对构建 {build.build_no} 与实际制品 {artifact.artifact_no} "
        f"摘要一致后，用 {identity.identity_no} 完成签发 {sig.sig_no}（双签时每个身份各一次；"
        f"回执状态 {sig.receipt_state}）",
        user.id, {"signature_id": sig.id, "artifact_id": artifact.id,
                  "identity_id": identity.id, "digest": sig.digest_bound,
                  "receipt_state": sig.receipt_state})
    db.commit()
    return sig


def mark_receipt_unknown(db: Session, user: m.User, signature_id: int, note: str) -> m.ArtifactSignature:
    """演示：签发操作回执未知（不臆造成功，也不重发覆盖原记录）。"""
    sig = db.get(m.ArtifactSignature, signature_id)
    if sig is None:
        raise LookupError("签发记录不存在")
    if sig.receipt_state in ("acknowledged", "failed"):
        raise ValueError("该签发已有定论回执，不能再标记为未知")
    sig.receipt_state = "receipt_unknown"
    sig.receipt_note = note or "签发通道回执未知，保持待确认，不自动重发"
    db.flush()
    log(db, "signing", f"{sig.sig_no} 回执未知：{sig.receipt_note}",
        user.id, {"signature_id": sig.id})
    db.commit()
    return sig


def resolve_receipt(db: Session, user: m.User, signature_id: int,
                    state: str, note: str) -> m.ArtifactSignature:
    """原操作查询恢复后补登记回执（确认成功/失败），保留原签发事实。"""
    if state not in ("acknowledged", "failed"):
        raise ValueError("回执定论只能是 acknowledged 或 failed")
    sig = db.get(m.ArtifactSignature, signature_id)
    if sig is None:
        raise LookupError("签发记录不存在")
    sig.receipt_state = state
    sig.receipt_note = note or ("原操作查询恢复，确认签发成功" if state == "acknowledged"
                                else "原操作查询恢复，确认签发失败")
    if state == "acknowledged":
        sig.acknowledged_at = clock.now()
    db.flush()
    log(db, "signing", f"{sig.sig_no} 回执定论 {state}（保留原签发记录，未重发）",
        user.id, {"signature_id": sig.id})
    db.commit()
    return sig


# --- 根身份与根签声明 ---------------------------------------------------------

def ensure_root(db: Session) -> m.RootIdentity:
    root = db.execute(select(m.RootIdentity).order_by(
        m.RootIdentity.id)).scalars().first()
    return root  # 由种子保证存在


def issue_status_doc(db: Session, user: m.User, data) -> m.RootTrustStatement:
    """根签发身份状态说明：产品范围、可离线持有、带有效期。

    状态说明有效期内只说明“本题准许离线验证”，不宣称客户端知道所有刚发生的撤销。
    """
    if user.role != "root":
        raise PermissionError("只有独立根身份可以签发身份状态说明")
    root = ensure_root(db)
    identity = db.get(m.SigningIdentity, data.identity_id)
    if identity is None:
        raise LookupError("签发身份不存在")
    if data.valid_until <= clock.now():
        raise ValueError("状态说明有效期结束必须晚于当前模拟分钟")
    rts = m.RootTrustStatement(
        stmt_no=next_no(db, m.RootTrustStatement, "stmt_no", "RTS"),
        root_id=root.id, kind="status_doc", target_identity_id=identity.id,
        product_id=identity.product_id,
        state_attested=data.state_attested,
        valid_from=clock.now(), valid_until=data.valid_until,
        scope={"type": "product", "product_id": identity.product_id,
               "audience": "all-clients", "offline_allowed": True},
        root_signature=root_status_doc_sig(
            root.root_no, identity.identity_no, data.state_attested,
            clock.now(), data.valid_until),
        issued_by=user.id, issued_at=clock.now(),
        note=data.note or "根签身份状态说明（离线持有，有效期内准许离线验证）",
    )
    db.add(rts)
    db.flush()
    log(db, "root",
        f"根身份 {root.root_no} 签发身份状态说明 {rts.stmt_no}：{identity.identity_no}="
        f"{rts.state_attested}，有效期至第 {rts.valid_until} 日（离线可用，不承诺同步即时撤销）",
        user.id, {"rts_id": rts.id, "identity_id": identity.id,
                  "valid_until": rts.valid_until})
    db.commit()
    return rts


def issue_trust_declaration(db: Session, user: m.User, data) -> m.RootTrustStatement:
    """根签信任更新声明：必须绑定某台设备本机即时挑战，且只对该设备有效。"""
    if user.role != "root":
        raise PermissionError("只有独立根身份可以签发信任更新声明")
    root = ensure_root(db)
    device = db.get(m.ClientDevice, data.device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    if not device.online:
        raise PermissionError(
            f"设备 {device.device_no} 当前离线：修改受信集合只支持连接已认证管理端，"
            "不能离线或经制品包附带文件取得信任声明")
    challenge = db.get(m.ClientChallenge, data.challenge_id)
    if challenge is None:
        raise LookupError("挑战不存在")
    if challenge.device_id != device.id:
        raise PermissionError("挑战不属于该设备：根声明接收范围错误，拒绝签发")
    if challenge.state != "open":
        raise PermissionError("该挑战已被使用或过期，需重新核本机即时挑战")
    identity = db.get(m.SigningIdentity, data.identity_id)
    if identity is None:
        raise LookupError("签发身份不存在")

    vu = data.valid_until
    if vu is None or vu <= clock.now():
        vu = identity.valid_until
    rts = m.RootTrustStatement(
        stmt_no=next_no(db, m.RootTrustStatement, "stmt_no", "RTS"),
        root_id=root.id, kind="trust_declaration", target_identity_id=identity.id,
        product_id=identity.product_id, state_attested=data.state_attested,
        valid_from=clock.now(), valid_until=vu,
        client_device_id=device.id, challenge_id=challenge.id,
        challenge_nonce=challenge.nonce,
        scope={"type": "single-device", "device_id": device.id,
               "device_no": device.device_no, "challenge_nonce": challenge.nonce},
        root_signature=root_trust_decl_sig(
            root.root_no, device.device_no, challenge.nonce,
            identity.identity_no, data.state_attested),
        issued_by=user.id, issued_at=clock.now(),
        note=data.note or "根签信任更新声明（绑定本机挑战，仅本设备范围）",
    )
    db.add(rts)
    db.flush()
    # 挑战即时消费，防重放
    challenge.state = "consumed"
    challenge.consumed_at = clock.now()
    challenge.consumed_by_rts_id = rts.id
    log(db, "root",
        f"根身份为设备 {device.device_no} 签发绑定本机挑战 {challenge.nonce} 的信任声明 "
        f"{rts.stmt_no}（{identity.identity_no}={rts.state_attested}，仅限本设备）",
        user.id, {"rts_id": rts.id, "device_id": device.id,
                  "challenge_id": challenge.id, "identity_id": identity.id})
    db.commit()
    return rts


def transition_protocol() -> dict:
    """如实说明平台选择的过渡协议与另一种对照（本平台只实现双签过渡一种）。"""
    return {
        "selected": "dual-signature",
        "legacy_grace_days": LEGACY_GRACE_DAYS,
        "options": [
            {
                "key": "dual-signature",
                "selected": True,
                "name": "过渡期同一制品带旧、新两个身份签名（双签）",
                "rule": "旧客户端凭原信任与未过期状态说明仍可装；每个制品需两次独立签发，"
                        "旧身份须继续保管并追踪到第 7 日退出",
                "per_artifact_signing_ops": 2,
            },
            {
                "key": "trust-first",
                "selected": False,
                "name": "先给客户端装可信新身份声明，再发新身份单签制品（对照，未实现）",
                "rule": "新身份每制品只签一次；但未取得本机绑定根声明的客户端必须等待，"
                        "不能暂时关闭校验；离线设备第 3 日恢复后才能装",
                "per_artifact_signing_ops": 1,
            },
        ],
        "constraints": [
            "客户端只接受端内可查签名且摘要与实际文件一致；手填“有效”不是签名",
            "受信集合只能在线核验根声明后变更，不支持从制品包附带文件改信任",
            "旧身份第 7 日失效后，任何新安装不能只凭旧签名通过",
            "状态说明有效期内只准许离线验证，不承诺客户端得知刚发生的撤销",
        ],
    }
