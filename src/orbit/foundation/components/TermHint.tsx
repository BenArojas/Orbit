import { formatPlainTerm, PLAIN_TERMS, type TermKey } from "../plainEnglish";
import { useFoundationPreferences } from "../preferences";

export function TermHint({ term, className }: { term: TermKey; className?: string }) {
  const proDetails = useFoundationPreferences((s) => s.proDetails);
  const info = PLAIN_TERMS[term];
  return (
    <abbr
      className={className}
      title={`${info.pro}: ${info.explanation}`}
      style={{ textDecoration: "underline dotted", textUnderlineOffset: "3px", cursor: "help" }}
    >
      {formatPlainTerm(term, proDetails)}
    </abbr>
  );
}
