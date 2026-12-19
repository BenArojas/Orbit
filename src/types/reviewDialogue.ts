import type { ProviderSelection } from "./agent";
import type { ReviewSelection, ReviewSnapshot } from "./agentReview";

export type ReviewRequestBody = {
  signal: AbortSignal;
  connection: ProviderSelection;
  selection: ReviewSelection;
  reviewId: string;
  changed: (snapshot: ReviewSnapshot) => void;
};
