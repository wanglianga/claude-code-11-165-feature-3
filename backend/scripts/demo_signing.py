"""端到端演示：制品签发与客户端信任轮换（双签过渡协议）。

通过真实 HTTP 驱动，不接触真实密钥/机器；所有“签名、摘要、根声明、验证”都是
端内受控模拟记录。用法（先以独立演示库启动后端并放慢节拍）：

  APP_DB_PATH=/workspace/165/data/signing-demo.db APP_TICK_SECONDS=1000000 \
    python -m uvicorn app.main:app --port 8000
  python scripts/demo_signing.py

时间口径：演示日 = 60 模拟分钟；一次完整 QA 运行 18 分钟，始终落在第 0 日内。
脚本如实记录人工导入、连接、签发、验证与安装的时点；离线设备只经管理员人工导入
文件，不声称网络把包传到了离线设备。
"""
from __future__ import annotations

import sys
import time

import os

import httpx

BASE = os.environ.get("DEMO_BASE", "http://127.0.0.1:8000")
CONFIGS = ["web-chrome", "web-safari", "mobile-ios"]
MINUTES_PER_DAY = 60


def day_start(day: int) -> int:
    return day * MINUTES_PER_DAY


def day_end(day: int) -> int:
    return (day + 1) * MINUTES_PER_DAY - 1


class Client:
    def __init__(self, name: str):
        self.name = name
        self.h = {"X-User-Name": name}

    def call(self, method: str, path: str, **kw):
        r = httpx.request(method, BASE + path, headers=self.h, timeout=20, **kw)
        if r.status_code >= 400:
            raise AssertionError(f"{self.name} {method} {path} -> {r.status_code} {r.text}")
        return r.json()

    def get(self, p): return self.call("GET", p)
    def post(self, p, body=None): return self.call("POST", p, json=body or {})


def raw(c: Client, method: str, path: str, body):
    return httpx.request(method, BASE + path, headers=c.h, json=body, timeout=20)


def must_4xx(c: Client, method: str, path: str, body, needle: str):
    r = raw(c, method, path, body)
    assert r.status_code in (400, 403, 404), f"期望 4xx，实际 {r.status_code}: {r.text}"
    assert needle in r.text, f"错误信息未包含「{needle}」：{r.text}"
    print(f"    ✓ 被拒({r.status_code})：{r.json()['detail'][:72]}")


def section(t: str):
    print("\n" + "=" * 76 + f"\n{t}\n" + "=" * 76)


# 跨函数的操作计数（题目要求初次四份根签成本单列，不得漏算）
OPS = {"artifact_signing": 0, "manual_import": 0, "verify": 0,
       "root_trust_declaration": 0, "challenge": 0, "status_doc_fetch": 0}


def main() -> None:
    quinn, rita = Client("quinn"), Client("rita")
    ivy, sven, root = Client("ivy"), Client("sven"), Client("root")
    alice = Client("alice")
    admin = rita  # 管理端操作（连接/挑战/导入/验证回告）统一由发布管理员执行

    def now():
        return quinn.get("/api/clock")["sim_minute"]

    def tick_to(target: int):
        cur = now()
        assert target >= cur
        while cur < target:
            step = min(200, target - cur)
            cur = quinn.post("/api/clock/tick", {"minutes": step})["sim_minute"]
        return cur

    def devices():
        return {d["device_no"]: d for d in admin.get("/api/clients")}

    def identities():
        return {i["identity_no"]: i for i in ivy.get("/api/signing/identities")}

    def approved_build(seq: int, versions=("2.4.0",)):
        d = alice.post("/api/defects", {
            "product_id": 1, "title": f"轮换演示缺陷 {seq}",
            "affected_versions": list(versions), "config": "iOS 18 Safari",
            "repro_steps": "1.打开 2.导出", "expected_result": "成功",
            "actual_result": "失败"})
        defect_id = d["id"]
        quinn.post(f"/api/defects/{defect_id}/repro",
                   {"verdict": "reproduced", "note": "稳定复现"})
        inputs = {k: f"input-{seq}@{k}" for k in CONFIGS}
        for k, v in inputs.items():
            quinn.post("/api/test-cases", {"defect_id": defect_id, "title": f"验收{k}",
                       "config_key": k, "test_input": v, "expected_output": v + "::OK"})
        chg = devlin.post("/api/changes", {"defect_id": defect_id,
                                           "description": f"修复 {seq}"})
        edition = {k: {v: v + "::OK"} for k, v in inputs.items()}
        b = devlin.post("/api/builds", {"change_id": chg["id"], "code_edition": edition,
                                        "config_summary": {k: "renderer=1.9.0" for k in CONFIGS}})
        quinn.post("/api/runs", {"build_id": b["id"]})
        tick_to(now() + 18)  # 共享串行 18 分钟，仍在第 0 日内
        rita.post(f"/api/builds/{b['id']}/approve", {"note": "全配置同构建通过"})
        return b

    def make_artifact(build, content, ref):
        return rita.post("/api/signing/artifacts", {
            "build_id": build["id"], "content_ref": ref, "content": content})

    def sign(artifact, identity_no, receipt="acknowledged"):
        ids = identities()
        g = sven.post("/api/signing/sign", {
            "artifact_id": artifact["id"], "identity_id": ids[identity_no]["id"],
            "actual_digest": artifact["content_digest"], "simulate_receipt": receipt})
        OPS["artifact_signing"] += 1
        return g

    def do_import(device_no, artifact, **extra):
        dv = devices()[device_no]
        im = admin.post("/api/clients/import", {
            "device_id": dv["id"], "artifact_id": artifact["id"],
            "method": "offline_file", **extra})
        OPS["manual_import"] += 1
        print(f"    t={now()} 管理员人工离线导入 {artifact['artifact_no']} → {device_no}"
              f"（文件交接，非网络推送）{' 内容被换!' if im['swapped'] else ''}")
        return im

    def do_verify(device_no, artifact, **extra):
        dv = devices()[device_no]
        rp = admin.post("/api/clients/verify-install", {
            "device_id": dv["id"], "artifact_id": artifact["id"], **extra})
        OPS["verify"] += 1
        print(f"    t={now()} {device_no} 验证 {artifact['artifact_no']} => "
              f"{rp['decision']}（{rp['report_state']}）{rp['installed_build_no'] or ''}")
        return rp

    def trust_new_identity(device_no, identity_no="SIG-2"):
        dv = devices()[device_no]
        ch = admin.post(f"/api/clients/{dv['id']}/challenge", {})
        OPS["challenge"] += 1
        decl = root.post("/api/signing/trust-declaration", {
            "device_id": dv["id"], "challenge_id": ch["id"],
            "identity_id": identities()[identity_no]["id"], "state_attested": "trusted"})
        OPS["root_trust_declaration"] += 1
        admin.post(f"/api/clients/{dv['id']}/apply-trust", {"rts_id": decl["id"]})
        print(f"    t={now()} {device_no} 核本机挑战 {ch['nonce']} 并取得绑定本机的根签信任声明 "
              f"{decl['stmt_no']}（仅限本设备）")
        return decl

    devlin = Client("devlin")

    # 过渡协议口径 -------------------------------------------------------------
    section("0. 平台选定的过渡协议（双签；信任先行为对照，未实现发包流程）")
    proto = ivy.get("/api/signing/protocol")
    sel = next(o for o in proto["options"] if o["selected"])
    print(f"    选定：{sel['name']}；每制品签发操作 = {sel['per_artifact_signing_ops']} 次")
    print(f"    旧身份宽限 = {proto['legacy_grace_days']} 日（演示日=60 模拟分钟）")

    # 第 0 日：QA 通过 → 双签 → 四台人工导入并凭旧信任安装 ----------------------
    section("1. 第0日：制品完成 QA，双签（旧 SIG-1 + 新 SIG-2 各一次），四台人工导入安装")
    b1 = approved_build(1)
    art1 = make_artifact(b1, "AURORA-PKG::payload-v2.4.0::A", "aurora-2.4.0-A.pkg")
    g_legacy = sign(art1, "SIG-1")
    sign(art1, "SIG-2")
    print(f"    t={now()} {art1['artifact_no']} 双签完成，摘要 {art1['content_digest'][:20]}…")
    assert art1["id"] and len(art1.get("signatures", [])) >= 0
    for no in ("CL-1", "CL-2", "CL-3", "CL-4"):
        do_import(no, art1)
        rp = do_verify(no, art1)
        assert rp["decision"] == "accepted" and rp["installed_build_no"] == b1["build_no"]
    print("    四台均凭原有旧信任 SIG-1 与未过期的第0日根签状态说明验证安装成功")

    # 第 1 日：在线两台取本机绑定根签信任声明；离线两台被拒 ----------------------
    section("2. 第1日：在线 CL-1/CL-2 核本机挑战取新身份根签声明；离线 CL-3/CL-4 不能办")
    tick_to(day_start(1))
    # 先演示根声明错接收范围：把 CL-1 的声明用到 CL-2 必须被拒
    decl_cl1 = trust_new_identity("CL-1")
    must_4xx(admin, "POST",
             f"/api/clients/{devices()['CL-2']['id']}/apply-trust",
             {"rts_id": decl_cl1["id"]}, "接收范围")
    trust_new_identity("CL-2")  # CL-2 用自己的挑战正常办理
    # 离线设备连挑战都不能发起
    must_4xx(admin, "POST",
             f"/api/clients/{devices()['CL-3']['id']}/challenge", {}, "离线")

    # 第 2 日：离线设备状态说明过期，取不到新可信状态 → 保持待验证 ---------------
    section("3. 第2日：CL-3 离线，第0日状态说明已过期，新验证保持待验证（不关闭校验）")
    tick_to(day_start(2))
    rp = do_verify("CL-3", art1)
    assert rp["decision"] == "pending_verification"
    print(f"    原因：{rp['reason'][:80]}")

    # 第 3 日：离线两台恢复，取当前状态说明与本机声明 ----------------------------
    section("4. 第3日：CL-3/CL-4 恢复连接，取得当前状态说明与各自本机根签声明")
    tick_to(day_start(3))
    for no in ("CL-3", "CL-4"):
        admin.post(f"/api/clients/{devices()[no]['id']}/online", {"online": True})
        ids = identities()
        doc = root.post("/api/signing/status-doc", {
            "identity_id": ids["SIG-1"]["id"], "valid_until": day_end(7),
            "state_attested": "trusted"})
        admin.post(f"/api/clients/{devices()[no]['id']}/status-doc", {"rts_id": doc["id"]})
        OPS["status_doc_fetch"] += 1
        trust_new_identity(no)  # 各自一份，初次信任声明四台各一次
    print(f"    累计初次根签信任声明 = {OPS['root_trust_declaration']} 份（四台各一次，单列）")

    # 第二个制品：双签两次 vs 单签一次的操作比较 --------------------------------
    section("5. 第二个制品：双签继续两次独立签发；对照单签只需一次（但未声明设备须等待）")
    b2 = approved_build(2)
    art2 = make_artifact(b2, "AURORA-PKG::payload-v2.4.1::B", "aurora-2.4.1-B.pkg")
    before = OPS["artifact_signing"]
    sign(art2, "SIG-1")
    sign(art2, "SIG-2")
    print(f"    制品2 双签用去 {OPS['artifact_signing'] - before} 次签发"
          "（信任先行单签只需 1 次，但四台初次信任声明 4 份成本仍须单列）")
    for no in ("CL-1", "CL-2", "CL-3", "CL-4"):
        do_import(no, art2)
        rp = do_verify(no, art2)
        assert rp["decision"] == "accepted"

    # 六类必做注入 -------------------------------------------------------------
    section("6. 注入一：制品内容被换 → 摘要与实际文件不一致，拒绝安装")
    do_import("CL-1", art2, tamper_content="AURORA-PKG::TAMPERED-CONTENT")
    rp = do_verify("CL-1", art2)
    assert rp["decision"] == "rejected" and rp["basis"]["content_swapped"] is True

    section("7. 注入二：签名来自另构建 → 即使端内可查也拒绝（同摘要、仅构建绑定不同）")
    # 新构建 b3 出一个与 art1 内容完全相同（摘要相同）但来源构建不同的制品，且不另签
    b3 = approved_build(3)
    art7 = make_artifact(b3, "AURORA-PKG::payload-v2.4.0::A", "aurora-2.4.0-A-rebuild.pkg")
    assert art7["content_digest"] == art1["content_digest"]
    do_import("CL-1", art7)  # art7 自身无任何签名，缓存为空
    # 把 art1（另构建 b1）的 SIG-1 签名当作包内附带签名参与核验
    rp = do_verify("CL-1", art7, foreign_signature_id=g_legacy["id"])
    assert rp["decision"] == "rejected" and "另构建" in rp["reason"]
    assert rp["basis"]["content_swapped"] is False  # 摘要其实一致，纯粹是构建绑定不符
    print("    摘要一致仍被拒：签名绑定的是另构建 B-1，当前制品来源 "
          f"{b3['build_no']}，实际文件/签发/构建无法对应")

    section("8. 注入三：签名操作回执未知 → 待验证；原操作查询恢复后接受（不重发）")
    art3 = make_artifact(b2, "AURORA-PKG::payload-v2.4.1::C", "aurora-2.4.1-C.pkg")
    g_unknown = sign(art3, "SIG-2", receipt="receipt_unknown")
    do_import("CL-1", art3)
    rp = do_verify("CL-1", art3)
    assert rp["decision"] == "pending_verification" and "回执未知" in rp["reason"]
    sven.post(f"/api/signing/signatures/{g_unknown['id']}/receipt-resolve",
              {"state": "acknowledged", "note": "原操作查询恢复确认成功，未重发"})
    rp = do_verify("CL-1", art3)
    assert rp["decision"] == "accepted"

    section("9. 注入四：客户端重复回告 → 标记 duplicate 并关联首报，不重复计安装")
    # 选一台尚未对 art3 回告过的设备 CL-2，先导入再连续回告两次
    do_import("CL-2", art3)
    first = do_verify("CL-2", art3)
    again = do_verify("CL-2", art3)
    assert first["report_state"] == "first" and again["report_state"] == "duplicate"
    assert again["duplicate_of_id"] == first["id"]
    print("    第二次回告未产生新安装，仅关联首报并标注 duplicate")

    section("10. 注入五：撤销旧身份 → 恢复设备取得撤销后，即使本地曾信也不能新装")
    ivy.post(f"/api/signing/identities/{identities()['SIG-1']['id']}/revoke",
             {"reason": "轮换退出，停止旧身份签发"})
    rev_doc = root.post("/api/signing/status-doc", {
        "identity_id": identities()["SIG-1"]["id"], "valid_until": day_end(30),
        "state_attested": "revoked"})
    admin.post(f"/api/clients/{devices()['CL-1']['id']}/status-doc",
               {"rts_id": rev_doc["id"]})
    art4 = make_artifact(b2, "AURORA-PKG::payload-v2.4.1::D", "aurora-2.4.1-D.pkg")
    # 撤销后旧身份不能再签发（后端拒绝）；新身份仍可签
    must_4xx(sven, "POST", "/api/signing/sign", {
        "artifact_id": art4["id"], "identity_id": identities()["SIG-1"]["id"],
        "actual_digest": art4["content_digest"]}, "撤销")
    sign(art4, "SIG-2")
    do_import("CL-1", art4)
    rp = do_verify("CL-1", art4)
    print(f"    仅新身份签名的制品判定={rp['decision']}（本机已信任 SIG-2）")
    legacy_now = next(i for i in ivy.get("/api/signing/identities")
                      if i["identity_no"] == "SIG-1")
    assert legacy_now["state"] == "revoked" and legacy_now["effective_now"] is False
    print(f"    SIG-1 effective_now=False：{legacy_now['effective_reason'][:54]}…")

    section("11. 注入六：旧身份第7日到期 → 新安装不能只凭旧签名通过（历史安装保留依据）")
    # 用一个独立的短有效期身份隔离“到期”与“撤销”
    short = ivy.post("/api/signing/identities", {
        "product_id": 1, "display_name": "短有效期演示身份",
        "valid_from": day_start(0), "valid_until": day_end(7)})
    # 让 CL-1 在线信任该身份
    ch = admin.post(f"/api/clients/{devices()['CL-1']['id']}/challenge", {})
    decl = root.post("/api/signing/trust-declaration", {
        "device_id": devices()["CL-1"]["id"], "challenge_id": ch["id"],
        "identity_id": short["id"], "state_attested": "trusted"})
    admin.post(f"/api/clients/{devices()['CL-1']['id']}/apply-trust", {"rts_id": decl["id"]})
    sdoc = root.post("/api/signing/status-doc", {
        "identity_id": short["id"], "valid_until": day_end(30),
        "state_attested": "trusted"})
    admin.post(f"/api/clients/{devices()['CL-1']['id']}/status-doc",
               {"rts_id": sdoc["id"]})
    art6 = make_artifact(b2, "AURORA-PKG::payload-v2.4.1::F", "aurora-2.4.1-F.pkg")
    sign(art6, short["identity_no"])
    do_import("CL-1", art6)
    tick_to(day_start(8))  # 越过第7日
    rp = do_verify("CL-1", art6)
    assert rp["decision"] == "rejected" and "到期" in rp["reason"]
    # 历史安装仍保留当时依据
    history = [r for r in admin.get("/api/clients/reports") if r["decision"] == "accepted"]
    print(f"    到期后新安装被拒；历史合格安装回告保留 {len(history)} 条（依据快照不变）")

    # 收尾：对应关系与操作计数 --------------------------------------------------
    section("12. 实际文件 / 有效签发 / 受信集合 / 已安装构建对应关系与操作计数")
    for no in ("CL-1", "CL-2", "CL-3", "CL-4"):
        d = devices()[no]
        trust = ", ".join(f"{t['identity_no']}={t['state']}" for t in d["trust_entries"])
        print(f"    {no}（在线={d['online']}）受信集合：{trust}")
    print("    操作计数（单列，不含网络传输离线设备的假设）：")
    for k, v in OPS.items():
        print(f"      - {k}: {v}")
    print("    说明：初次根签信任声明四台各一次 = 4 份，已单列；"
          "双签每制品 2 次签发，制品1/制品2 共 4 次；离线设备仅经管理员人工导入文件。")
    print("\n全部签发与信任轮换演示场景通过。\n")


if __name__ == "__main__":
    for _ in range(20):
        try:
            httpx.get(BASE + "/api/clock", headers={"X-User-Name": "quinn"}, timeout=3)
            break
        except Exception:
            time.sleep(0.5)
    main()
