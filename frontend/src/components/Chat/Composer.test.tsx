import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Composer } from "./Composer";

describe("assistant-ui composer bridge", () => {
  it("submits trimmed text to the existing stream and clears the draft", async () => {
    const send = vi.fn();
    render(<Composer loading={false} onSend={send} onStop={() => undefined} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  今天用电怎么样？  " } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(send).toHaveBeenCalledWith("今天用电怎么样？"));
    expect(screen.getByRole("textbox")).toHaveValue("");
  });
  it("cancels through the existing stream", async () => {
    const stop = vi.fn();
    render(<Composer loading onSend={() => undefined} onStop={stop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop generating" }));
    await waitFor(() => expect(stop).toHaveBeenCalledOnce());
  });
  it("blocks over-limit input and preserves the draft", () => {
    const send = vi.fn();
    render(<Composer loading={false} onSend={send} onStop={() => undefined} />);
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "中".repeat(2001) } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(send).not.toHaveBeenCalled();
    expect(input).toHaveValue("中".repeat(2001));
  });
});
