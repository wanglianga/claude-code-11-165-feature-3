"""客户端受信集合、本机挑战、离线导入、签名验证与安装回告（本地模拟）。

两类既有接口严格沿用，不新增绕过接口：
1. 制品安装：支持管理员**离线导入文件**（import），导入只落实际文件与端内签名缓存，
   不修改受信集合。
2. 受信集合变更：只支持**连接已认证管理端、核本机即时挑战后取得根签声明**，
   不支持从任意制品包附带文件改信任，也不能把一台设备的根签声明用到另一台。

验证口径（双签过渡：验“一条当前合格签名”即可）：
- 签名必须端内可查（在该设备签名缓存中），手填字符串不是签名；
- 签名绑定摘要必须与设备上实际文件摘要一致（制品被换即失败）；
- 签名绑定构建必须就是当前制品来源构建（签名来自另构建即失败）；
- 签发身份当前有效（未撤销、未到期），且在本机受信集合中为 trusted；
- 设备须持有该身份当前仍在有效期内的根签状态说明；说明 attest revoked 即拒；
- 离线且状态说明过期、又取不到新可信状态资料 → 保持 pending_verification，不擅自放行。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no
from .signing import (
    simulated_digest, root_status_doc_sig, root_trust_decl_sig, identity_effective,
)


# --- 设备连通性 ---------------------------------------------------------------

def set_device_online(db: Session, user: m.User, device_id: int, online: bool) -> m.ClientDevice:
    if user.role != "release":
        raise PermissionError("仅管理端（发布管理员）可切换客户端连接状态")
    device = db.get(m.ClientDevice, device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    device.online = online
    db.flush()
    log(db, "client",
        f"设备 {device.device_no} 连接状态改为 {'在线（可连管理端）' if online else '离线'}",
        user.id, {"device_id": device.id, "online": online})
    db.commit()
    return device


# --- 本机即时挑战 -------------------------------------------------------------

def create_challenge(db: Session, user: m.User, device_id: int) -> m.ClientChallenge:
    if user.role != "release":
        raise PermissionError("仅管理端可为本机核即时挑战")
    device = db.get(m.ClientDevice, device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    if not device.online:
        raise PermissionError(
            f"设备 {device.device_no} 离线：挑战与信任声明只能连接已认证管理端时办理")
    challenge = m.ClientChallenge(
        nonce="PENDING", device_id=device.id, state="open", created_at=clock.now())
    db.add(challenge)
    db.flush()
    challenge.nonce = f"NONCE-{device.id}-{challenge.id}"
    db.flush()
    log(db, "client",
        f"设备 {device.device_no} 本机即时挑战 {challenge.nonce}（一次性，声明须回填同一 nonce）",
        user.id, {"challenge_id": challenge.id, "device_id": device.id})
    db.commit()
    return challenge


# --- 根声明核验（信任变更唯一入口） --------------------------------------------

def _root(db: Session) -> m.RootIdentity:
    root = db.execute(select(m.RootIdentity).order_by(m.RootIdentity.id)).scalars().first()
    if root is None:
        raise LookupError("根身份未初始化")
    return root


def _verify_root_status_sig(rts: m.RootTrustStatement, root: m.RootIdentity,
                            identity: m.SigningIdentity) -> bool:
    return rts.root_signature == root_status_doc_sig(
        root.root_no, identity.identity_no, rts.state_attested,
        rts.valid_from, rts.valid_until)


def _verify_root_trust_sig(rts: m.RootTrustStatement, root: m.RootIdentity,
                           device: m.ClientDevice,
                           identity: m.SigningIdentity) -> bool:
    return rts.root_signature == root_trust_decl_sig(
        root.root_no, device.device_no, rts.challenge_nonce or "",
        identity.identity_no, rts.state_attested)


def obtain_status_doc(db: Session, user: m.User, device_id: int, rts_id: int) -> m.ClientStatusDocHold:
    """在线取得根签身份状态说明（离线可用，按其有效期约束离线验证）。"""
    if user.role != "release":
        raise PermissionError("仅管理端可拉取根签状态说明")
    device = db.get(m.ClientDevice, device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    if not device.online:
        raise PermissionError(
            f"设备 {device.device_no} 离线，无法连接管理端取得新的状态说明；"
            "已持有的未过期说明仍可用于离线验证")
    rts = db.get(m.RootTrustStatement, rts_id)
    if rts is None or rts.kind != "status_doc":
        raise LookupError("根签状态说明不存在")
    identity = db.get(m.SigningIdentity, rts.target_identity_id)
    root = _root(db)
    if not _verify_root_status_sig(rts, root, identity):
        raise PermissionError("状态说明根签名核验失败，拒绝接收")
    exists = db.execute(select(m.ClientStatusDocHold).where(
        m.ClientStatusDocHold.device_id == device.id,
        m.ClientStatusDocHold.rts_id == rts.id)).scalar_one_or_none()
    if exists is not None:
        raise ValueError("该设备已持有此状态说明，无需重复取得")
    hold = m.ClientStatusDocHold(device_id=device.id, rts_id=rts.id, obtained_at=clock.now())
    db.add(hold)
    db.flush()
    log(db, "client",
        f"设备 {device.device_no} 取得 {identity.identity_no} 根签状态说明 {rts.stmt_no}"
        f"（有效期至第 {rts.valid_until} 日；{rts.state_attested}）",
        user.id, {"device_id": device.id, "rts_id": rts.id})
    db.commit()
    return hold


def apply_trust_declaration(db: Session, user: m.User, device_id: int,
                            rts_id: int) -> m.ClientTrustEntry:
    """核验根签信任声明并变更本机受信集合（唯一信任写入口）。"""
    if user.role != "release":
        raise PermissionError("仅管理端可在根验证通过后更新受信集合")
    device = db.get(m.ClientDevice, device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    if not device.online:
        raise PermissionError(
            f"设备 {device.device_no} 离线：受信集合只能在线办理，"
            "不支持离线或制品包附带文件改信任")
    rts = db.get(m.RootTrustStatement, rts_id)
    if rts is None:
        raise LookupError("根签声明不存在")
    if rts.kind != "trust_declaration":
        raise PermissionError("状态说明不能用于改受信集合；需绑定本机挑战的信任更新声明")

    # 接收范围核验：声明只对其绑定的那一台设备有效，不能拿 A 机声明装到 B 机
    if rts.client_device_id != device.id:
        target = db.get(m.ClientDevice, rts.client_device_id) if rts.client_device_id else None
        raise PermissionError(
            f"根声明接收范围错误：{rts.stmt_no} 绑定设备 "
            f"{target.device_no if target else rts.client_device_id}，"
            f"不能用于本机 {device.device_no}")

    identity = db.get(m.SigningIdentity, rts.target_identity_id)
    root = _root(db)
    if not _verify_root_trust_sig(rts, root, device, identity):
        raise PermissionError("信任声明根签名核验失败，受信集合保持不变")

    challenge = db.get(m.ClientChallenge, rts.challenge_id) if rts.challenge_id else None
    if challenge is None or challenge.device_id != device.id or challenge.state != "consumed":
        raise PermissionError("声明绑定的本机挑战无效或不属于本机，拒绝更新信任")
    if rts.challenge_nonce != challenge.nonce:
        raise PermissionError("挑战 nonce 不一致，拒绝更新信任（防重放）")

    entry = m.ClientTrustEntry(
        device_id=device.id, identity_id=identity.id,
        state="trusted" if rts.state_attested == "trusted" else "revoked",
        source_rts_id=rts.id, effective_at=clock.now(),
        note=f"经 {rts.stmt_no} 根验证通过后更新（绑定挑战 {challenge.nonce}）",
    )
    db.add(entry)
    db.flush()
    log(db, "trust",
        f"设备 {device.device_no} 受信集合变更：{identity.identity_no} -> {entry.state}"
        f"（依据 {rts.stmt_no}，根验证通过、本机挑战 {challenge.nonce}）",
        user.id, {"device_id": device.id, "identity_id": identity.id,
                  "rts_id": rts.id, "state": entry.state})
    db.commit()
    return entry


def current_trust_map(db: Session, device_id: int) -> dict[int, str]:
    """每个身份取最新一条受信变更行作为当前状态。"""
    rows = db.execute(select(m.ClientTrustEntry).where(
        m.ClientTrustEntry.device_id == device_id).order_by(
        m.ClientTrustEntry.id)).scalars().all()
    return {r.identity_id: r.state for r in rows}


def _held_status_docs(db: Session, device_id: int) -> list[tuple[m.ClientStatusDocHold,
                                                                 m.RootTrustStatement]]:
    holds = db.execute(select(m.ClientStatusDocHold).where(
        m.ClientStatusDocHold.device_id == device_id)).scalars().all()
    out = []
    for h in holds:
        rts = db.get(m.RootTrustStatement, h.rts_id)
        if rts is not None:
            out.append((h, rts))
    return out


# --- 管理员离线/在线导入制品（既有接口，不改信任） ------------------------------

def import_artifact(db: Session, user: m.User, data) -> m.ClientImport:
    """管理员把实际制品文件导入设备；可注入被换内容以演示摘要不一致。

    只落实际文件、实际摘要与端内签名缓存；绝不修改受信集合。
    """
    if user.role != "release":
        raise PermissionError("仅管理员可向客户端导入制品文件")
    device = db.get(m.ClientDevice, data.device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    artifact = db.get(m.ReleaseArtifact, data.artifact_id)
    if artifact is None:
        raise LookupError("制品不存在")
    method = data.method or "offline_file"
    if method not in ("offline_file", "online_fetch"):
        raise ValueError("导入方式只能是 offline_file 或 online_fetch")
    if method == "online_fetch" and not device.online:
        raise PermissionError("设备离线，不能在线拉取；可由管理员离线导入同一文件")

    # 默认导入端内登记的原始文件；传入 tamper_content 即演示“实际文件被换”
    actual_content = data.tamper_content if data.tamper_content is not None else artifact.content
    actual_digest = simulated_digest(actual_content)
    swapped = actual_digest != artifact.content_digest

    imp = m.ClientImport(
        import_no=next_no(db, m.ClientImport, "import_no", "IMP"),
        device_id=device.id, artifact_id=artifact.id, method=method,
        actual_content=actual_content, actual_digest=actual_digest,
        actor_id=user.id, created_at=clock.now(),
        note=("管理员人工离线导入同一文件" if method == "offline_file"
              else "在线拉取制品文件") + ("；注入：实际文件内容已被换" if swapped else ""),
    )
    db.add(imp)
    db.flush()

    # 端内可查签名缓存随包进入（它不是受信集合，不能改信任）
    sigs = db.execute(select(m.ArtifactSignature).where(
        m.ArtifactSignature.artifact_id == artifact.id)).scalars().all()
    cached = 0
    for sig in sigs:
        exists = db.execute(select(m.ClientSignatureCache).where(
            m.ClientSignatureCache.device_id == device.id,
            m.ClientSignatureCache.signature_id == sig.id)).scalar_one_or_none()
        if exists is None:
            db.add(m.ClientSignatureCache(
                device_id=device.id, signature_id=sig.id,
                source="import_package", cached_at=clock.now()))
            cached += 1
    log(db, "client",
        f"{imp.import_no} 设备 {device.device_no} 经 {method} 导入 {artifact.artifact_no}："
        f"实际摘要 {actual_digest}{'（与登记摘要不一致，文件被换）' if swapped else ''}，"
        f"随包端内签名缓存 {cached} 条（不修改受信集合）",
        user.id, {"import_id": imp.id, "device_id": device.id,
                  "artifact_id": artifact.id, "swapped": swapped})
    db.commit()
    return imp


# --- 验证与安装回告 -----------------------------------------------------------

def _latest_import(db: Session, device_id: int, artifact_id: int) -> m.ClientImport | None:
    return db.execute(select(m.ClientImport).where(
        m.ClientImport.device_id == device_id,
        m.ClientImport.artifact_id == artifact_id).order_by(
        m.ClientImport.id.desc())).scalars().first()


def verify_and_install(db: Session, user: m.User, device_id: int,
                       artifact_id: int,
                       foreign_signature_id: int | None = None) -> m.InstallReport:
    """客户端本地验证并回告；双签下验一条当前合格签名即接受。"""
    if user.role != "release":
        raise PermissionError("仅管理端可代客户端提交验证安装回告")
    device = db.get(m.ClientDevice, device_id)
    if device is None:
        raise LookupError("客户端设备不存在")
    artifact = db.get(m.ReleaseArtifact, artifact_id)
    if artifact is None:
        raise LookupError("制品不存在")
    build = db.get(m.Build, artifact.build_id)
    now = clock.now()

    imp = _latest_import(db, device.id, artifact.id)
    if imp is None:
        raise PermissionError(
            f"设备 {device.device_no} 尚未导入 {artifact.artifact_no} 文件，"
            "无实际文件可核对摘要，不能验证安装")
    actual_digest = imp.actual_digest

    trust = current_trust_map(db, device.id)
    docs = _held_status_docs(db, device.id)
    # 已应用到本机的根签信任声明（单设备范围）也是当前根佐证的来源
    trust_rows = db.execute(select(m.ClientTrustEntry).where(
        m.ClientTrustEntry.device_id == device.id)).scalars().all()
    decl_rts: list[m.RootTrustStatement] = []
    for tr in trust_rows:
        if tr.source_rts_id is not None:
            rts = db.get(m.RootTrustStatement, tr.source_rts_id)
            if rts is not None and rts.kind == "trust_declaration":
                decl_rts.append(rts)
    cached_rows = db.execute(select(m.ClientSignatureCache).where(
        m.ClientSignatureCache.device_id == device.id)).scalars().all()
    cached_sig_ids = {c.signature_id for c in cached_rows}
    sigs = list(db.execute(select(m.ArtifactSignature).where(
        m.ArtifactSignature.artifact_id == artifact.id)).scalars().all())
    foreign_sig: m.ArtifactSignature | None = None
    if foreign_signature_id is not None:
        # 演示“签名来自另构建”：把别制品/别构建的签名当作包内附带签名塞进来，
        # 它在端内可查（缓存命中）但 build_id_bound 与当前制品不同，必须被拒。
        foreign_sig = db.get(m.ArtifactSignature, foreign_signature_id)
        if foreign_sig is None:
            raise LookupError("注入的另构建签名不存在")
        if foreign_sig.artifact_id == artifact.id:
            raise ValueError("注入签名必须来自另一个制品/构建")
        sigs.append(foreign_sig)
        cached_sig_ids.add(foreign_sig.id)

    basis: dict = {
        "device": device.device_no, "artifact": artifact.artifact_no,
        "build_no": build.build_no, "actual_digest": actual_digest,
        "registered_digest": artifact.content_digest,
        "content_swapped": actual_digest != artifact.content_digest,
        "online": device.online, "checked_at": now, "signature_checks": [],
    }

    hard_rejections: list[str] = []
    soft_pending: list[str] = []
    matched_sig: m.ArtifactSignature | None = None

    def root_attestation(identity_id: int) -> tuple[m.RootTrustStatement | None, str]:
        """当前根佐证：在有效期内的状态说明（产品范围）或本机根签信任声明（单设备）。"""
        candidates = [r for _, r in docs
                      if r.target_identity_id == identity_id
                      and r.valid_from <= now <= r.valid_until]
        candidates += [r for r in decl_rts
                       if r.target_identity_id == identity_id
                       and r.valid_from <= now <= r.valid_until]
        if not candidates:
            return None, "无当前有效期内的根签状态说明或本机根签信任声明"
        return sorted(candidates, key=lambda r: r.id)[-1], ""

    if not sigs:
        hard_rejections.append("制品没有任何受控签发记录")
    if not cached_sig_ids and sigs:
        hard_rejections.append("设备端内签名缓存为空：手填“有效”不是签名，必须端内可查")

    for sig in sigs:
        identity = db.get(m.SigningIdentity, sig.identity_id)
        check: dict = {"sig_no": sig.sig_no, "identity": identity.identity_no,
                       "in_device_cache": sig.id in cached_sig_ids, "ok": False, "problems": []}

        if sig.id not in cached_sig_ids:
            check["problems"].append("签名不在本设备端内可查缓存中")
        if sig.receipt_state != "acknowledged":
            label = {"pending_receipt": "签发回执尚未确认",
                     "receipt_unknown": "签发操作回执未知，需经原操作查询恢复",
                     "failed": "签发回执定论失败"}.get(sig.receipt_state, "回执未确认")
            check["problems"].append(label)
            soft_pending.append(f"{sig.sig_no}：{label}")
        # 摘要与实际文件一致性
        if sig.digest_bound != actual_digest:
            check["problems"].append(
                f"签名绑定摘要 {sig.digest_bound} ≠ 实际文件摘要 {actual_digest}（制品内容被换）")
            hard_rejections.append(f"{sig.sig_no}：摘要与实际文件不一致")
        # 签名必须来自当前制品的来源构建
        if sig.build_id_bound != artifact.build_id:
            check["problems"].append(
                f"签名来自另构建 {sig.build_no_bound}，当前制品来源 {build.build_no}")
            hard_rejections.append(f"{sig.sig_no}：签名来自另构建")
        # 身份当前有效性
        ok_eff, why_eff = identity_effective(identity, now)
        if not ok_eff:
            check["problems"].append(why_eff)
            # 到期/撤销是确定性硬事实，即使在线也无法通过
            hard_rejections.append(f"{sig.sig_no}：{why_eff}")
        # 本机受信集合
        trust_state = trust.get(identity.id)
        if trust_state == "revoked":
            check["problems"].append("本机受信集合已把该身份标记为撤销")
            hard_rejections.append(f"{sig.sig_no}：本机受信集合载明身份已撤销")
        elif trust_state != "trusted":
            check["problems"].append(
                f"身份 {identity.identity_no} 不在本机受信集合（当前={trust_state or '未登记'}）")
            if device.online:
                hard_rejections.append(f"{sig.sig_no}：本机不信任该身份")
            else:
                soft_pending.append(f"{sig.sig_no}：本机尚未取得该身份信任，离线无法办理")
        # 当前根佐证（状态说明产品范围 / 本机信任声明单设备范围）
        doc, doc_problem = root_attestation(identity.id)
        if doc is None:
            check["problems"].append(doc_problem)
            if device.online:
                hard_rejections.append(f"{sig.sig_no}：{doc_problem}")
            else:
                soft_pending.append(
                    f"{sig.sig_no}：离线且状态说明过期/缺失，取不到新可信状态资料")
        elif doc.state_attested == "revoked":
            check["problems"].append(
                f"当前根佐证 {doc.stmt_no} 载明该身份已撤销")
            hard_rejections.append(f"{sig.sig_no}：根佐证载明身份已撤销")

        check["ok"] = not check["problems"]
        if check["ok"] and matched_sig is None:
            matched_sig = sig
        basis["signature_checks"].append(check)

    # 汇总决策
    prior = db.execute(select(m.InstallReport).where(
        m.InstallReport.device_id == device.id,
        m.InstallReport.artifact_id == artifact.id,
        m.InstallReport.decision == "accepted").order_by(
        m.InstallReport.id)).scalars().first()

    if matched_sig is not None:
        decision, installed = "accepted", True
        reason = (f"双签核验：{matched_sig.sig_no} 为当前合格签名"
                  "（端内可查、摘要与实际文件一致、身份有效且本机受信、状态说明在有效期内）")
    elif hard_rejections:
        decision, installed = "rejected", False
        reason = "；".join(dict.fromkeys(hard_rejections))
    else:
        decision, installed = "pending_verification", False
        reason = "；".join(dict.fromkeys(soft_pending)) or "条件不足，保持待验证"

    report = m.InstallReport(
        report_no=next_no(db, m.InstallReport, "report_no", "RPT"),
        device_id=device.id, artifact_id=artifact.id, decision=decision,
        installed=installed, reason=reason,
        matched_signature_id=matched_sig.id if matched_sig else None,
        installed_build_no=build.build_no if installed else None,
        installed_digest=actual_digest if installed else None,
        basis=basis, report_state="first", created_at=now,
    )
    if prior is not None:
        # 重复回告：标记并关联首报，不重复计为一次新安装
        report.report_state = "duplicate"
        report.duplicate_of_id = prior.id
        report.reason = f"重复回告（首报 {prior.report_no} 已记录）：" + reason
    db.add(report)
    db.flush()

    if installed:
        log(db, "install-verify",
            f"设备 {device.device_no} 接受并安装 {artifact.artifact_no}：实际文件、有效签发 "
            f"{matched_sig.sig_no}、受信集合与已安装构建 {build.build_no} 互相对应",
            user.id, {"report_id": report.id, "device_id": device.id,
                      "artifact_id": artifact.id, "matched_signature_id": matched_sig.id,
                      "duplicate": report.report_state == "duplicate"})
    else:
        log(db, "install-verify",
            f"设备 {device.device_no} 对 {artifact.artifact_no} 判定 {decision}：{reason}",
            user.id, {"report_id": report.id, "decision": decision})
    db.commit()
    return report
