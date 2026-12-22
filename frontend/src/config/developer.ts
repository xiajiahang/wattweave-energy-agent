/** Internal diagnostics are opt-in and never enabled in production builds. */
export const developerDiagnostics = import.meta.env.DEV && import.meta.env.VITE_AGENT_DEBUG === "true";
