"""制品签发：身份登记/撤销、独立核签、职责分离、摘要核对、双签、回执、根声明。"""
from app.services.signing import day_end
from .conftest import (
    auth, tick, make_approved_build, make_artifact, get_identities,
    get_devices, sign_with, dual_sign,
)


def test_identity_lifecycle_and_effective_window(client):
    ids = get_identities(client)
    legacy, new = ids["SIG-1"], ids["SIG-2"]
    # 种子：旧身份第 7 日结束到期，新身份长有效（演示日 = 60 模拟分钟）
    assert legacy["valid_until"] == day_end(7) and legacy["effective_now"] is True
    assert new["valid_until"] == day_end(365)

    # 只有签发主管能登记/撤销
    r = client.post("/api/signing/identities", headers=auth("rita"), json={
        "product_id": 1, "display_name": "x", "valid_from": 0, "valid_until": 9})
    assert r.status_code == 403
    r = client.post("/api/signing/identities", headers=auth("ivy"), json={
        "product_id": 1, "display_name": "临时身份", "valid_from": 0, "valid_until": 9})
    assert r.status_code == 201, r.text
    tmp_id = r.json()["id"]

    r = client.post(f"/api/signing/identities/{tmp_id}/revoke",
                    headers=auth("ivy"), json={"reason": "不再使用"})
    assert r.status_code == 200 and r.json()["state"] == "revoked"
    # 重复撤销被拒
    r = client.post(f"/api/signing/identities/{tmp_id}/revoke",
                    headers=auth("ivy"), json={"reason": "x"})
    assert r.status_code == 400


def test_artifact_requires_approved_build(client):
    # 未批准构建不能制作发布制品
    from .conftest import make_defect, make_test_inputs, make_test_cases, make_build, passing_edition
    make_defect(client)
    client.post("/api/defects/1/repro", headers=auth("quinn"),
                json={"verdict": "reproduced", "note": "x"})
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    b = make_build(client, passing_edition(inputs))
    r = client.post("/api/signing/artifacts", headers=auth("rita"), json={
        "build_id": b["id"], "content_ref": "x.pkg", "content": "data"})
    assert r.status_code == 403 and "已批准" in r.json()["detail"]


def test_signer_role_separation_developer_cannot_sign(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    # 开发者、QA、发布员都不是独立签发员
    for name in ("devlin", "quinn", "rita"):
        r = sign_with_as(client, name, art, "SIG-1")
        assert r.status_code == 403, (name, r.text)
    # 独立签发员 sven 可以
    r = sign_with(client, art, "SIG-1")
    assert r.status_code == 201, r.text


def sign_with_as(client, name, artifact, identity_no):
    identities = get_identities(client)
    return client.post("/api/signing/sign", headers=auth(name), json={
        "artifact_id": artifact["id"],
        "identity_id": identities[identity_no]["id"],
        "actual_digest": artifact["content_digest"]})


def test_signing_rejects_when_digest_does_not_match_actual_file(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    # 手填/被换文件的摘要与端内实际摘要不一致 → 拒签
    r = sign_with(client, art, "SIG-1", digest="sim:deadbeefdeadbeef")
    assert r.status_code == 403 and "摘要" in r.json()["detail"]
    # 正确摘要才放行
    r = sign_with(client, art, "SIG-1")
    assert r.status_code == 201


def test_dual_sign_creates_two_independent_signatures(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    g1, g2 = dual_sign(client, art)
    assert g1["identity_no"] == "SIG-1" and g2["identity_no"] == "SIG-2"
    assert g1["digest_bound"] == art["content_digest"]
    assert g1["build_no_bound"] == build["build_no"]
    # 同身份重复签发被拒
    r = sign_with(client, art, "SIG-1")
    assert r.status_code == 400
    view = client.get("/api/signing/artifacts", headers=auth("ivy")).json()
    target = next(a for a in view if a["id"] == art["id"])
    assert target["signature_count"] == 2


def test_receipt_unknown_then_resolve_no_resign(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    g = sign_with(client, art, "SIG-1", receipt="receipt_unknown").json()
    assert g["receipt_state"] == "receipt_unknown"
    # 恢复后补登记回执，原签发记录保留
    r = client.post(f"/api/signing/signatures/{g['id']}/receipt-resolve",
                    headers=auth("sven"),
                    json={"state": "acknowledged", "note": "原操作查询恢复确认成功"})
    assert r.status_code == 200 and r.json()["receipt_state"] == "acknowledged"
    # 已定论不能再标未知
    r = client.post(f"/api/signing/signatures/{g['id']}/receipt-unknown",
                    headers=auth("sven"), json={"note": "x"})
    assert r.status_code == 400


def test_root_status_doc_only_by_root_and_has_validity(client):
    ids = get_identities(client)
    r = client.post("/api/signing/status-doc", headers=auth("ivy"), json={
        "identity_id": ids["SIG-2"]["id"], "valid_until": 5})
    assert r.status_code == 403
    r = client.post("/api/signing/status-doc", headers=auth("root"), json={
        "identity_id": ids["SIG-2"]["id"], "valid_until": 5,
        "state_attested": "trusted"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["kind"] == "status_doc" and doc["valid_until"] == 5
    assert doc["scope"]["offline_allowed"] is True and doc["root_signature"]


def test_trust_declaration_requires_online_challenge_and_device_scope(client):
    ids = get_identities(client)
    devices = get_devices(client)
    cl1, cl3 = devices["CL-1"], devices["CL-3"]
    # 离线设备不能办挑战
    r = client.post(f"/api/clients/{cl3['id']}/challenge", headers=auth("rita"))
    assert r.status_code == 403
    # 在线设备核本机挑战
    ch = client.post(f"/api/clients/{cl1['id']}/challenge",
                     headers=auth("rita")).json()
    r = client.post("/api/signing/trust-declaration", headers=auth("root"), json={
        "device_id": cl1["id"], "challenge_id": ch["id"],
        "identity_id": ids["SIG-2"]["id"], "state_attested": "trusted"})
    assert r.status_code == 201, r.text
    decl = r.json()
    assert decl["scope"]["type"] == "single-device"
    assert decl["scope"]["device_id"] == cl1["id"]
    # 挑战一次性，已消费
    r = client.post("/api/signing/trust-declaration", headers=auth("root"), json={
        "device_id": cl1["id"], "challenge_id": ch["id"],
        "identity_id": ids["SIG-2"]["id"]})
    assert r.status_code == 403 and "挑战" in r.json()["detail"]


def test_transition_protocol_selects_dual_signature(client):
    p = client.get("/api/signing/protocol", headers=auth("ivy")).json()
    assert p["selected"] == "dual-signature"
    assert p["legacy_grace_days"] == 7
    selected = next(o for o in p["options"] if o["selected"])
    assert selected["per_artifact_signing_ops"] == 2
    other = next(o for o in p["options"] if not o["selected"])
    assert other["per_artifact_signing_ops"] == 1
