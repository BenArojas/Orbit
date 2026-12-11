import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSidecar } from "@/hooks/useSidecar";
import { brokerApi } from "@/services/brokerConnectionApi";
import type { BrokerPort, BrokerStatus } from "@/types/brokerConnection";

const statusKey = ["tws-status"] as const;

export function isVerifiedPaperConnection(status?: BrokerStatus) {
  return status?.connected === true && status.account_mode === "paper"
    && (status.connected_port === 4002 || status.connected_port === 7497);
}

export function usePaperBrokerStatus(paused = false) {
  const sidecar = useSidecar();
  const status = useQuery({
    queryKey: statusKey, queryFn: brokerApi.status, enabled: sidecar.status === "ready",
    refetchInterval: paused ? false : 5000, staleTime: 2000,
  });
  return { sidecar, status };
}

export function usePaperBrokerConnection() {
  const client = useQueryClient();
  const cancelStatus = () => client.cancelQueries({ queryKey: statusKey });
  const updateStatus = async (result: BrokerStatus) => {
    await cancelStatus();
    client.setQueryData(statusKey, result);
  };
  const connect = useMutation({ mutationFn: (port: BrokerPort) => brokerApi.connect(port), onMutate: cancelStatus, onSuccess: updateStatus });
  const disconnect = useMutation({ mutationFn: brokerApi.disconnect, onMutate: cancelStatus, onSuccess: updateStatus });
  const { sidecar, status } = usePaperBrokerStatus(connect.isPending || disconnect.isPending);
  return { sidecar, status, connect, disconnect };
}
