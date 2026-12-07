"""客户端信任轮换：离线导入、双签验证、内容被换、另构建签名、根声明范围、
回执未知、旧身份到期/撤销、重复回告、离线过期待验证、受信集合只能在线变更。"""
from app.services.signing import day_start, day_end
from .conftest import (
    auth, tick, goto_minute, make_approved_build, make_artifact, get_identities,
    get_devices, sign_with, dual_sign, import_to, verify,
)


def trust_identity(client, device_no, identity_no="SIG-2", state="trusted"):
    devices = get_devices(client)
    ids = get_identities(client)
    ch = client.post(f"/api/clients/{devices[device_no]['id']}/challenge",
                     headers=auth("rita")).json()
    decl = client.post("/api/signing/trust-declaration", headers=auth("root"), json={
        "device_id": devices[device_no]["id"], "challenge_id": ch["id"],
        "identity_id": ids[identity_no]["id"], "state_attested": state}).json()
    return client.post(f"/api/clients/{devices[device_no]['id']}/apply-trust",
                       headers=auth("rita"), json={"rts_id": decl["id"]})


def issue_and_obtain_status_doc(client, device_no, identity_no="SIG-1",
                                state="trusted", valid_until_day=20):
    devices = get_devices(client)
    ids = get_identities(client)
    doc = client.post("/api/signing/status-doc", headers=auth("root"), json={
        "identity_id": ids[identity_no]["id"],
        "valid_until": day_end(valid_until_day),
        "state_attested": state}).json()
    return client.post(f"/api/clients/{devices[device_no]['id']}/status-doc",
                       headers=auth("rita"), json={"rts_id": doc["id"]})


def test_seed_four_devices_trust_only_legacy_and_hold_day0_status_doc(client):
    devices = get_devices(client)
    assert set(devices) == {"CL-1", "CL-2", "CL-3", "CL-4"}
    for no, d in devices.items():
        trust = {t["identity_no"]: t["state"] for t in d["trust_entries"]}
        assert trust == {"SIG-1": "trusted"}, no
        assert len(d["status_docs"]) == 1 and d["status_docs"][0]["in_validity"] is True
    assert devices["CL-1"]["online"] is True and devices["CL-3"]["online"] is False


def test_day0_dual_signed_artifact_installs_on_all_four_via_legacy_trust(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    dual_sign(client, art)  # 两次独立制品签发
    for no in ("CL-1", "CL-2", "CL-3", "CL-4"):
        import_to(client, no, art)  # 管理员当天把同一文件人工导入四台
        r = verify(client, no, art)
        assert r.status_code == 201, r.text
        rep = r.json()
        assert rep["decision"] == "accepted" and rep["installed"] is True
        assert rep["installed_build_no"] == build["build_no"]
        assert rep["installed_digest"] == art["content_digest"]


def test_tampered_content_is_rejected_on_digest_mismatch(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    dual_sign(client, art)
    import_to(client, "CL-1", art, tamper_content="AURORA-PKG::payload-TAMPERED")
    rep = verify(client, "CL-1", art).json()
    assert rep["decision"] == "rejected" and rep["installed"] is False
    assert rep["basis"]["content_swapped"] is True
    assert "摘要" in rep["reason"]


def test_signature_from_another_build_is_rejected(client):
    b1 = make_approved_build(client)
    a1 = make_artifact(client, b1, content="PKG-BUILD-ONE")
    b2 = make_approved_build(client)
    a2 = make_artifact(client, b2, content="PKG-BUILD-TWO")
    # a1 用可信旧身份签名；a2 只用设备尚不信任的新身份签名
    g1 = sign_with(client, a1, "SIG-1").json()
    sign_with(client, a2, "SIG-2")
    import_to(client, "CL-1", a2)
    # 把 a1（另构建）的签名当作包内附带签名参与核验
    rep = verify(client, "CL-1", a2, foreign_signature_id=g1["id"]).json()
    assert rep["decision"] == "rejected"
    assert "另构建" in rep["reason"]
    # 实际文件、合格签名、受信集合、已安装构建未能对应 → 不安装
    assert rep["installed_build_no"] is None


def test_root_statement_wrong_device_scope_is_rejected(client):
    devices = get_devices(client)
    ids = get_identities(client)
    ch = client.post(f"/api/clients/{devices['CL-1']['id']}/challenge",
                     headers=auth("rita")).json()
    decl = client.post("/api/signing/trust-declaration", headers=auth("root"), json={
        "device_id": devices["CL-1"]["id"], "challenge_id": ch["id"],
        "identity_id": ids["SIG-2"]["id"]}).json()
    # 声明绑定 CL-1，不能用于 CL-2
    r = client.post(f"/api/clients/{devices['CL-2']['id']}/apply-trust",
                    headers=auth("rita"), json={"rts_id": decl["id"]})
    assert r.status_code == 403 and "接收范围" in r.json()["detail"]
    # CL-1 自身可用
    r = client.post(f"/api/clients/{devices['CL-1']['id']}/apply-trust",
                    headers=auth("rita"), json={"rts_id": decl["id"]})
    assert r.status_code == 201 and r.json()["state"] == "trusted"


def test_receipt_unknown_keeps_pending_then_accepts_after_resolve(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    g = sign_with(client, art, "SIG-1", receipt="receipt_unknown").json()
    import_to(client, "CL-1", art)
    rep = verify(client, "CL-1", art).json()
    assert rep["decision"] == "pending_verification" and rep["installed"] is False
    assert "回执未知" in rep["reason"]
    # 原操作查询恢复后补登记，不重发
    client.post(f"/api/signing/signatures/{g['id']}/receipt-resolve",
                headers=auth("sven"),
                json={"state": "acknowledged", "note": "原操作查询恢复确认成功"})
    rep = verify(client, "CL-1", art).json()
    assert rep["decision"] == "accepted"


def test_legacy_identity_expires_after_day7_blocks_new_install(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    sign_with(client, art, "SIG-1")
    # 先取一份覆盖到第 20 日的状态说明，隔离“状态说明有效期”变量，专测身份到期
    issue_and_obtain_status_doc(client, "CL-1", "SIG-1", valid_until_day=20)
    import_to(client, "CL-1", art)
    goto_minute(client, day_start(8))  # 越过旧身份第 7 日结束宽限
    rep = verify(client, "CL-1", art).json()
    assert rep["decision"] == "rejected" and rep["installed"] is False
    assert "到期" in rep["reason"]


def test_duplicate_install_report_is_marked_and_linked(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    dual_sign(client, art)
    import_to(client, "CL-1", art)
    first = verify(client, "CL-1", art).json()
    second = verify(client, "CL-1", art).json()
    assert first["report_state"] == "first"
    assert second["report_state"] == "duplicate"
    assert second["duplicate_of_id"] == first["id"]
    assert second["installed_build_no"] == build["build_no"]


def test_offline_status_doc_expiry_waits_then_day3_online_resumes(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    sign_with(client, art, "SIG-1")
    import_to(client, "CL-3", art)  # 第0日离线人工导入
    goto_minute(client, day_start(2))  # 越过种子状态说明有效期（至第1日结束）
    rep = verify(client, "CL-3", art).json()
    assert rep["decision"] == "pending_verification"
    assert "离线" in rep["reason"] and "状态说明" in rep["reason"]
    # 第 3 日恢复：签发新的当前状态说明并在线取得
    goto_minute(client, day_start(3))
    client.post(f"/api/clients/{get_devices(client)['CL-3']['id']}/online",
                headers=auth("rita"), json={"online": True})
    issue_and_obtain_status_doc(client, "CL-3", "SIG-1", valid_until_day=7)
    rep = verify(client, "CL-3", art).json()
    assert rep["decision"] == "accepted"


def test_revoked_identity_blocks_new_install_but_keeps_history(client):
    b1 = make_approved_build(client)
    a1 = make_artifact(client, b1, content="PKG-ONE")
    sign_with(client, a1, "SIG-1")
    import_to(client, "CL-1", a1)
    first = verify(client, "CL-1", a1).json()
    assert first["decision"] == "accepted"

    b2 = make_approved_build(client)
    a2 = make_artifact(client, b2, content="PKG-TWO")
    sign_with(client, a2, "SIG-1")  # 撤销前已完成签发
    ids = get_identities(client)
    client.post(f"/api/signing/identities/{ids['SIG-1']['id']}/revoke",
                headers=auth("ivy"), json={"reason": "旧身份轮换退出"})
    import_to(client, "CL-1", a2)
    rep = verify(client, "CL-1", a2).json()
    assert rep["decision"] == "rejected" and "撤销" in rep["reason"]
    # 历史安装保留当时依据
    reports = client.get("/api/clients/reports", headers=auth("rita")).json()
    history = next(r for r in reports if r["id"] == first["id"])
    assert history["decision"] == "accepted"


def test_status_doc_attesting_revoked_blocks_even_if_locally_trusted(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    sign_with(client, art, "SIG-1")
    # 根签一份载明 SIG-1 已撤销的当前状态说明，设备在线取得
    issue_and_obtain_status_doc(client, "CL-1", "SIG-1",
                                state="revoked", valid_until_day=10)
    import_to(client, "CL-1", art)
    rep = verify(client, "CL-1", art).json()
    assert rep["decision"] == "rejected"
    assert "撤销" in rep["reason"]


def test_trust_only_changes_online_via_root_declaration_not_package(client):
    devices = get_devices(client)
    before = {t["identity_no"] for t in devices["CL-1"]["trust_entries"]}
    build = make_approved_build(client)
    art = make_artifact(client, build)
    dual_sign(client, art)
    # 离线文件导入不改变受信集合
    import_to(client, "CL-1", art)
    after = {t["identity_no"] for t in
             get_devices(client)["CL-1"]["trust_entries"]}
    assert before == after == {"SIG-1"}

    # 新身份单签制品：未取得信任前在线设备直接拒（本机不信任）
    b2 = make_approved_build(client)
    a2 = make_artifact(client, b2, content="PKG-NEWID")
    sign_with(client, a2, "SIG-2")
    import_to(client, "CL-1", a2)
    rep = verify(client, "CL-1", a2).json()
    assert rep["decision"] == "rejected" and "不信任" in rep["reason"]

    # 经本机挑战 + 根声明更新信任后，新身份单签即可装
    r = trust_identity(client, "CL-1", "SIG-2")
    assert r.status_code == 201, r.text
    rep = verify(client, "CL-1", a2).json()
    assert rep["decision"] == "accepted"

    # 离线设备不能改信任，也不能借这台的声明
    r = client.post(f"/api/clients/{devices['CL-3']['id']}/apply-trust",
                    headers=auth("rita"), json={"rts_id": 9999})
    assert r.status_code in (403, 404)


def test_offline_device_cannot_obtain_trust_and_must_wait(client):
    build = make_approved_build(client)
    art = make_artifact(client, build)
    sign_with(client, art, "SIG-2")  # 只有新身份签名
    import_to(client, "CL-3", art)   # 离线设备
    rep = verify(client, "CL-3", art).json()
    # 本机无 SIG-2 信任且离线无法办理 → 保持待验证，不关闭校验
    assert rep["decision"] == "pending_verification"
    assert rep["installed"] is False
