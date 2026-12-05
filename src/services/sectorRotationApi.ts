import { sidecarRequest } from "@/lib/sidecarClient";
import type { SectorRotationRow } from "@/types/sectorRotation";

export const sectorRotationApi = {
  strip: () => sidecarRequest<SectorRotationRow[]>("GET", "/sectors/rotation-strip"),
};
