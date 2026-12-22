// frontend/src/components/Sidebar/PlantSwitcher.tsx
import type { Plant } from "../../api/client";

export function PlantSwitcher({
  plants,
  activePlantId,
  onSelect,
}: {
  plants: Plant[];
  activePlantId: string | null;
  onSelect: (plantId: string) => void;
}) {
  return (
    <select
      data-testid="plant-switcher"
      className="w-full rounded border px-2 py-1 text-sm"
      value={activePlantId ?? ""}
      onChange={(event) => onSelect(event.target.value)}
    >
      {plants.map((plant) => (
        <option key={plant.plantId} value={plant.plantId}>
          {plant.name}
        </option>
      ))}
    </select>
  );
}
