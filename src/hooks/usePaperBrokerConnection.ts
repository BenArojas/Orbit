import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSidecar } from "@/hooks/useSidecar";
import { brokerApi } from "@/services/brokerConnectionApi";
import type { BrokerStatus, PaperPort } from "@/types/brokerConnection";

const statusKey = ["tws-status"] as const;

export function usePaperBrokerConnection() {
  const client = useQueryClient();
  const sidecar = useSidecar();
  const cancelStatus = () => client.cancelQueries({ queryKey: statusKey });
  const updateStatus = async (result: BrokerStatus) => {
    await cancelStatus();
    client.setQueryData(statusKey, result);
  };
  const connect = useMutation({ mutationFn: (port: PaperPort) => brokerApi.connect(port), onMutate: cancelStatus, onSuccess: updateStatus });
  const disconnect = useMutation({ mutationFn: brokerApi.disconnect, onMutate: cancelStatus, onSuccess: updateStatus });
  const status = useQuery({
    queryKey: statusKey, queryFn: brokerApi.status, enabled: sidecar.status === "ready",
    refetchInterval: connect.isPending || disconnect.isPending ? false : 5000, staleTime: 2000,
  });
  return { sidecar, status, connect, disconnect };
}
