import { sidecarRequest } from "@/lib/sidecarClient";
import type { BrokerPort, BrokerStatus } from "@/types/brokerConnection";

export const brokerApi = {
  status: () => sidecarRequest<BrokerStatus>("GET", "/broker/status"),
  connect: (port: BrokerPort) => sidecarRequest<BrokerStatus>("POST", "/broker/connect", { port }),
  disconnect: () => sidecarRequest<BrokerStatus>("POST", "/broker/disconnect"),
};
