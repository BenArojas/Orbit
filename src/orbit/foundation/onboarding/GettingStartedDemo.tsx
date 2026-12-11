import { useState, type FormEvent } from "react";
import { Button } from "@ui-sdk/react/button";

const example = { symbol: "NVDA", entry: 182.5, stop: 175, target: 195 };
const cash = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export function GettingStartedDemo({ onBack, onFinish }: { onBack: () => void; onFinish: () => void }) {
  const [step, setStep] = useState<"scan" | "draft" | "review">("scan");
  const [risk, setRisk] = useState("500");
  const difference = example.entry - example.stop;
  const shares = Math.floor(Number(risk) / difference);
  const validRisk = Number.isFinite(shares) && shares > 0 && Number(risk) <= 100_000;
  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (validRisk) setStep("review");
  }
  return <section className="foundation-card first-run-card first-run-demo" aria-labelledby="demo-title">
    <h2 id="demo-title">{step === "scan" ? "Practice finding a setup" : step === "draft" ? "Prepare a practice draft" : "Review a practice order"}</h2>
    <p>Demo · Sample data</p>
    {step === "scan" && <>
      <table><thead><tr><th scope="col">Ticker</th><th scope="col">Scan result</th></tr></thead><tbody>
        <tr><th scope="row">{example.symbol}</th><td>Leader pullback matched</td></tr>
        <tr><th scope="row">MSFT</th><td>One rule away</td></tr><tr><th scope="row">CDNA</th><td>Needs data</td></tr>
      </tbody></table>
      <Button className="first-run-primary" onClick={() => setStep("draft")}>Prepare a practice draft</Button>
    </>}
    {step === "draft" && <form className="first-run-form" onSubmit={review}>
      <label>Maximum dollar risk<input type="number" min={difference} max="100000" step="0.01" value={risk}
        onChange={(event) => setRisk(event.currentTarget.value)} required /></label>
      <Button className="first-run-primary" type="submit" disabled={!validRisk}>Review practice order</Button>
    </form>}
    {step === "review" && <>
      <dl className="first-run-review">
        <div><dt>Order</dt><dd>Buy limit · {example.symbol}</dd></div>
        <div><dt>Quantity</dt><dd>{shares} shares</dd></div>
        <div><dt>Entry limit</dt><dd>{cash.format(example.entry)}</dd></div>
        <div><dt>Protective stop</dt><dd>{cash.format(example.stop)}</dd></div>
        <div><dt>Target</dt><dd>{cash.format(example.target)}</dd></div>
        <div><dt>Planned loss at stop</dt><dd>{cash.format(shares * difference)}</dd></div>
      </dl>
      <div className="first-run-actions">
        <Button onClick={() => setStep("draft")}>Edit practice draft</Button>
        <Button className="first-run-primary" onClick={onFinish}>Finish demo</Button>
      </div>
    </>}
    <Button className="first-run-link" onClick={onBack}>Back to Agent setup</Button>
  </section>;
}
