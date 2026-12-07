import { useState } from "react";
import {
  api, SigningIdentity, ReleaseArtifact, RootStatement, ClientDevice,
} from "../api";
import { PlatformData } from "../store";
import { Badge, Card, Field, Row } from "../ui";

type Ctx = { data: PlatformData; refresh: () => Promise<void>; notify: (m: string) => void };

async function act(ctx: Ctx, fn: () => Promise<unknown>, ok?: string) {
  try {
    await fn();
    if (ok) ctx.notify(ok);
    await ctx.refresh();
  } catch (e) {
    alert((e as Error).message);
  }
}

// ============================ 签发与核签页 ====================================

export function SigningPage({ ctx }: { ctx: Ctx }) {
  const { data } = ctx;
  const me = data.me;
  return (
    <div className="grid two">
      <Card title="过渡协议（平台选定：双签；信任先行为对照，未实现发包流程）">
        <p className="small">
          选定：<strong>{data.signingProtocol.options.find((o) => o.selected)?.name}</strong>
          ，旧身份宽限 <strong>{data.signingProtocol.legacy_grace_days}</strong> 日
          （演示日 = 60 模拟分钟）。
        </p>
        <table>
          <thead><tr><th>方案</th><th>每制品签发</th><th>取舍</th></tr></thead>
          <tbody>
            {data.signingProtocol.options.map((o) => (
              <tr key={o.key}>
                <td>{o.name}{o.selected && <Badge value="已选" />}</td>
                <td className="mono">{o.per_artifact_signing_ops} 次</td>
                <td className="small">{o.rule}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="small muted">
          {data.signingProtocol.constraints.map((c, i) => <li key={i}>{c}</li>)}
        </ul>
      </Card>

      {me.role === "signing_admin" && <IdentityRegisterCard ctx={ctx} />}

      <Card title="签发身份（主管登记期间/撤销；到期按有效期推导）">
        <table>
          <thead><tr><th>身份</th><th>名称</th><th>有效期(模拟分)</th><th>状态</th><th>当前有效</th></tr></thead>
          <tbody>
            {data.identities.map((it) => (
              <tr key={it.id}>
                <td className="mono">{it.identity_no}</td>
                <td className="small">{it.display_name}</td>
                <td className="mono small">{it.valid_from}..{it.valid_until}</td>
                <td><Badge value={it.state} /></td>
                <td>
                  <span className={`config-chip ${it.effective_now ? "good" : "block"}`}>
                    {it.effective_now ? "有效" : it.effective_reason}
                  </span>
                  {me.role === "signing_admin" && it.state !== "revoked" && (
                    <button className="danger" style={{ marginLeft: 8 }}
                      onClick={() => act(ctx, async () => {
                        const reason = prompt("撤销原因", "轮换退出") ?? "";
                        await api.post(`/api/signing/identities/${it.id}/revoke`, { reason });
                      }, "身份已撤销")}>撤销</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {me.role === "release" && <ArtifactCreateCard ctx={ctx} />}
      {me.role === "signer" && <SignArtifactCard ctx={ctx} />}

      <Card title="发布制品与受控签发记录（绑定摘要/构建/身份有效期）">
        <table>
          <thead><tr><th>制品</th><th>构建</th><th>内容摘要</th><th>签名</th><th>回执</th></tr></thead>
          <tbody>
            {[...data.artifacts].reverse().map((a) => (
              <tr key={a.id}>
                <td className="mono">{a.artifact_no}<br /><span className="small muted">{a.content_ref}</span></td>
                <td className="mono">{a.build_no}</td>
                <td className="mono small">{a.content_digest}</td>
                <td>
                  {a.signatures.map((g) => (
                    <div key={g.id} className="small">
                      <span className="mono">{g.sig_no}</span> · {g.identity_no}
                      <Badge value={g.receipt_state} />
                      {me.role === "signer" && g.receipt_state !== "acknowledged" &&
                        g.receipt_state !== "failed" && (
                          <span>
                            <button className="secondary" style={{ marginLeft: 6 }}
                              onClick={() => act(ctx, () => api.post(
                                `/api/signing/signatures/${g.id}/receipt-unknown`,
                                { note: "标记回执未知" }), "已标记回执未知")}>标未知</button>
                            <button style={{ marginLeft: 6 }}
                              onClick={() => act(ctx, () => api.post(
                                `/api/signing/signatures/${g.id}/receipt-resolve`,
                                { state: "acknowledged", note: "原操作查询恢复确认成功，未重发" }),
                                "回执已补登记")}>恢复确认</button>
                          </span>
                        )}
                    </div>
                  ))}
                  {a.signature_count === 0 && <span className="muted small">未签发</span>}
                </td>
                <td className="small">{a.signature_count} 次</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small muted">
          模拟签名是端内受控签发记录，不是手填字符串；摘要与实际文件不符或构建开发者自签都会被拒。
        </p>
      </Card>

      {me.role === "root" && <RootStatementCard ctx={ctx} />}

      <Card title="根签声明（状态说明=产品范围可离线；信任声明=绑定本机挑战单设备）">
        <table>
          <thead><tr><th>声明</th><th>类型</th><th>身份</th><th>结论</th><th>有效期</th><th>设备/挑战</th></tr></thead>
          <tbody>
            {[...data.rootStatements].reverse().map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.stmt_no}</td>
                <td><Badge value={r.kind} /></td>
                <td className="mono">{r.identity_no}</td>
                <td><Badge value={r.state_attested} /></td>
                <td className="mono small">{r.valid_from}..{r.valid_until}</td>
                <td className="small">{r.device_no ?? "全客户端"}<br />
                  <span className="mono">{r.challenge_nonce ?? "—"}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function IdentityRegisterCard({ ctx }: { ctx: Ctx }) {
  const [form, setForm] = useState({
    product_id: ctx.data.products[0]?.id ?? 1, display_name: "",
    valid_from: 0, valid_until: 479, note: "",
  });
  return (
    <Card title="签发主管：登记签发身份与可用期间">
      <Field label="产品">
        <select value={form.product_id}
          onChange={(e) => setForm({ ...form, product_id: Number(e.target.value) })}>
          {ctx.data.products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </Field>
      <Field label="身份名称"><input value={form.display_name}
        onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></Field>
      <Row>
        <Field label="生效分钟"><input type="number" value={form.valid_from}
          onChange={(e) => setForm({ ...form, valid_from: Number(e.target.value) })} /></Field>
        <Field label="失效分钟（第7日结束=479）"><input type="number" value={form.valid_until}
          onChange={(e) => setForm({ ...form, valid_until: Number(e.target.value) })} /></Field>
      </Row>
      <Field label="备注"><input value={form.note}
        onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
      <button onClick={() => act(ctx, () => api.post("/api/signing/identities", form),
        "签发身份已登记")}>登记身份 SIG-n</button>
    </Card>
  );
}

function ArtifactCreateCard({ ctx }: { ctx: Ctx }) {
  const approved = ctx.data.builds.filter((b) => b.candidate_state === "approved");
  const [buildId, setBuildId] = useState(approved[0]?.id ?? 0);
  const [contentRef, setContentRef] = useState("aurora-x.pkg");
  const [content, setContent] = useState("AURORA-PKG::payload");
  return (
    <Card title="发布员：用已批准构建登记待发制品（计算受控内容摘要）">
      <Field label="已批准构建">
        <select value={buildId} onChange={(e) => setBuildId(Number(e.target.value))}>
          {approved.map((b) => <option key={b.id} value={b.id}>{b.build_no}</option>)}
        </select>
      </Field>
      <Field label="文件引用"><input value={contentRef}
        onChange={(e) => setContentRef(e.target.value)} /></Field>
      <Field label="实际文件内容（虚构）"><textarea value={content}
        onChange={(e) => setContent(e.target.value)} /></Field>
      <button onClick={() => act(ctx, () => api.post("/api/signing/artifacts", {
        build_id: buildId, content_ref: contentRef, content,
      }), "制品已登记并计算摘要")}>登记制品 ART-n</button>
    </Card>
  );
}

function SignArtifactCard({ ctx }: { ctx: Ctx }) {
  const [artifactId, setArtifactId] = useState(ctx.data.artifacts[0]?.id ?? 0);
  const [identityId, setIdentityId] = useState(ctx.data.identities[0]?.id ?? 0);
  const [digest, setDigest] = useState("");
  const [receipt, setReceipt] = useState("acknowledged");
  const selected = ctx.data.artifacts.find((a) => a.id === artifactId);
  return (
    <Card title="独立签发员：核对获批构建与实际摘要后提交签发（开发者不能自签）">
      <Field label="制品">
        <select value={artifactId} onChange={(e) => setArtifactId(Number(e.target.value))}>
          {ctx.data.artifacts.map((a) => <option key={a.id} value={a.id}>
            {a.artifact_no} · {a.build_no}</option>)}
        </select>
      </Field>
      <Field label="签发身份">
        <select value={identityId} onChange={(e) => setIdentityId(Number(e.target.value))}>
          {ctx.data.identities.map((i) => <option key={i.id} value={i.id}>
            {i.identity_no} · {i.display_name}</option>)}
        </select>
      </Field>
      <Field label="核对实际文件摘要（留空=使用端内实际摘要；填错=演示文件被换拒签）">
        <input placeholder={selected?.content_digest ?? "先登记制品"} value={digest}
          onChange={(e) => setDigest(e.target.value)} />
      </Field>
      <Field label="回执模拟">
        <select value={receipt} onChange={(e) => setReceipt(e.target.value)}>
          <option value="acknowledged">正常回执 acknowledged</option>
          <option value="receipt_unknown">回执未知 receipt_unknown</option>
          <option value="pending_receipt">待回执 pending_receipt</option>
        </select>
      </Field>
      <button onClick={() => act(ctx, () => api.post("/api/signing/sign", {
        artifact_id: artifactId, identity_id: identityId,
        actual_digest: digest || selected?.content_digest, simulate_receipt: receipt,
      }), "已完成一次独立制品签发")}>提交签发 SIGREC-n</button>
    </Card>
  );
}

function RootStatementCard({ ctx }: { ctx: Ctx }) {
  const [identityId, setIdentityId] = useState(ctx.data.identities[0]?.id ?? 0);
  const [validUntil, setValidUntil] = useState(119);
  const [attested, setAttested] = useState("trusted");
  return (
    <Card title="根身份：签发身份状态说明（产品范围、可离线、带有效期）">
      <Field label="签发身份">
        <select value={identityId} onChange={(e) => setIdentityId(Number(e.target.value))}>
          {ctx.data.identities.map((i) => <option key={i.id} value={i.id}>
            {i.identity_no} · {i.display_name}</option>)}
        </select>
      </Field>
      <Row>
        <Field label="有效至(模拟分，第1日结束=119)"><input type="number" value={validUntil}
          onChange={(e) => setValidUntil(Number(e.target.value))} /></Field>
        <Field label="结论">
          <select value={attested} onChange={(e) => setAttested(e.target.value)}>
            <option value="trusted">trusted</option>
            <option value="revoked">revoked</option>
          </select>
        </Field>
      </Row>
      <button onClick={() => act(ctx, () => api.post("/api/signing/status-doc", {
        identity_id: identityId, valid_until: validUntil, state_attested: attested,
      }), "根签状态说明已签发")}>签发状态说明 RTS-n</button>
    </Card>
  );
}

// ============================ 客户端信任安装页 ================================

export function ClientTrustPage({ ctx }: { ctx: Ctx }) {
  const { data } = ctx;
  const me = data.me;
  return (
    <div className="grid">
      <Card title="模拟客户端：受信集合、根签状态说明与连接状态">
        <div className="grid two">
          {data.devices.map((d) => <DeviceCard key={d.id} device={d} ctx={ctx} />)}
        </div>
        <p className="small muted">
          受信集合只能在线核验根声明后变更；制品包附带文件无权改信任，也不能把一台的根签声明用到另一台。
        </p>
      </Card>

      {me.role === "root" && <TrustDeclCard ctx={ctx} />}
      {me.role === "release" && <ManageTrustCard ctx={ctx} />}
      {me.role === "release" && <ImportCard ctx={ctx} />}

      <Card title="验证与安装回告（实际文件/有效签发/受信集合/已安装构建须对应）">
        <table>
          <thead><tr><th>回告</th><th>设备</th><th>制品</th><th>判定</th><th>首/重复</th><th>已装构建</th><th>说明</th></tr></thead>
          <tbody>
            {[...data.installReports].reverse().map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.report_no}</td>
                <td>{r.device_no}</td>
                <td className="mono">{r.artifact_no}</td>
                <td><Badge value={r.decision} /></td>
                <td><Badge value={r.report_state} /></td>
                <td className="mono">{r.installed_build_no ?? "—"}</td>
                <td className="small muted" style={{ maxWidth: 360 }}>{r.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="管理员导入记录（离线文件导入不改受信集合）">
        <table>
          <thead><tr><th>导入</th><th>设备</th><th>制品</th><th>方式</th><th>摘要一致</th></tr></thead>
          <tbody>
            {[...data.clientImports].reverse().map((im) => (
              <tr key={im.id}>
                <td className="mono">{im.import_no}</td>
                <td>{im.device_no}</td>
                <td className="mono">{im.artifact_no}</td>
                <td>{im.method}</td>
                <td>{im.swapped
                  ? <span className="config-chip block">被换：摘要不符</span>
                  : <span className="config-chip good">一致</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function DeviceCard({ device, ctx }: { device: ClientDevice; ctx: Ctx }) {
  const me = ctx.data.me;
  return (
    <div className={`slot ${device.online ? "free" : "occupied"}`}>
      <div className="row" style={{ alignItems: "center" }}>
        <strong>{device.device_no} · {device.name}</strong>
        <Badge value={device.online ? "online" : "offline"} />
        {me.role === "release" && (
          <button className="secondary"
            onClick={() => act(ctx, () => api.post(`/api/clients/${device.id}/online`,
              { online: !device.online }),
              device.online ? "已置为离线" : "已恢复连接")}>
            切为{device.online ? "离线" : "在线"}
          </button>
        )}
      </div>
      <div className="small muted" style={{ marginTop: 8 }}>{device.note}</div>
      <div className="small" style={{ marginTop: 8 }}>
        <strong>受信集合：</strong>
        {device.trust_entries.map((t) => (
          <span key={t.id} className={`config-chip ${t.state === "trusted" ? "good" : "block"}`}>
            {t.identity_no}={t.state}
          </span>
        ))}
      </div>
      <div className="small" style={{ marginTop: 6 }}>
        <strong>持有状态说明：</strong>
        {device.status_docs.map((s) => (
          <span key={s.hold_id} className={`config-chip ${s.in_validity ? "good" : "block"}`}>
            {s.stmt_no}·{s.identity_no}·{s.state_attested}·至{s.valid_until}
            {s.in_validity ? "" : "(过期)"}
          </span>
        ))}
      </div>
    </div>
  );
}

function TrustDeclCard({ ctx }: { ctx: Ctx }) {
  const online = ctx.data.devices.filter((d) => d.online);
  const [deviceId, setDeviceId] = useState(online[0]?.id ?? 0);
  const [identityId, setIdentityId] = useState(ctx.data.identities[0]?.id ?? 0);
  const [challengeId, setChallengeId] = useState<number | "">("");
  const [nonce, setNonce] = useState("");
  return (
    <Card title="根身份：核本机挑战后签发单设备信任更新声明">
      <Row>
        <Field label="在线设备">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>
            {online.map((d) => <option key={d.id} value={d.id}>{d.device_no}</option>)}
          </select>
        </Field>
        <Field label="签发身份">
          <select value={identityId} onChange={(e) => setIdentityId(Number(e.target.value))}>
            {ctx.data.identities.map((i) => <option key={i.id} value={i.id}>{i.identity_no}</option>)}
          </select>
        </Field>
      </Row>
      <div className="row">
        <button className="secondary" onClick={() => act(ctx, async () => {
          const ch = await api.post<{ id: number; nonce: string }>(
            `/api/clients/${deviceId}/challenge`, {});
          setChallengeId(ch.id); setNonce(ch.nonce);
        }, "本机挑战已生成（见下）")}>1. 核本机即时挑战</button>
        <span className="mono small">{nonce || "尚未生成挑战"}</span>
      </div>
      <button style={{ marginTop: 8 }} disabled={challengeId === ""}
        onClick={() => act(ctx, async () => {
          const r = await api.post<{ id: number }>("/api/signing/trust-declaration", {
            device_id: deviceId, challenge_id: challengeId, identity_id: identityId,
            state_attested: "trusted",
          });
          await api.post(`/api/clients/${deviceId}/apply-trust`, { rts_id: r.id });
          setChallengeId(""); setNonce("");
        }, "根签信任声明已签发并通过根验证，受信集合已更新")}>
        2. 根签声明并应用到本机受信集合
      </button>
    </Card>
  );
}

function ManageTrustCard({ ctx }: { ctx: Ctx }) {
  const online = ctx.data.devices.filter((d) => d.online);
  const [deviceId, setDeviceId] = useState(online[0]?.id ?? 0);
  const [docId, setDocId] = useState<number | "">("");
  const statusDocs = ctx.data.rootStatements.filter((r) => r.kind === "status_doc");
  return (
    <Card title="管理端：在线取得根签状态说明（离线设备只持有既有未过期说明）">
      <Row>
        <Field label="在线设备">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>
            {online.map((d) => <option key={d.id} value={d.id}>{d.device_no}</option>)}
          </select>
        </Field>
        <Field label="根签状态说明">
          <select value={docId} onChange={(e) => setDocId(Number(e.target.value))}>
            <option value="">请选择</option>
            {statusDocs.map((r) => <option key={r.id} value={r.id}>
              {r.stmt_no}·{r.identity_no}·{r.state_attested}·至{r.valid_until}</option>)}
          </select>
        </Field>
      </Row>
      <button disabled={docId === ""}
        onClick={() => act(ctx, () => api.post(`/api/clients/${deviceId}/status-doc`,
          { rts_id: docId }), "设备已取得该根签状态说明")}>取得状态说明</button>
    </Card>
  );
}

function ImportCard({ ctx }: { ctx: Ctx }) {
  const [deviceId, setDeviceId] = useState(ctx.data.devices[0]?.id ?? 0);
  const [artifactId, setArtifactId] = useState(ctx.data.artifacts[0]?.id ?? 0);
  const [tamper, setTamper] = useState("");
  return (
    <Card title="管理端：离线导入制品文件并验证安装（两类既有接口，无绕过）">
      <Row>
        <Field label="设备">
          <select value={deviceId} onChange={(e) => setDeviceId(Number(e.target.value))}>
            {ctx.data.devices.map((d) => <option key={d.id} value={d.id}>{d.device_no}</option>)}
          </select>
        </Field>
        <Field label="制品">
          <select value={artifactId} onChange={(e) => setArtifactId(Number(e.target.value))}>
            {ctx.data.artifacts.map((a) => <option key={a.id} value={a.id}>
              {a.artifact_no}·{a.build_no}</option>)}
          </select>
        </Field>
      </Row>
      <Field label="注入被换内容（留空=导入端内登记的原始文件）">
        <input placeholder="如 AURORA-PKG::TAMPERED" value={tamper}
          onChange={(e) => setTamper(e.target.value)} />
      </Field>
      <div className="row">
        <button className="secondary" onClick={() => act(ctx, () => api.post("/api/clients/import", {
          device_id: deviceId, artifact_id: artifactId, method: "offline_file",
          tamper_content: tamper || null,
        }), "制品文件已人工导入（受信集合不变）")}>1. 离线导入文件</button>
        <button onClick={() => act(ctx, () => api.post("/api/clients/verify-install", {
          device_id: deviceId, artifact_id: artifactId,
        }), "已提交本地验证与安装回告")}>2. 本地验证并回告</button>
      </div>
    </Card>
  );
}
