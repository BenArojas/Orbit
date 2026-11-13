import type { ReactElement } from "react";
import type { LucideIcon } from "lucide-react";
import { Activity, Briefcase, Terminal } from "lucide-react";
import { BackToOrbitButton } from "@/components/ui/BackToOrbitButton";
import { GatewayStatusPill } from "@/orbit/GatewayStatusPill";
import { useBrokerSession } from "@/context/BrokerSessionContext";
import { MoonMarketModule } from "@/modules/moonmarket/MoonMarketModule";
import { ParallaxModule } from "@/modules/parallax/ParallaxModule";
import { TwsExecutionAssistantModule } from "@/modules/tws-execution-assistant/TwsExecutionAssistantModule";

export type OrbitModuleId =
  | "parallax"
  | "moonmarket"
  | "tws-execution-assistant";

type OrbitModuleDefinition = {
  id: OrbitModuleId;
  label: string;
  description: string;
  path: string;
  icon: LucideIcon;
  render: () => ReactElement;
};

export const orbitModules: Record<OrbitModuleId, OrbitModuleDefinition> = {
  parallax: {
    id: "parallax",
    label: "Parallax",
    description: "Technical analysis",
    path: "/parallax",
    icon: Activity,
    render: () => <ParallaxModule />,
  },
  moonmarket: {
    id: "moonmarket",
    label: "MoonMarket",
    description: "Portfolio and trading",
    path: "/moonmarket",
    icon: Briefcase,
    render: () => <MoonMarketModule />,
  },
  "tws-execution-assistant": {
    id: "tws-execution-assistant",
    label: "TWS Execution Assistant",
    description: "Broker execution assistant",
    path: "/tws",
    icon: Terminal,
    render: () => <TwsExecutionAssistantModule />,
  },
};

function lockedMessage(moduleId: OrbitModuleId): string {
  return `Connect IB Gateway or TWS in paper mode to open ${orbitModules[moduleId].label}.`;
}

function ModuleLockedState({
  module,
  message,
  showSetup,
}: {
  module: OrbitModuleDefinition;
  message: string;
  showSetup: boolean;
}) {
  return (
    <div className="flex min-h-screen bg-[var(--bg-1)] text-foreground">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-8 px-6 py-10 lg:flex-row lg:items-start">
        <section className="flex-1 space-y-4 pt-4">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-medium uppercase tracking-[0.28em] text-[var(--text-3)]">
              Orbit Module Locked
            </p>
            <BackToOrbitButton />
          </div>
          <div className="space-y-2">
            <h1 className="text-3xl font-semibold text-foreground">
              {module.label} is locked
            </h1>
            <p className="max-w-xl text-sm leading-6 text-[var(--text-2)]">
              {message}
            </p>
          </div>
          <div className="rounded-lg border border-border bg-[var(--bg-2)]/70 px-4 py-3 text-[12px] text-[var(--text-2)]">
            Requested route: <span className="font-mono text-[var(--text-1)]">{module.path}</span>
            <br />
            Module: {module.description}
          </div>
        </section>

        {showSetup && (
          <aside className="w-full max-w-xl rounded-xl border border-border bg-[var(--bg-2)] p-4 shadow-[0_0_32px_rgba(0,0,0,0.2)]">
            <GatewayStatusPill />
          </aside>
        )}
      </div>
    </div>
  );
}

export function OrbitModuleEntry({ moduleId }: { moduleId: OrbitModuleId }) {
  const { mode, isModuleAvailable } = useBrokerSession();
  const module = orbitModules[moduleId];

  if (!isModuleAvailable(moduleId)) {
    return (
      <ModuleLockedState
        module={module}
        message={lockedMessage(moduleId)}
        showSetup={mode === "none"}
      />
    );
  }

  return module.render();
}
