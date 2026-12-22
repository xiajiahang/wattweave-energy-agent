import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ReviewPanel } from "./ReviewPanel";
import type { Result, Rule } from "./types";

const rule: Rule = { id: "goal", scope: { turnId: "t2" }, dimensions: ["Response"],
  critical: false, required: true, pass: "回答备用电量", fail: "遗漏目标" };
const result: Result = { assertionId: "goal", status: "PASS", scope: { turnId: "t2" },
  reason: "已说明", evidenceRefs: ["turns/t2"], dimensions: ["Response"], critical: false,
  required: true, scorer: {} };
describe("expert adjudication", () => {
  it("saves selected resolvable evidence and a different verdict", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<ReviewPanel rule={rule} result={result} evidence={["events.jsonl#8"]}
      onSave={save} onInspect={() => {}} />);
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("人工结论"), "FAIL");
    await user.type(screen.getByLabelText("结果审核人"), "领域专家");
    await user.type(screen.getByLabelText("裁决理由"), "未说明保障限制");
    await user.click(screen.getByRole("button", { name: "保存人工裁决" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][0]).toMatchObject({ status: "FAIL", reviewer: "领域专家",
      reason: "未说明保障限制", evidenceRefs: ["events.jsonl#8"] });
    expect(screen.getByText("自动评分保留为通过")).toBeInTheDocument();
  });
  it("prevents review without evidence", async () => {
    const save = vi.fn();
    render(<ReviewPanel rule={rule} result={result} evidence={[]} onSave={save} onInspect={() => {}} />);
    expect(screen.getByRole("button", { name: "保存人工裁决" })).toBeDisabled();
    expect(screen.getByText("在对话或工具事件旁勾选证据后保存。"));
  });
});
