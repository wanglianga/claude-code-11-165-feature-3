// API 客户端：演示级认证用请求头 X-User-Name，角色取自后端种子用户。

export type Role =
  | "reporter" | "developer" | "qa" | "release" | "support"
  | "signing_admin" | "signer" | "root";

export interface User {
  id: number;
  name: string;
  display_name: string;
  role: Role;
  customer: string | null;
}

export interface Product {
  id: number;
  name: string;
  current_version: string;
  configs: { key: string; name: string; description: string }[];
  current_support_configs: string[];
  support_effective_from: number;
}

export interface Coverage {
  version: string;
  covered: boolean;
  installation_id: number | null;
}

export interface Defect {
  id: number;
  key: string;
  title: string;
  product_id: number;
  product_name: string;
  affected_versions: string[];
  status: string;
  created_at: number;
  closed_at: number | null;
  close_note: string | null;
  config: string;
  repro_steps: string;
  expected_result: string;
  actual_result: string;
  reporter: User;
  repro_attempts: { id: number; verdict: string; note: string; created_at: number }[];
  coverage: Coverage[];
}

export interface Message {
  id: number;
  kind: "internal" | "public";
  body: string;
  created_at: number;
  author: User;
}

export interface Attachment {
  id: number;
  filename: string;
  owner_customer: string;
  created_at: number;
  content: string | null;
  note: string | null;
}

export interface QaSummary {
  required_configs: string[];
  missing_configs: string[];
  passed_configs: string[];
  blocking_configs: string[];
  all_passed: boolean;
  per_config: Record<string, unknown>;
}

export interface Build {
  id: number;
  build_no: string;
  change_id: number;
  change_no: string;
  defect_id: number;
  developer: User;
  required_configs: string[];
  config_summary: Record<string, string>;
  code_edition: Record<string, Record<string, string>>;
  created_at: number;
  candidate_state: string;
  candidate_note: string | null;
  approved_at: number | null;
  qa_summary: QaSummary;
}

export interface Change {
  id: number;
  change_no: string;
  defect_id: number;
  description: string;
  created_at: number;
  developer: User;
}

export interface TestCase {
  id: number;
  defect_id: number;
  title: string;
  config_key: string;
  test_input: string;
  expected_output: string;
  steps: Record<string, unknown>[];
  version: number;
  archived: boolean;
  edited_from_id: number | null;
  edit_reason: string | null;
  created_at: number;
}

export interface ConfigResult {
  id: number;
  config_key: string;
  seq: number;
  state: string;
  phase_entered_at: number | null;
  install_clear_minutes: number;
  test_minutes: number;
  records: Record<string, unknown>[];
  actual_output: string | null;
  failure_reason: string | null;
  isolation_check: { clean?: boolean; stale_records?: unknown[]; domain?: string };
  resolved_note: string | null;
}

export interface Run {
  id: number;
  run_no: string;
  build_id: number;
  build_no: string;
  state: string;
  slot: string | null;
  data_domain: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  queued_note: string;
  delay_minutes: number;
  contamination_config: string | null;
  timeout_config: string | null;
  live_records: Record<string, unknown>[];
  config_results: ConfigResult[];
}

export interface Slot {
  id: number;
  name: string;
  state: string;
  data_domain: string | null;
  occupied_since: number | null;
  run_no: string | null;
}

export interface Installation {
  id: number;
  install_no: string;
  build_id: number;
  build_no: string;
  target_customer: string;
  target_version: string;
  requested_config: string;
  returned_build_no: string | null;
  returned_config: string | null;
  state: string;
  matched: boolean;
  note: string;
  created_at: number;
}

export interface EventLog {
  id: number;
  ts: number;
  category: string;
  message: string;
  payload: Record<string, unknown>;
  actor: User | null;
}

export interface ProtocolInfo {
  implemented: string;
  name: string;
  rules: string[];
  sample: Record<string, unknown>;
  tradeoff: string;
}

// --- 制品签发与信任轮换 -------------------------------------------------------

export interface SigningProtocol {
  selected: string;
  legacy_grace_days: number;
  options: {
    key: string; selected: boolean; name: string; rule: string;
    per_artifact_signing_ops: number;
  }[];
  constraints: string[];
}

export interface SigningIdentity {
  id: number;
  identity_no: string;
  display_name: string;
  product_id: number;
  state: string;
  valid_from: number;
  valid_until: number;
  registered_at: number;
  revoked_at: number | null;
  revoke_reason: string | null;
  note: string;
  effective_now: boolean;
  effective_reason: string;
}

export interface ArtifactSignature {
  id: number;
  sig_no: string;
  artifact_id: number;
  identity_id: number;
  identity_no: string;
  signer: User;
  digest_bound: string;
  build_id_bound: number;
  build_no_bound: string;
  identity_valid_from: number;
  identity_valid_until: number;
  sig_value: string;
  receipt_state: string;
  receipt_note: string | null;
  created_at: number;
  acknowledged_at: number | null;
}

export interface ReleaseArtifact {
  id: number;
  artifact_no: string;
  build_id: number;
  build_no: string;
  product_id: number;
  content_ref: string;
  content: string;
  content_digest: string;
  created_at: number;
  note: string;
  signatures: ArtifactSignature[];
  signature_count: number;
}

export interface RootStatement {
  id: number;
  stmt_no: string;
  kind: string;
  identity_id: number;
  identity_no: string;
  product_id: number;
  state_attested: string;
  valid_from: number;
  valid_until: number;
  device_id: number | null;
  device_no: string | null;
  challenge_id: number | null;
  challenge_nonce: string | null;
  scope: Record<string, unknown>;
  root_signature: string;
  issued_at: number;
  note: string;
}

export interface TrustEntry {
  id: number;
  device_id: number;
  identity_id: number;
  identity_no: string;
  state: string;
  source_rts_id: number | null;
  effective_at: number;
  note: string;
}

export interface StatusDocHold {
  hold_id: number;
  rts_id: number;
  stmt_no: string;
  identity_no: string;
  state_attested: string;
  valid_until: number;
  obtained_at: number;
  in_validity: boolean;
}

export interface ClientDevice {
  id: number;
  device_no: string;
  name: string;
  customer: string;
  online: boolean;
  created_at: number;
  note: string;
  trust_entries: TrustEntry[];
  status_docs: StatusDocHold[];
}

export interface ClientImport {
  id: number;
  import_no: string;
  device_id: number;
  device_no: string;
  artifact_id: number;
  artifact_no: string;
  method: string;
  actual_digest: string;
  registered_digest: string;
  swapped: boolean;
  created_at: number;
  note: string;
}

export interface SignatureCheck {
  sig_no: string;
  identity: string;
  in_device_cache: boolean;
  ok: boolean;
  problems: string[];
}

export interface InstallReport {
  id: number;
  report_no: string;
  device_id: number;
  device_no: string;
  artifact_id: number;
  artifact_no: string;
  decision: string;
  installed: boolean;
  reason: string;
  matched_signature_id: number | null;
  installed_build_no: string | null;
  installed_digest: string | null;
  basis: {
    device: string; artifact: string; build_no: string;
    actual_digest: string; registered_digest: string;
    content_swapped: boolean; online: boolean; checked_at: number;
    signature_checks: SignatureCheck[];
  };
  report_state: string;
  duplicate_of_id: number | null;
  created_at: number;
}

export interface Challenge {
  id: number;
  nonce: string;
  device_id: number;
  state: string;
  created_at: number;
  consumed_at: number | null;
  consumed_by_rts_id: number | null;
}

let currentUser = "";
export function setUser(name: string) {
  currentUser = name;
  localStorage.setItem("dp_user", name);
}
export function getUser() {
  return currentUser || localStorage.getItem("dp_user") || "";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-User-Name": getUser(),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(data?.detail || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export const api = {
  get: <T,>(p: string) => request<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
};
