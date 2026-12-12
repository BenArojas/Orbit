import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isVerifiedPaperConnection } from "@/hooks/usePaperBrokerConnection";
import { brokerApi } from "@/services/brokerConnectionApi";
import type {
  CancelOptionExit, ConfirmedOptionExit, OptionExitRequest, OptionExitResult, OptionExitStatus,
} from "@/types/optionManagement";
import { liveApi } from "./api";
import { LIVE_KEY } from "./liveKeys";

export function isWorkingOptionExit(status?: OptionExitResult["status"]) {
  return Boolean(status && !["filled", "canceled", "not_sent"].includes(status));
}

export function useOptionManagement(planId: string) {
  const client = useQueryClient();
  const broker = useQuery({ queryKey: ["tws-status"], queryFn: brokerApi.status, enabled: false });
  const paper = !broker.isError && isVerifiedPaperConnection(broker.data);
  const connection = broker.data?.connection_id ?? broker.data?.connected_port ?? null;
  const key = [...LIVE_KEY, "option-exit", connection, planId] as const;
  const status = useQuery({
    queryKey: key,
    queryFn: () => liveApi.optionExitStatus(planId),
    enabled: paper,
    retry: false,
    refetchInterval: ({ state }) => isWorkingOptionExit(state.data?.active?.status) ? 3000 : false,
  });
  const update = (active: OptionExitResult) => {
    client.setQueryData<OptionExitStatus>(key, { available: true, active, reason: null });
    void client.invalidateQueries({ queryKey: LIVE_KEY });
  };
  const preview = useMutation({ mutationFn: (request: OptionExitRequest) => liveApi.previewOptionExit(request), retry: false });
  const submit = useMutation({ mutationFn: (request: ConfirmedOptionExit) => liveApi.submitOptionExit(request), retry: false, onSuccess: update });
  const cancel = useMutation({ mutationFn: (request: CancelOptionExit) => liveApi.cancelOptionExit(request), retry: false, onSuccess: update });
  return { status, paper, available: paper && status.data?.available === true, preview, submit, cancel };
}
