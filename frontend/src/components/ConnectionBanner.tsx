import { WifiOff } from "lucide-react";
// frontend/src/components/ConnectionBanner.tsx
export function ConnectionBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div
      data-testid="connection-banner"
      className="connection-notice"
      role="status"
    >
      <WifiOff size={16} aria-hidden /><span>Service unavailable: {message}</span>
    </div>
  );
}
