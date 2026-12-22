import DesignPreview from "./pages/DesignPreview";
import ProbePage from "./pages/ProbePage";
import { AppShell } from "./components/AppShell";
import { lazy, Suspense } from "react";
const ProductAssets = lazy(() => import("./pages/ProductAssetsPreview"));
const EnergyPreview = lazy(() => import("./pages/EnergyPresentationPreview"));

const ChartRefinement = lazy(() => import("./pages/ChartRefinementPreview"));

export default function App() {
  if (import.meta.env.DEV && new URLSearchParams(window.location.search).get("product-assets") === "1")
    return <Suspense fallback={null}><ProductAssets /></Suspense>;
  if (import.meta.env.DEV && new URLSearchParams(window.location.search).get("chart-design") === "1")
    return <Suspense fallback={null}><ChartRefinement /></Suspense>;
  if (
    import.meta.env.DEV &&
    new URLSearchParams(window.location.search).get("presentation-preview") ===
      "1"
  )
    return (
      <Suspense fallback={null}>
        <EnergyPreview />
      </Suspense>
    );
  if (
    import.meta.env.DEV &&
    new URLSearchParams(window.location.search).get("preview") === "1"
  )
    return <DesignPreview />;
  if (new URLSearchParams(window.location.search).get("probe") === "1") {
    return <ProbePage />;
  }
  return <AppShell />;
}
