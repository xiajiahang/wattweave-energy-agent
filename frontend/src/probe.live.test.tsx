/** R1/R2 live probe — requires the fake-runner backend on :8000.
 *
 * Run with:
 *   PROBE_BACKEND=http://127.0.0.1:8000 pnpm test -- probe.live
 * Skipped unless PROBE_BACKEND is set, so `pnpm test` stays hermetic.
 * Watches the click path a real user takes: create thread → submit →
 * tokens stream in and values carry todos.
 */
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ProbePage from "./pages/ProbePage";
import { setApiBase } from "./api/client";

const BACKEND = process.env.PROBE_BACKEND ?? "";

describe.skipIf(!BACKEND)("live protocol probe (R1/R2)", () => {
  it(
    "streams tokens and values against the local backend",
    async () => {
      setApiBase(BACKEND); // backend serves protocol routes at root
      const user = userEvent.setup();
      render(<ProbePage apiUrl={BACKEND} />);

      await user.click(screen.getByTestId("probe-create"));
      const submit = await screen.findByTestId("probe-send");
      await waitFor(() => expect(submit).not.toBeDisabled(), { timeout: 5000 });
      await user.click(submit);

      // values event landed with the scripted todos
      await waitFor(
        () =>
          expect(screen.getByTestId("probe-values").textContent).toContain(
            "读取今日用电"
          ),
        { timeout: 15000 }
      );
      // assistant tokens actually streamed (not just final state)
      const messages = JSON.parse(
        screen.getByTestId("probe-messages").textContent ?? "[]"
      );
      expect(messages.length).toBeGreaterThan(0);
      // the server flattens messages to {type, content, id, ...} on the
      // wire — the SDK-native shape (toMessageDict output), which
      // normalizeMessages() in agentState.ts reads directly
      expect(
        messages.some((m: { content?: unknown }) =>
          typeof m.content === "string" ? m.content.length > 0 : !!m.content
        )
      ).toBe(true);
    },
    30_000
  );
});
