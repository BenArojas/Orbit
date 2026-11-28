import { useId, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

export function ReviewDisclosure({ summary, action, children }: { summary: ReactNode; action: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return <div className="review-disclosure" data-open={open}>
    <button className="review-row" type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((value) => !value)}>
      {summary}
      <span className="review-row-action">{action}<ChevronDown size={15} aria-hidden="true" /></span>
    </button>
    <div className="review-reveal" id={id} inert={!open}>
      <div className="review-reveal-clip"><div className="review-reveal-content">{children}</div></div>
    </div>
  </div>;
}
