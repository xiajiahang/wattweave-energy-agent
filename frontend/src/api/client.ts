let API_BASE = import.meta.env.VITE_API_BASE ?? "/api";
const TOKEN = import.meta.env.VITE_DEV_TOKEN ?? "dev-token";

/** Auth header for direct fetches and SDK defaultHeaders alike. */
export function authHeaders(): Record<string, string> {
  return { Authorization: `Bearer ${TOKEN}` };
}

/** Override the API base (tests point it at an absolute backend URL). */
export function setApiBase(base: string): void {
  API_BASE = base;
}

/** Absolute API base for consumers that build URLs with `new URL()`.
 *
 * The SDK's useStream resolves its endpoints against `apiUrl` with the
 * URL constructor, which rejects relative bases like "/api" — resolve
 * against the page origin instead (vite's proxy keeps serving /api).
 */
export function absoluteApiUrl(): string {
  if (API_BASE.startsWith("http://") || API_BASE.startsWith("https://")) {
    return API_BASE;
  }
  return `${window.location.origin}${API_BASE}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json() as Promise<T>;
}

export interface ThreadCreated {
  thread_id: string;
}

export function createThread(plantId: string): Promise<ThreadCreated> {
  return request<ThreadCreated>("/threads", {
    method: "POST",
    body: JSON.stringify({ metadata: { plantId } }),
  });
}

export interface Plant {
  plantId: string;
  name: string;
  timezone: string;
}

export interface ThreadSummary {
  threadId: string;
  plantId: string;
  createdAt: string;
  updatedAt?: string;
  title?: string | null;
  titleSource?: string | null;
  titleStatus?: "pending" | "generating" | "done" | "fallback";
}

export function getPlants(): Promise<Plant[]> {
  return request<Plant[]>("/plants");
}

export function getThreads(): Promise<ThreadSummary[]> {
  return request<ThreadSummary[]>("/threads");
}

export interface AgentUsage {
  plantId: string;
  timezone: string;
  period: string;
  used: number;
  limit: number;
  nearLimit: boolean;
  resetsAt: string;
}

export function getAgentUsage(threadId: string): Promise<AgentUsage> {
  return request<AgentUsage>(`/threads/${encodeURIComponent(threadId)}/usage`);
}

export interface MessageFeedback {
  assistant_message_id: string;
  rating: "up" | "down";
  comment: string | null;
  updated_at: string;
}

export function getFeedback(threadId: string): Promise<MessageFeedback[]> {
  return request<MessageFeedback[]>(`/threads/${encodeURIComponent(threadId)}/feedback`);
}

export function putFeedback(
  threadId: string, messageId: string, rating: "up" | "down", comment?: string
): Promise<{ rating: string }> {
  return request(`/threads/${encodeURIComponent(threadId)}/messages/${encodeURIComponent(messageId)}/feedback`, {
    method: "PUT", body: JSON.stringify({ rating, comment }),
  });
}

export function deleteFeedback(threadId: string, messageId: string): Promise<{ deleted: boolean }> {
  return request(`/threads/${encodeURIComponent(threadId)}/messages/${encodeURIComponent(messageId)}/feedback`, {
    method: "DELETE",
  });
}


export function getPresentations(threadId: string, answerId: string): Promise<unknown[]> {
  return request(`/threads/${encodeURIComponent(threadId)}/presentations?answer_id=${encodeURIComponent(answerId)}`);
}

export function cancelRun(threadId: string, runId: string): Promise<{ canceled: boolean }> {
  return request(`/threads/${encodeURIComponent(threadId)}/runs/${encodeURIComponent(runId)}/cancel`, {method:'POST'});
}

export function getThreadState(threadId: string): Promise<{values: Record<string, unknown>}> {
  return request(`/threads/${encodeURIComponent(threadId)}/state`);
}

export interface ModelCallObservation {
  model_call_id: string;
  model: string | null;
  call_purpose: string;
  status: string;
  model_ttft_ms: number | null;
  first_answer_ms: number | null;
  first_reasoning_ms?: number | null;
  first_token_time?: string | null;
  model_duration_ms: number | null;
  first_output_kind: string | null;
  summary_status: string;
  reasoning_summary: string[];
  usage: Record<string, number | null>;
  composition: {
    status: string;
    encoding?: string;
    fallback?: boolean;
    estimated_input_tokens: number | null;
    actual_delta_tokens?: number | null;
    groups: {name: string; estimated_tokens: number; share: number}[];
  };
  input_snapshot?: unknown;
}
export interface ObservationTurn {
  turn_id: string;
  status: string;
  turn_first_answer_ms?: number | null;
  turn_duration_ms?: number | null;
  incomplete?: boolean;
  by_purpose?: Record<string, {calls: number; usage: Record<string, {observed: number; complete: boolean}>}>;
  calls: ModelCallObservation[];
}
export interface ObservationPage {
  enabled: boolean;
  unavailable?: boolean;
  turns: ObservationTurn[];
  next_offset?: number | null;
}
export function getModelObservations(threadId: string, offset = 0): Promise<ObservationPage> {
  return request(`/threads/${encodeURIComponent(threadId)}/model-observations?offset=${offset}`);
}
