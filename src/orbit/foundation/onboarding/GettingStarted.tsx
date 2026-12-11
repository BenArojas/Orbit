import { Link } from "react-router-dom";
import { ArrowRight, Check, MessageSquare } from "lucide-react";
import { Button } from "@ui-sdk/react/button";
import { AgentSetupStep } from "./AgentSetupStep";
import { GettingStartedDemo } from "./GettingStartedDemo";
import type { useGettingStarted } from "./useGettingStarted";
import "./gettingStarted.css";

type GettingStartedState = ReturnType<typeof useGettingStarted>;

export function GettingStarted({ guide }: { guide: GettingStartedState }) {
  return <section className="first-run first-run-setup" aria-labelledby="first-run-title">
    <header>
      <h1 id="first-run-title">Get started with Orbit</h1>
      <p>Use the Agent to explore a ticker and prepare your first paper plan.</p>
    </header>
    <FirstRunSteps active={guide.demo ? 1 : 0} />
    {guide.demo ? <GettingStartedDemo onBack={() => guide.setDemo(false)} onFinish={guide.dismiss} /> :
      <div className="first-run-grid">
        <AgentSetupStep key={guide.runtime.data?.settings.connection.provider ?? "loading"}
          status={guide.runtime.data} unavailable={guide.runtime.isError} reload={() => void guide.runtime.refetch()}
          onReady={guide.explore} onDemo={() => guide.setDemo(true)} onDismiss={guide.dismiss} />
        <div className="first-run-aside">
          <section className="foundation-card first-run-card">
            <header><h2>IBKR Paper</h2><span className="first-run-status" data-ready={guide.paper}>{guide.paper ? "Connected" : "Not connected"}</span></header>
            <p>Connect to scan with broker data and submit paper orders. Open IB Gateway or TWS in Paper mode first.</p>
            {!guide.paper && <Link className="first-run-action" to="/settings#paper-broker">Connect IBKR Paper</Link>}
          </section>
          <section className="foundation-card first-run-card">
            <h2>What the Agent can do</h2>
            <p>Find tickers, explain scan results and help you prepare a draft.</p>
            <p><strong>You review and submit each order in Orbit.</strong></p>
          </section>
        </div>
      </div>}
  </section>;
}

export function FirstRunSteps({ active }: { active: 0 | 1 | 2 }) {
  return <ol className="first-run-steps" aria-label="Getting started">
    {["Connect Agent", "Explore a ticker", "Review a paper order"].map((step, index) =>
      <li key={step} aria-current={index === active ? "step" : undefined} data-complete={index < active}>
        {index < active ? <Check size={14} aria-hidden="true" /> : <span aria-hidden="true" />}{step}
      </li>)}
  </ol>;
}

export function FirstRunInvite({ begin, dismiss }: { begin: () => void; dismiss: () => void }) {
  return <section className="foundation-card first-run-invite" aria-label="Getting started with Orbit">
    <div><h2>Get started with Orbit</h2><p>Connect the Agent and get guided from a setup scan to your first paper plan.</p></div>
    <div className="first-run-actions">
      <Button className="first-run-primary" onClick={begin}>Get started <ArrowRight size={15} aria-hidden="true" /></Button>
      <Button className="first-run-link" onClick={dismiss}>Explore on my own</Button>
    </div>
  </section>;
}

export function FirstRunExplore({ guide, scan }: { guide: GettingStartedState; scan: () => void }) {
  return <section className="foundation-card first-run-explore" aria-labelledby="first-run-scan-title">
    <header>
      <div><h2 id="first-run-scan-title">Find a setup with Orbit</h2><p>Scan setups below or search for a ticker to review with the Agent.</p></div>
      <Button className="first-run-link" onClick={guide.dismiss}>Leave guide</Button>
    </header>
    <FirstRunSteps active={1} />
    <div className="first-run-actions">
      {guide.paper ? <Button className="first-run-primary" onClick={scan}>Open setup scan</Button>
        : <Link className="first-run-action" to="/settings#paper-broker">Connect IBKR Paper</Link>}
      <Button onClick={guide.askAboutScan}><MessageSquare size={15} aria-hidden="true" />Ask the Agent where to start</Button>
    </div>
  </section>;
}
