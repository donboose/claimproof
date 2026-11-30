import type { AdmittedPatient, AgentInfo, AgentStats, AgentReplyT, AgentTraceT, AppUser, SavedCommandT, AuditEntry, CaseDetailT, CaseSummary, DoctorQuestionT, DoctorReplyT, ProviderStatus, Turn } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers: init?.body instanceof FormData ? init.headers : { "Content-Type": "application/json", ...init?.headers } });
  } catch {
    throw new ApiError(0, "Can't reach the ClaimProof server. Is it running?");
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      message = body.detail || body.error || message;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, typeof message === "string" ? message : JSON.stringify(message));
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  status: () => request<ProviderStatus>("/api/system/status"),
  cases: () => request<CaseSummary[]>("/api/cases"),
  patients: () => request<AdmittedPatient[]>("/api/patients"),
  caseDetail: (id: number) => request<CaseDetailT>(`/api/cases/${id}`),
  audit: (id: number) => request<AuditEntry[]>(`/api/cases/${id}/audit`),
  conversation: (caseId: number | null) => request<Turn[]>(`/api/agent/conversation${caseId ? `?case_id=${caseId}` : ""}`),
  message: (text: string, caseId: number | null, language: string) => post<AgentReplyT>("/api/agent/message", { text, case_id: caseId, language }),
  loadSamples: (id: number, keys?: string[]) => post<{ reply: string; reply_hi: string; case: CaseDetailT }>(`/api/cases/${id}/documents/samples`, { keys: keys ?? null }),
  upload: (id: number, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<{ reply: string; reply_hi: string; case: CaseDetailT }>(`/api/cases/${id}/documents`, { method: "POST", body: form });
  },
  markAttached: (id: number, docId: string) => post<CaseDetailT>(`/api/cases/${id}/checklist/${docId}/mark-attached`),
  generate: (id: number) => post<CaseDetailT>(`/api/cases/${id}/generate`, { confirm: true }),
  approve: (id: number) => post<CaseDetailT>(`/api/cases/${id}/approve`, { confirm: true }),
  editField: (id: number, key: string, value: string, confirm = false) => request<CaseDetailT>(`/api/cases/${id}/fields/${key}?confirm=${confirm}`, { method: "PUT", body: JSON.stringify({ value }) }),
  setInsurer: (id: number, insurerId: string) => request<CaseDetailT>(`/api/cases/${id}/insurer/${insurerId}`, { method: "PUT" }),
  cannedTpa: () => request<{ id: string; text: string }[]>("/api/tpa/canned"),
  simulateTpa: (id: number, text: string) => post<{ reply: string; reply_hi: string; case: CaseDetailT }>(`/api/cases/${id}/tpa-queries`, { text }),
  doctorQueue: (doctorId?: number | null) => request<{ open: DoctorQuestionT[]; recent: DoctorQuestionT[] }>(`/api/doctor/queue${doctorId ? `?doctor_id=${doctorId}` : ""}`),
  agentInfo: () => request<AgentInfo>("/api/agent/info"),
  users: (role: string) => request<AppUser[]>(`/api/users?role=${role}`),
  doctorAgent: (text: string, userId: number | null, language: string) => post<AgentReplyT>("/api/doctor/agent/message", { text, user_id: userId, language }),
  commands: (userId: number) => request<SavedCommandT[]>(`/api/commands?user_id=${userId}`),
  patchCommand: (id: number, userId: number, patch: { shared?: boolean; enabled?: boolean }) => request<SavedCommandT>(`/api/commands/${id}`, { method: "PATCH", body: JSON.stringify({ user_id: userId, ...patch }) }),
  traces: (turnId: number) => request<AgentTraceT[]>(`/api/agent/traces?turn_id=${turnId}`),
  recentTraces: (limit = 80) => request<AgentTraceT[]>(`/api/agent/traces?limit=${limit}`),
  agentStats: () => request<AgentStats>("/api/agent/stats"),
  doctorQuestion: (id: number) => request<DoctorQuestionT>(`/api/doctor/questions/${id}`),
  doctorAnswer: (text: string, questionId: number | null, language: string) => post<DoctorReplyT>("/api/doctor/answer", { text, question_id: questionId, language }),
  formats: () => request<{ id: string; name: string; kind: string; label: string }[]>("/api/formats"),
};
