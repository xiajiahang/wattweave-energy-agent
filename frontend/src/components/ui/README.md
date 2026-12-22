# Upstream components

`chart.tsx`, `card.tsx` and `skeleton.tsx` were installed on 2026-10-04 with the official shadcn CLI from the `@shadcn` registry (new-york style).

```bash
pnpm dlx shadcn@latest add @shadcn/chart @shadcn/card @shadcn/skeleton --yes
```

Source: https://github.com/shadcn-ui/ui · https://ui.shadcn.com/docs/components/chart

The copied components are covered by the adjacent upstream MIT license. WATTWEAVE data mapping and styling live outside this directory in `Chat/EnergyPresentation.tsx` and `src/index.css`. Recharts is installed as a pinned package dependency.
