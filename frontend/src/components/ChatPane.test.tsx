import { act, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ChatPane } from "./ChatPane";
import { getFeedback, getModelObservations } from "../api/client";
import type { MessageFeedback } from "../api/client";
vi.mock("../api/useAgentStream", () => ({ useAgentStream: () => ({ messages: [], loading: false, submit: vi.fn(), retry: vi.fn(), stop: vi.fn() }) }));
vi.mock("../api/client", () => ({ getFeedback: vi.fn(), getModelObservations: vi.fn().mockResolvedValue({enabled:false, turns:[]}), getAgentUsage: vi.fn().mockRejectedValue(new Error()), putFeedback: vi.fn(), deleteFeedback: vi.fn() }));
vi.mock("./Chat/Composer", () => ({ Composer: () => null }));
vi.mock("./Chat/MessageList", () => ({ MessageList: ({ feedback, showProcess }: { feedback: MessageFeedback[]; showProcess: boolean }) => <div data-testid="ratings" data-process={String(showProcess)}>{feedback.map((item) => item.assistant_message_id).join(",")}</div> }));
it("ignores feedback from a previous thread when its request resolves late", async () => {
  let resolveOld!: (items: MessageFeedback[]) => void;
  vi.mocked(getFeedback).mockImplementation((id) => id === "old" ? new Promise((resolve) => { resolveOld = resolve; }) : Promise.resolve([]));
  const { rerender } = render(<ChatPane threadId="old" />);
  rerender(<ChatPane threadId="new" />);
  await act(async () => { resolveOld([{ assistant_message_id: "old-answer", rating: "up", comment: null, updated_at: "now" }]); });
  expect(screen.getByTestId("ratings")).toBeEmptyDOMElement();
});

it("does not expose tool diagnostics or request model observations by default", async () => {
  vi.mocked(getFeedback).mockResolvedValue([]);
  vi.mocked(getModelObservations).mockClear();
  render(<ChatPane threadId="demo" />);
  await act(async () => {});
  expect(screen.getByTestId("ratings")).toHaveAttribute("data-process", "false");
  expect(getModelObservations).not.toHaveBeenCalled();
});
