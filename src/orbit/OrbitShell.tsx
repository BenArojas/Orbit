import { lazy, Suspense } from "react";
import { createBrowserRouter, Navigate, type RouteObject } from "react-router-dom";
import { PlanAgentShell } from "./foundation/PlanAgentShell";
import { ScreenLoading } from "./foundation/ScreenLoading";

const screens = [
  ["ideas", lazy(() => import("./foundation/screens/Ideas"))],
  ["plans", lazy(() => import("./foundation/screens/Plans"))],
  ["live", lazy(() => import("./foundation/screens/Live"))],
  ["review", lazy(() => import("./foundation/screens/Review"))],
  ["settings", lazy(() => import("./foundation/screens/Settings"))],
  ["foundation-test", lazy(() => import("./foundation/TestWorkspace").then((m) => ({ default: () => <m.TestWorkspace live /> })))],
] as const;
const LegacyModule = lazy(() => import("./LegacyModule"));

export const orbitRoutes: RouteObject[] = [
  {
    element: <PlanAgentShell />,
    children: [
      { path: "/", element: <Navigate to="/ideas" replace /> },
      ...screens.map(([path, Screen]) => ({
        path,
        element: <Suspense fallback={<ScreenLoading />}><Screen /></Suspense>,
      })),
      { path: "*", element: <Navigate to="/ideas" replace /> },
    ],
  },
  ...(["parallax", "moonmarket", "tws"] as const).map((path) => ({
    path: `/${path}/*`,
    element: <Suspense fallback={<ScreenLoading />}><LegacyModule moduleId={path === "tws" ? "tws-execution-assistant" : path} /></Suspense>,
  })),
];

export const orbitRouter = createBrowserRouter(orbitRoutes);
