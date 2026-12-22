import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ThreadList } from "./ThreadList";

describe("ThreadList", () => {
  it("lets the user select a historical conversation", () => {
    const onSelect = vi.fn();
    render(
      <ThreadList
        threads={[
          { threadId: "new", plantId: "p1", createdAt: "2026-09-29T08:00:00Z", title: "Mein Solarstrom" },
          { threadId: "old", plantId: "p1", createdAt: "2026-09-28T08:00:00Z" },
          { threadId: "other", plantId: "p2", createdAt: "2026-09-29T08:00:00Z" },
        ]}
        plantId="p1"
        activeThreadId="new"
        onNew={() => undefined}
        onSelect={onSelect}
      />
    );
    const items = screen.getAllByTestId("thread-item");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveAttribute("aria-current", "page");
    expect(items[0]).toHaveTextContent("Mein Solarstrom");
    expect(items[1]).toHaveTextContent("New chat");
    fireEvent.click(items[1]);
    expect(onSelect).toHaveBeenCalledWith("old");
  });
});
