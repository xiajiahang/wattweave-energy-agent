import { CircleAlert } from "lucide-react";
// frontend/src/components/Chat/ErrorCard.tsx
export function ErrorCard({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  const parsedError = (() => {
    const raw = message.startsWith("Error: ") ? message.slice(7) : message;
    const jsonStart = raw.indexOf('{"detail":');
    if (jsonStart < 0) return { message: raw, code: undefined };
    try {
      const parsed = JSON.parse(raw.slice(jsonStart)) as {
        detail?: { code?: string; message?: string; retryAt?: string };
      };
      return { message: parsed.detail?.message ?? raw, code: parsed.detail?.code, retryAt: parsed.detail?.retryAt };
    } catch {
      return { message: raw, code: undefined };
    }
  })();
  const blocked = ["MONTHLY_LIMITED", "COST_LIMITED", "COST_UNVERIFIED"].includes(
    parsedError.code ?? ""
  );
  return (
    <div
      data-testid="error-card"
      className="error-notice"
      role="alert"
    >
      <div className="error-notice-heading"><CircleAlert size={18} aria-hidden /><p>{({
        MONTHLY_LIMITED: "You’ve reached this month’s assistant usage limit. Access resets with your next allowance.",
        COST_LIMITED: "You’ve reached the assistant’s fair-use limit. Access resets with your next allowance.",
        COST_UNVERIFIED: "The assistant is temporarily unavailable. Please try again later.",
        RATE_LIMITED: "You’re sending messages too quickly. Please try again shortly.",
        IN_PROGRESS: "Your request is still being processed. Please check back shortly.",
      } as Record<string, string>)[parsedError.code ?? ""] ?? parsedError.message}</p></div>
      {parsedError.retryAt && !Number.isNaN(Date.parse(parsedError.retryAt)) && <p>Available again: {new Date(parsedError.retryAt).toLocaleString("en-GB", { timeZone: "UTC" })} UTC.</p>}
      {!blocked ? (
        <button data-testid="error-retry" type="button" className="error-retry-button" onClick={onRetry}>
          Try again
        </button>
      ) : null}
    </div>
  );
}
