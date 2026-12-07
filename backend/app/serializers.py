"""只读序列化：把 ORM 事实转成 API 视图；派生状态来自当前有效证据。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .services.common import user_ref
from .services.builds import build_qa_summary
from .services.release import coverage_for_support


def product_brief(db: Session, p: m.Product) -> dict:
    configs = db.execute(select(m.ProductConfig).where(
        m.ProductConfig.product_id == p.id).order_by(m.ProductConfig.id)).scalars().all()
    rev = db.execute(select(m.SupportConfigRevision).where(
        m.SupportConfigRevision.product_id == p.id).order_by(
        m.SupportConfigRevision.effective_from.desc(),
        m.SupportConfigRevision.id.desc())).scalars().first()
    return {
        "id": p.id, "name": p.name, "current_version": p.current_version,
        "configs": [{"key": c.key, "name": c.name, "description": c.description}
                    for c in configs],
        "current_support_configs": rev.config_keys if rev else [],
        "support_revision_id": rev.id if rev else None,
        "support_effective_from": rev.effective_from if rev else None,
    }


def defect_detail(db: Session, d: m.Defect) -> dict:
    reporter = db.get(m.User, d.reporter_id)
    product = db.get(m.Product, d.product_id)
    repro = db.execute(select(m.ReproAttempt).where(
        m.ReproAttempt.defect_id == d.id).order_by(m.ReproAttempt.id)).scalars().all()
    return {
        "id": d.id, "key": d.key, "title": d.title,
        "product_id": d.product_id, "product_name": product.name,
        "affected_versions": list(d.affected_versions),
        "status": d.status, "created_at": d.created_at,
        "closed_at": d.closed_at, "close_note": d.close_note,
        "config": d.config, "repro_steps": d.repro_steps,
        "expected_result": d.expected_result, "actual_result": d.actual_result,
        "reporter": user_ref(reporter),
        "repro_attempts": [
            {"id": a.id, "verdict": a.verdict, "note": a.note,
             "created_at": a.created_at, "triager": user_ref(db.get(m.User, a.triager_id))}
            for a in repro
        ],
        "coverage": coverage_for_support(db, d),
    }


def message_dict(db: Session, x: m.Message) -> dict:
    return {"id": x.id, "kind": x.kind, "body": x.body,
            "created_at": x.created_at, "author": user_ref(db.get(m.User, x.author_id))}


def attachment_dict(a: m.Attachment, visible: bool = True) -> dict:
    return {"id": a.id, "filename": a.filename,
            "owner_customer": a.owner_customer, "created_at": a.created_at,
            "content": a.content if visible else None,
            "note": None if visible else "跨客户附件：未获授权，内容不可见"}


def change_dict(db: Session, c: m.Change) -> dict:
    return {"id": c.id, "change_no": c.change_no, "defect_id": c.defect_id,
            "description": c.description, "created_at": c.created_at,
            "developer": user_ref(db.get(m.User, c.developer_id))}


def build_dict(db: Session, b: m.Build) -> dict:
    change = db.get(m.Change, b.change_id)
    summary = build_qa_summary(db, b)
    return {
        "id": b.id, "build_no": b.build_no, "change_id": b.change_id,
        "change_no": change.change_no, "defect_id": b.defect_id,
        "developer": user_ref(db.get(m.User, b.developer_id)),
        "required_configs": list(b.required_configs),
        "config_summary": b.config_summary, "code_edition": b.code_edition,
        "created_at": b.created_at,
        "candidate_state": b.candidate_state, "candidate_note": b.candidate_note,
        "approved_at": b.approved_at,
        "qa_summary": summary,
    }


def test_case_dict(t: m.TestCase) -> dict:
    return {"id": t.id, "defect_id": t.defect_id, "title": t.title,
            "config_key": t.config_key, "test_input": t.test_input,
            "expected_output": t.expected_output, "steps": t.steps,
            "version": t.version, "archived": t.archived,
            "edited_from_id": t.edited_from_id, "edit_reason": t.edit_reason,
            "created_at": t.created_at}


def slot_dict(db: Session, s: m.EnvironmentSlot) -> dict:
    run = db.get(m.EnvironmentRun, s.run_id) if s.run_id else None
    return {"id": s.id, "name": s.name, "state": s.state,
            "data_domain": s.data_domain, "occupied_since": s.occupied_since,
            "run_no": run.run_no if run else None}


def run_dict(db: Session, r: m.EnvironmentRun) -> dict:
    build = db.get(m.Build, r.build_id)
    slot = db.get(m.EnvironmentSlot, r.slot_id) if r.slot_id else None
    return {
        "id": r.id, "run_no": r.run_no, "build_id": r.build_id,
        "build_no": build.build_no, "state": r.state,
        "slot": slot.name if slot else None, "data_domain": r.data_domain,
        "created_at": r.created_at, "started_at": r.started_at,
        "finished_at": r.finished_at, "queued_note": r.queued_note,
        "delay_minutes": r.delay_minutes,
        "contamination_config": r.contamination_config,
        "timeout_config": r.timeout_config,
        "live_records": r.live_records,
        "config_results": [
            {
                "id": x.id, "config_key": x.config_key, "seq": x.seq,
                "state": x.state, "phase_entered_at": x.phase_entered_at,
                "install_clear_minutes": x.install_clear_minutes,
                "test_minutes": x.test_minutes,
                "records": x.records, "actual_output": x.actual_output,
                "failure_reason": x.failure_reason,
                "isolation_check": x.isolation_check,
                "resolved_note": x.resolved_note,
            } for x in sorted(r.config_results, key=lambda z: z.seq)
        ],
    }


def installation_dict(db: Session, i: m.Installation) -> dict:
    build = db.get(m.Build, i.build_id)
    return {"id": i.id, "install_no": i.install_no, "build_id": i.build_id,
            "build_no": build.build_no, "target_customer": i.target_customer,
            "target_version": i.target_version, "requested_config": i.requested_config,
            "returned_build_no": i.returned_build_no,
            "returned_config": i.returned_config, "state": i.state,
            "matched": i.matched, "note": i.note, "created_at": i.created_at}


def event_dict(db: Session, e: m.EventLog) -> dict:
    return {"id": e.id, "ts": e.ts, "category": e.category, "message": e.message,
            "payload": e.payload, "actor": user_ref(db.get(m.User, e.actor_id))
            if e.actor_id else None}


# --- 制品签发与信任轮换只读视图 -----------------------------------------------

def root_identity_dict(r: m.RootIdentity) -> dict:
    return {"id": r.id, "root_no": r.root_no, "display_name": r.display_name,
            "note": r.note, "created_at": r.created_at}


def identity_dict(db: Session, it: m.SigningIdentity) -> dict:
    from .services.signing import identity_effective
    effective, why = identity_effective(it, clock_now(db))
    return {
        "id": it.id, "identity_no": it.identity_no, "display_name": it.display_name,
        "product_id": it.product_id, "state": it.state,
        "valid_from": it.valid_from, "valid_until": it.valid_until,
        "registered_by": user_ref(db.get(m.User, it.registered_by)),
        "registered_at": it.registered_at, "revoked_at": it.revoked_at,
        "revoke_reason": it.revoke_reason, "note": it.note,
        "effective_now": effective, "effective_reason": why,
    }


def clock_now(db: Session) -> int:
    from .db import clock
    return clock.now()


def signature_dict(db: Session, g: m.ArtifactSignature) -> dict:
    identity = db.get(m.SigningIdentity, g.identity_id)
    signer = db.get(m.User, g.signer_id)
    return {
        "id": g.id, "sig_no": g.sig_no, "artifact_id": g.artifact_id,
        "identity_id": g.identity_id, "identity_no": identity.identity_no,
        "signer": user_ref(signer), "digest_bound": g.digest_bound,
        "build_id_bound": g.build_id_bound, "build_no_bound": g.build_no_bound,
        "identity_valid_from": g.identity_valid_from,
        "identity_valid_until": g.identity_valid_until,
        "sig_value": g.sig_value, "receipt_state": g.receipt_state,
        "receipt_note": g.receipt_note, "created_at": g.created_at,
        "acknowledged_at": g.acknowledged_at,
    }


def artifact_dict(db: Session, a: m.ReleaseArtifact) -> dict:
    build = db.get(m.Build, a.build_id)
    sigs = db.execute(select(m.ArtifactSignature).where(
        m.ArtifactSignature.artifact_id == a.id).order_by(
        m.ArtifactSignature.id)).scalars().all()
    return {
        "id": a.id, "artifact_no": a.artifact_no, "build_id": a.build_id,
        "build_no": build.build_no, "product_id": a.product_id,
        "content_ref": a.content_ref, "content": a.content,
        "content_digest": a.content_digest, "created_at": a.created_at,
        "note": a.note,
        "signatures": [signature_dict(db, g) for g in sigs],
        "signature_count": len(sigs),
    }


def rts_dict(db: Session, r: m.RootTrustStatement) -> dict:
    identity = db.get(m.SigningIdentity, r.target_identity_id)
    device = db.get(m.ClientDevice, r.client_device_id) if r.client_device_id else None
    return {
        "id": r.id, "stmt_no": r.stmt_no, "kind": r.kind,
        "root_id": r.root_id, "identity_id": r.target_identity_id,
        "identity_no": identity.identity_no, "product_id": r.product_id,
        "state_attested": r.state_attested, "valid_from": r.valid_from,
        "valid_until": r.valid_until,
        "device_id": r.client_device_id,
        "device_no": device.device_no if device else None,
        "challenge_id": r.challenge_id, "challenge_nonce": r.challenge_nonce,
        "scope": r.scope, "root_signature": r.root_signature,
        "issued_at": r.issued_at, "note": r.note,
    }


def challenge_dict(c: m.ClientChallenge) -> dict:
    return {"id": c.id, "nonce": c.nonce, "device_id": c.device_id,
            "state": c.state, "created_at": c.created_at,
            "consumed_at": c.consumed_at, "consumed_by_rts_id": c.consumed_by_rts_id}


def trust_entry_dict(db: Session, e: m.ClientTrustEntry) -> dict:
    identity = db.get(m.SigningIdentity, e.identity_id)
    return {"id": e.id, "device_id": e.device_id, "identity_id": e.identity_id,
            "identity_no": identity.identity_no, "state": e.state,
            "source_rts_id": e.source_rts_id, "effective_at": e.effective_at,
            "note": e.note}


def device_dict(db: Session, d: m.ClientDevice) -> dict:
    from .services.clients import current_trust_map, _held_status_docs
    trust = current_trust_map(db, d.id)
    trust_view = []
    for identity_id, state in trust.items():
        identity = db.get(m.SigningIdentity, identity_id)
        trust_view.append({"identity_id": identity_id,
                           "identity_no": identity.identity_no, "state": state})
    docs = []
    for hold, rts in _held_status_docs(db, d.id):
        identity = db.get(m.SigningIdentity, rts.target_identity_id)
        docs.append({"hold_id": hold.id, "rts_id": rts.id, "stmt_no": rts.stmt_no,
                     "identity_no": identity.identity_no,
                     "state_attested": rts.state_attested,
                     "valid_until": rts.valid_until, "obtained_at": hold.obtained_at,
                     "in_validity": rts.valid_from <= clock_now(db) <= rts.valid_until})
    return {"id": d.id, "device_no": d.device_no, "name": d.name,
            "customer": d.customer, "online": d.online, "created_at": d.created_at,
            "note": d.note, "trust_entries": trust_view, "status_docs": docs}


def import_dict(db: Session, im: m.ClientImport) -> dict:
    artifact = db.get(m.ReleaseArtifact, im.artifact_id)
    device = db.get(m.ClientDevice, im.device_id)
    return {"id": im.id, "import_no": im.import_no, "device_id": im.device_id,
            "device_no": device.device_no, "artifact_id": im.artifact_id,
            "artifact_no": artifact.artifact_no, "method": im.method,
            "actual_digest": im.actual_digest,
            "registered_digest": artifact.content_digest,
            "swapped": im.actual_digest != artifact.content_digest,
            "created_at": im.created_at, "note": im.note}


def report_dict(db: Session, rp: m.InstallReport) -> dict:
    device = db.get(m.ClientDevice, rp.device_id)
    artifact = db.get(m.ReleaseArtifact, rp.artifact_id)
    return {"id": rp.id, "report_no": rp.report_no, "device_id": rp.device_id,
            "device_no": device.device_no, "artifact_id": rp.artifact_id,
            "artifact_no": artifact.artifact_no, "decision": rp.decision,
            "installed": rp.installed, "reason": rp.reason,
            "matched_signature_id": rp.matched_signature_id,
            "installed_build_no": rp.installed_build_no,
            "installed_digest": rp.installed_digest, "basis": rp.basis,
            "report_state": rp.report_state, "duplicate_of_id": rp.duplicate_of_id,
            "created_at": rp.created_at}
