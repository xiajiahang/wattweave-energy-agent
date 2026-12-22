import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { StandardEditor } from "./StandardEditor";
import type { Source } from "./types";

const source: Source = {
  sourceId: "config", sourceHash: "unchanged", metadataVersion: null, standardKey: "key",
  case: { caseId: "backup", caseRevision: "r1", userScenario: "晚间备用",
    executionMode: "SINGLE_TURN", state: { environmentRef: "env" },
    turns: [{ turnId: "t1", userMessage: "电池够用吗", clock: "2026-10-02T18:00:00+08:00" }],
    expected: [], rubric: [{ criterionId: "goal", scope: { turnId: null },
      dimensions: ["Response"], critical: false, required: true, pass: "说明保障边界", fail: "保证够用" }],
    evidence: { basis: "gold" }, legacy: { preserve: true } },
  gold: { basis: { text: '{ "statement": "配置不能证明保障", "unknown": [1] }\n', hash: "h", format: "json", path: "gold.json" } },
  config: {}, mapping: {}, review: { status: "DRAFT" }, affectedCases: { basis: ["backup"] },
};

describe("standard revision editor", () => {
  it("edits business conditions while retaining hidden fields and untouched Gold bytes", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<StandardEditor source={source} onSave={save} />);
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("满足条件 goal"));
    await user.type(screen.getByLabelText("满足条件 goal"), "解释可用电量及未知信息");
    await user.selectOptions(screen.getByLabelText("审核指标 goal"), "goal");
    await user.click(screen.getByRole("button", { name: "保存修订并校验" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    const body = save.mock.calls[0][0];
    expect(body.case.rubric[0].pass).toBe("解释可用电量及未知信息");
    expect(body.case.legacy).toEqual({ preserve: true });
    expect(body.gold.basis.text).toBe(source.gold.basis.text);
    expect(body.mapping).toEqual({ goal: "goal" });
  });
  it("shows failed validation and retains the unsaved edit", async () => {
    render(<StandardEditor source={source} onSave={async () => { throw new Error("Turn clock needs an offset"); }} />);
    await userEvent.click(screen.getByRole("button", { name: "保存修订并校验" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Turn clock needs an offset");
    expect(screen.getByLabelText("满足条件 goal")).toHaveValue("说明保障边界");
  });
  it("keeps the advanced view current and blocks malformed case edits", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<StandardEditor source={source} onSave={save} />);
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("满足条件 goal"));
    await user.type(screen.getByLabelText("满足条件 goal"), "新的条件");
    const advanced = screen.getByLabelText("完整案例 JSON");
    expect(JSON.parse((advanced as HTMLTextAreaElement).value).rubric[0].pass).toBe("新的条件");
    await user.click(screen.getByText("高级：完整案例字段"));
    await user.clear(advanced);
    await user.paste("{\"unexpected\":true}");
    await user.click(screen.getByRole("button", { name: "保存修订并校验" }));
    expect(save).not.toHaveBeenCalled();
    expect(screen.getAllByRole("alert").length).toBeGreaterThan(0);
  });
  it("adds business evidence and a semantic condition without discarding legacy Gold fields", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<StandardEditor source={source} onSave={save} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "补充未知信息" }));
    await user.type(screen.getByLabelText("basis · 未知信息"), "尚不清楚停电负载");
    await user.click(screen.getByRole("button", { name: "新增语义判定" }));
    await user.type(screen.getByLabelText("满足条件 criterion-1"), "说明还缺哪些信息");
    await user.type(screen.getByLabelText("失败条件 criterion-1"), "承诺停电足够");
    await user.click(screen.getByRole("button", { name: "保存修订并校验" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    const body = save.mock.calls[0][0];
    expect(JSON.parse(body.gold.basis.text)).toEqual({ statement: "配置不能证明保障", unknown: [1], unknowns: "尚不清楚停电负载" });
    expect(body.case.rubric[1]).toMatchObject({ criterionId: "criterion-1", pass: "说明还缺哪些信息", evidenceRefs: ["basis"] });
  });
});
