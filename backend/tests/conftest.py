import os
import tempfile

# 必须在导入应用前设置：隔离数据库 + 关闭后台节拍（测试用手动 tick 确定性驱动）
_tmp = tempfile.mkdtemp(prefix="defect-platform-")
os.environ["APP_DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ["APP_DISABLE_WORKER"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine, SessionLocal, clock  # noqa: E402
from app.seed import seed  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed()
    clock.reset()
    with TestClient(app) as c:
        yield c


def auth(name: str) -> dict:
    return {"X-User-Name": name}


# 样例三配置
CONFIGS = ["web-chrome", "web-safari", "mobile-ios"]


def make_defect(client, versions=("2.3.0", "2.4.0"), title="导出报表在移动端崩溃"):
    r = client.post("/api/defects", headers=auth("alice"), json={
        "product_id": 1, "title": title,
        "affected_versions": list(versions),
        "config": "iOS 18 Safari",
        "repro_steps": "1. 打开报表\n2. 点击导出 PDF",
        "expected_result": "正常下载 PDF",
        "actual_result": "页面白屏崩溃",
    })
    assert r.status_code == 201, r.text
    return r.json()


def passing_edition(inputs: dict[str, str]) -> dict:
    """三个配置都产出与预期一致的虚构代码行为。"""
    return {k: {v: v + "::OK"} for k, v in inputs.items()}


def make_test_inputs() -> dict[str, str]:
    return {k: f"export-input@{k}" for k in CONFIGS}


def make_test_cases(client, inputs, expected_suffix="::OK"):
    for k, v in inputs.items():
        r = client.post("/api/test-cases", headers=auth("quinn"), json={
            "defect_id": 1, "title": f"验收 {k}", "config_key": k,
            "test_input": v, "expected_output": v + expected_suffix,
        })
        assert r.status_code == 201, r.text


def make_build(client, edition, by="devlin", defect_id=1):
    r = client.post("/api/changes", headers=auth(by), json={
        "defect_id": defect_id, "description": "修复导出渲染的空指针"})
    assert r.status_code == 201, r.text
    change_id = r.json()["id"]
    r = client.post("/api/builds", headers=auth(by), json={
        "change_id": change_id,
        "code_edition": edition,
        "config_summary": {k: "renderer=1.8.2" for k in CONFIGS},
    })
    assert r.status_code == 201, r.text
    return r.json()


def tick(client, minutes):
    r = client.post("/api/clock/tick", headers=auth("quinn"),
                    json={"minutes": minutes})
    assert r.status_code == 200, r.text
    return r.json()


def clock_now(client):
    return client.get("/api/clock", headers=auth("quinn")).json()["sim_minute"]


def goto_minute(client, target):
    """确定性地把模拟时钟推进到指定分钟（只进不退），与 QA 耗时解耦。"""
    cur = clock_now(client)
    assert target >= cur, f"时钟只能前进：当前 {cur}，目标 {target}"
    while cur < target:
        step = min(200, target - cur)
        tick(client, step)
        cur = clock_now(client)
    return cur


# --- 制品签发与信任轮换装配助手 -----------------------------------------------

def make_approved_build(client, *, by="devlin", versions=("2.4.0",)):
    """缺陷 → 用例 → 全通过运行 → 发布员批准，返回已批准构建视图。"""
    make_defect(client, versions=versions)
    client.post("/api/defects/1/repro", headers=auth("quinn"),
                json={"verdict": "reproduced", "note": "稳定复现"})
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs), by=by)
    client.post("/api/runs", headers=auth("quinn"), json={"build_id": build["id"]})
    tick(client, 18)
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"note": "全配置同构建通过"})
    assert r.status_code == 200, r.text
    return build


def make_artifact(client, build, content="AURORA-PKG::payload-v2.4.0",
                  content_ref="aurora-2.4.0.pkg"):
    r = client.post("/api/signing/artifacts", headers=auth("rita"), json={
        "build_id": build["id"], "content_ref": content_ref, "content": content})
    assert r.status_code == 201, r.text
    return r.json()


def get_identities(client):
    rows = client.get("/api/signing/identities", headers=auth("ivy")).json()
    return {x["identity_no"]: x for x in rows}


def get_devices(client):
    rows = client.get("/api/clients", headers=auth("rita")).json()
    return {x["device_no"]: x for x in rows}


def sign_with(client, artifact, identity_no, *, digest=None, receipt="acknowledged"):
    identities = get_identities(client)
    return client.post("/api/signing/sign", headers=auth("sven"), json={
        "artifact_id": artifact["id"],
        "identity_id": identities[identity_no]["id"],
        "actual_digest": digest if digest is not None else artifact["content_digest"],
        "simulate_receipt": receipt,
    })


def dual_sign(client, artifact):
    r1 = sign_with(client, artifact, "SIG-1")
    r2 = sign_with(client, artifact, "SIG-2")
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    return r1.json(), r2.json()


def import_to(client, device_no, artifact, **extra):
    devices = get_devices(client)
    body = {"device_id": devices[device_no]["id"],
            "artifact_id": artifact["id"], "method": "offline_file", **extra}
    r = client.post("/api/clients/import", headers=auth("rita"), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def verify(client, device_no, artifact, **extra):
    devices = get_devices(client)
    return client.post("/api/clients/verify-install", headers=auth("rita"), json={
        "device_id": devices[device_no]["id"],
        "artifact_id": artifact["id"], **extra})
