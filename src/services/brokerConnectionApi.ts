import { sidecarRequest } from "@/lib/sidecarClient";
import type { BrokerStatus, PaperPort } from "@/types/brokerConnection";

export const brokerApi = {
  status: () => sidecarRequest<BrokerStatus>("GET", "/broker/status"),
  connect: (port: PaperPort) => sidecarRequest<BrokerStatus>("POST", "/broker/connect", { port }),
  disconnect: () => sidecarRequest<BrokerStatus>("POST", "/broker/disconnect"),
};
