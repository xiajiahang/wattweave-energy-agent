import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { EnergyPresentation } from "./EnergyPresentation";
import {
  intervalComparison,
  stackedSupply,
  tariff,
} from "../../pages/EnergyPresentationPreview";
import { copyComponent } from "../../state/presentations";

it("renders two paired bars per hour and preserves dates in copy", () => {
  const { container } = render(
    <EnergyPresentation event={intervalComparison} />,
  );
  expect(container.querySelectorAll(".recharts-bar")).toHaveLength(2);
  expect(screen.queryByText(/按区间起点对齐/)).not.toBeInTheDocument();
  const swatches = container.querySelectorAll<HTMLElement>(".energy-legend i");
  expect(swatches[0].style.background).toBe("rgb(228, 171, 54)");
  expect(swatches[1].style.background).toBe("rgb(66, 118, 200)");
  expect(screen.getByText("10-03")).toBeInTheDocument();
  expect(screen.getByText("10-02")).toBeInTheDocument();
  expect(copyComponent(intervalComparison)).toContain("2026-10-02");
  expect(copyComponent(intervalComparison)).toContain("2026-10-03");
});
it("renders three stack paths and retains original ledger details", () => {
  const { container } = render(<EnergyPresentation event={stackedSupply} />);
  expect(container.querySelectorAll(".recharts-bar")).toHaveLength(3);
  expect(screen.queryByText("查看数据")).not.toBeInTheDocument();
  expect(copyComponent(stackedSupply)).toContain("光伏 → 家庭负载");
});
it("renders tariff with negative values and unknown periods", () => {
  const { container } = render(<EnergyPresentation event={tariff} />);
  expect(container.querySelectorAll(".recharts-line")).toHaveLength(1);
  expect(screen.getAllByText("EUR/kWh")[0]).toBeInTheDocument();
  expect(copyComponent(tariff)).toContain("-0.03");
  expect(copyComponent(tariff)).toContain("—");
});
