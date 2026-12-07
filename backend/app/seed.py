"""基础种子数据：多角色账号、样例产品与三个支持配置。

仅在库为空时写入；演示场景（迟回、双开发构建等）由 scripts/demo.py 另建。
"""
from __future__ import annotations

from .db import Base, engine, SessionLocal, clock
from . import models as m
from .services.signing import root_status_doc_sig, day_start, day_end


def seed() -> None:
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        if db.query(m.User).count() > 0:
            return

        users = [
            m.User(name="alice", display_name="报告人 Alice（Acme 客户）", role="reporter", customer="Acme"),
            m.User(name="bob", display_name="报告人 Bob（Globex 客户）", role="reporter", customer="Globex"),
            m.User(name="devlin", display_name="开发者 Devlin", role="developer", customer=None),
            m.User(name="devra", display_name="开发者 Devra", role="developer", customer=None),
            m.User(name="quinn", display_name="QA Quinn", role="qa", customer=None),
            m.User(name="rita", display_name="发布员 Rita", role="release", customer=None),
            m.User(name="sam", display_name="客服 Sam", role="support", customer=None),
            # 制品签发与信任轮换新增角色
            m.User(name="ivy", display_name="签发主管 Ivy", role="signing_admin", customer=None),
            m.User(name="sven", display_name="独立签发员 Sven", role="signer", customer=None),
            m.User(name="root", display_name="独立根身份管理员 Root", role="root", customer=None),
        ]
        db.add_all(users)
        db.flush()

        product = m.Product(name="Aurora 报表平台", current_version="2.4.0")
        db.add(product)
        db.flush()

        configs = [
            m.ProductConfig(product_id=product.id, key="web-chrome",
                            name="Chrome / Windows 11",
                            description="桌面浏览器：Chrome 最新稳定版 + Windows 11"),
            m.ProductConfig(product_id=product.id, key="web-safari",
                            name="Safari / macOS 15",
                            description="桌面浏览器：Safari 18 + macOS 15 Sequoia"),
            m.ProductConfig(product_id=product.id, key="mobile-ios",
                            name="移动端 iOS Safari",
                            description="移动设备：iPhone 15 / iOS 18 Safari"),
        ]
        db.add_all(configs)
        db.flush()

        db.add(m.SupportConfigRevision(
            product_id=product.id, effective_from=0,
            config_keys=["web-chrome", "web-safari", "mobile-ios"],
            reason="初始支持配置集合（三配置必验）",
            changed_by=users[4].id,  # quinn
        ))

        # 三个独立环境槽（均空闲）
        db.add_all([
            m.EnvironmentSlot(name="SLOT-1"),
            m.EnvironmentSlot(name="SLOT-2"),
            m.EnvironmentSlot(name="SLOT-3"),
        ])
        db.flush()

        # --- 制品签发与信任轮换种子 -------------------------------------------
        by_name = {u.name: u for u in users}

        root = m.RootIdentity(
            root_no="ROOT-1", display_name="独立既有根身份（信任锚，只签信任/状态声明）",
            note="不参与制品签发；受信集合只接受它根签的声明", created_at=0)
        db.add(root)
        db.flush()

        # 旧身份：产品策略只允许再使用 7 日；新身份：长有效期的轮换目标
        legacy = m.SigningIdentity(
            identity_no="SIG-1", display_name="旧签发身份（客户已信任）",
            product_id=product.id, state="active",
            valid_from=day_start(0), valid_until=day_end(7),
            registered_by=by_name["ivy"].id, registered_at=0,
            note="过渡期第 7 日结束到期；双签期间继续签新包并被追踪退出")
        new_id = m.SigningIdentity(
            identity_no="SIG-2", display_name="新签发身份（客户尚未信任）",
            product_id=product.id, state="active",
            valid_from=day_start(0), valid_until=day_end(365),
            registered_by=by_name["ivy"].id, registered_at=0,
            note="客户从未信任过；需经根签信任声明进入各设备受信集合")
        db.add_all([legacy, new_id])
        db.flush()

        # 第 0 日根签的身份状态说明（SIG-1 可信，有效至第 1 日结束）
        status_doc = m.RootTrustStatement(
            stmt_no="RTS-1", root_id=root.id, kind="status_doc",
            target_identity_id=legacy.id, product_id=product.id,
            state_attested="trusted", valid_from=day_start(0),
            valid_until=day_end(1),
            scope={"type": "product", "product_id": product.id,
                   "audience": "all-clients", "offline_allowed": True},
            root_signature=root_status_doc_sig(
                root.root_no, legacy.identity_no, "trusted",
                day_start(0), day_end(1)),
            issued_by=by_name["root"].id, issued_at=0,
            note="第0日根签身份状态说明：有效期内准许离线验证，不承诺同步即时撤销")
        db.add(status_doc)
        db.flush()

        # 4 台模拟客户端：仅 CL-1/CL-2 能连管理端，CL-3/CL-4 第 3 日才恢复；
        # 四台初始都只信旧身份 SIG-1，并都持有第 0 日根签状态说明。
        devices = [
            m.ClientDevice(device_no="CL-1", name="现场客户端 1", customer="Acme",
                           online=True, created_at=0, note="第0日起可连管理端"),
            m.ClientDevice(device_no="CL-2", name="现场客户端 2", customer="Acme",
                           online=True, created_at=0, note="第0日起可连管理端"),
            m.ClientDevice(device_no="CL-3", name="离线客户端 3", customer="Globex",
                           online=False, created_at=0, note="第3日恢复连接"),
            m.ClientDevice(device_no="CL-4", name="离线客户端 4", customer="Globex",
                           online=False, created_at=0, note="第3日恢复连接"),
        ]
        db.add_all(devices)
        db.flush()
        for dev in devices:
            db.add(m.ClientTrustEntry(
                device_id=dev.id, identity_id=legacy.id, state="trusted",
                source_rts_id=None, effective_at=0,
                note="出厂既有信任：仅旧身份 SIG-1"))
            db.add(m.ClientStatusDocHold(
                device_id=dev.id, rts_id=status_doc.id, obtained_at=0))

        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed()
    print("seed done")
