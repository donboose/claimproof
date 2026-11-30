export type VerificationStatus = "missing" | "extracted_unverified" | "stated_unverified" | "doctor_confirmed" | "disputed";
export type SourceType = "document" | "coordinator_voice" | "doctor_voice" | "manual";
export type CaseStatus = "draft" | "collecting" | "ready_for_review" | "approved_by_coordinator" | "query_raised" | "query_response_ready";

export interface ProviderStatus {
  app: string;
  demo_mode: boolean;
  llm: { provider: string; model: string; label: string; key_set: boolean };
  stt: { provider: string; label: string; server_side: boolean };
  tts: { provider: string; label: string; server_side: boolean };
  voice_label: string;
  optional: Record<string, string>;
  database: string;
}

export interface CaseSummary {
  id: number;
  bed_number: string | null;
  patient_name: string | null;
  diagnosis: string | null;
  status: CaseStatus;
  insurer_id: string | null;
  insurer_name: string | null;
  pending_items: number;
  pending_questions: number;
  required_total: number;
  required_verified: number;
  updated_at: string;
  estimated_cost: number | null;
  stay_days: number | null;
  doctor: string | null;
  ward: string | null;
}

export interface CaseFieldT {
  key: string;
  label: string;
  category: string;
  value: string | null;
  source_type: SourceType | null;
  source_ref: { snippet?: string; document_name?: string; document_id?: number; turn_id?: number | string } | null;
  verification_status: VerificationStatus;
  requires_doctor_confirmation: boolean;
  mandatory: boolean;
  in_format: boolean;
  suggestion: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  updated_at: string;
}

export interface DocStatus {
  id: string;
  label: string;
  mandatory: boolean;
  attached: boolean;
  how: string;
}

export interface Readiness {
  ready: boolean;
  insurer_set: boolean;
  complete_fields: string[];
  missing_mandatory: string[];
  needs_doctor_confirmation: string[];
  disputed: string[];
  documents: DocStatus[];
  missing_documents: string[];
  required_total: number;
  required_verified: number;
  summary: string;
  summary_hi: string;
}

export interface ConfirmItem {
  key: string;
  label: string;
  value: string | null;
  source_type: SourceType | null;
  snippet?: string | null;
}

export interface DoctorQuestionT {
  id: number;
  case_id: number;
  field_keys: string[];
  confirm_keys: string[];
  purpose: string;
  question_text: string;
  status: "pending" | "answered_awaiting_confirmation" | "confirmed" | "skipped" | "superseded";
  answer_transcript: string | null;
  proposed_values: Record<string, string>;
  readback_text: string | null;
  asked_at: string;
  resolved_at: string | null;
  confirm_items?: ConfirmItem[];
  field_labels?: Record<string, string>;
  case?: { id: number; bed_number: string | null; patient_name: string | null; age: number | null; gender: string | null; diagnosis: string | null; doctor: string | null };
}

export interface TPAQueryT {
  id: number;
  query_text: string;
  kind: string;
  status: string;
  required_field_keys: string[];
  response_draft: string | null;
  created_at: string;
}

export interface CaseDetailT extends CaseSummary {
  age: number | null;
  gender: string | null;
  policy_number: string | null;
  format: { id: string; name: string; kind: string; form_title: string; disclaimer: string } | null;
  package_generated_at: string | null;
  approved_at: string | null;
  created_at: string;
  field_groups: { category: string; label: string; fields: CaseFieldT[] }[];
  readiness: Readiness;
  documents: { id: number; filename: string; doc_type: string; uploaded_at: string; note: string | null; chars: number }[];
  questions: DoctorQuestionT[];
  tpa_queries: TPAQueryT[];
  generated: { id: number; kind: string; filename: string; created_at: string; bytes: number }[];
}

export interface Turn {
  id: number;
  case_id: number | null;
  speaker: string;
  language: string;
  transcript: string;
  reply: string;
  created_at: string;
}

export interface AgentReplyT {
  reply: string;
  speak: string;
  language: string;
  case_id: number | null;
  intent: string;
  turn_id: number;
  awaiting_confirmation: boolean;
  changed_fields: string[];
  data: Record<string, unknown>;
}

export interface DoctorReplyT {
  reply: string;
  speak: string;
  language: string;
  question_id: number | null;
  status: string | null;
  proposed_values: Record<string, string>;
  done: boolean;
}

export interface AuditEntry {
  id: number;
  actor: string;
  action: string;
  field_key: string | null;
  old_value: string | null;
  new_value: string | null;
  source: string | null;
  timestamp: string;
}

export interface ServerEvent {
  type: "case_updated" | "case_created" | "doctor_question" | "notification" | "conversation";
  case_id?: number | null;
  message?: string;
  kind?: "info" | "success" | "warning";
  question_id?: number;
}

export interface AdmittedPatient {
  doctor?: string;
  bed: string;
  name: string;
  age: number;
  gender: string;
  diagnosis: string;
  ward: string;
  case_id: number | null;
}

export interface AgentInfo {
  version: "v1" | "v2";
  tools: Record<string, { name: string; kind: string; description: string }[]>;
}

export interface AppUser {
  id: number;
  role: "coordinator" | "doctor";
  name: string;
}

export interface SavedCommandT {
  id: number;
  user_id: number;
  name: string;
  kind: "shortcut" | "routine";
  triggers: string[];
  description: string;
  shared: boolean;
  use_count: number;
  last_used_at: string | null;
}

export interface TraceCall {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  status?: string | null;
  error?: string | null;
  confirmed?: boolean;
  ms: number;
}

export interface AgentTraceT {
  id: number;
  turn_id: number;
  model: string | null;
  outcome: string;
  latency_ms: number;
  tokens_in: number;
  tokens_out: number;
  tool_calls: TraceCall[];
}

export interface AgentStats {
  turns: number;
  p50_ms: number | null;
  tool_calls: number;
  guarded: number;
  confirmed_in_code: number;
  commands_run: number;
  tokens: number;
}
