import { useQuery } from "@tanstack/react-query";
import { getReview } from "@/services/reviewApi";

export function useReview() {
  return useQuery({ queryKey: ["review"], queryFn: ({ signal }) => getReview(signal), retry: false });
}
