import { OrbitProviders } from "./OrbitProviders";
import { OrbitModuleEntry, type OrbitModuleId } from "./moduleEntry/OrbitModuleEntry";

export default function LegacyModule({ moduleId }: { moduleId: OrbitModuleId }) {
  return <OrbitProviders><OrbitModuleEntry moduleId={moduleId} /></OrbitProviders>;
}
