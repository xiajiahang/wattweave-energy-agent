let token = "";
export function setSession(value: string) { token = value; }
export async function request<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/workbench-api${path}`, {
    method: body === undefined ? "GET" : "POST", signal,
    headers: body === undefined ? {} : { "Content-Type": "application/json", "X-Workbench-Token": token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const value = await response.json();
  if (!response.ok) {
    const error = value.detail;
    throw new Error(typeof error === "string" ? error : JSON.stringify(error));
  }
  return value;
}
export function params(values: Record<string, string | null | undefined>) {
  const query = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => { if (value) query.set(key, value); });
  return `?${query.toString()}`;
}
