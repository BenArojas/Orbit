import { Toggle } from "@ui-sdk/react/toggle";
import { useFoundationPreferences, type FoundationPreferencesState } from "../preferences";

type ToggleKey = Exclude<keyof FoundationPreferencesState, "agentPinned" | "agentDockWidth">;

interface FeatureToggleSpec {
  key: ToggleKey;
  title: string;
  description: string;
  whenToUse: string;
}

const PRO_FEATURES: readonly FeatureToggleSpec[] = [
  {
    key: "proDetails",
    title: "Show pro terminology & source metadata",
    description: "Display pro abbreviations (ATR, RVOL, DTE, VWAP) next to plain-English labels.",
    whenToUse: "Turn on once you are comfortable with standard trading jargon.",
  },
  {
    key: "showLevel2Card",
    title: "Level 2 depth & liquidity card",
    description: "Show live order-book bids/asks, spread in cents and bps, and Volume vs. normal (RVOL).",
    whenToUse: "Turn on when trading fast intraday setups or checking liquidity before placing limits.",
  },
  {
    key: "showExecutionStyle",
    title: "Order execution style selector",
    description: "Choose between Standard Limit, IBKR Adaptive (Normal/Urgent), and MidPrice orders.",
    whenToUse: "Turn on if you want IBKR's smart routing algorithms to work inside the bid/ask spread.",
  },
  {
    key: "enableShortSelling",
    title: "Short-selling controls",
    description: "Allow drafting short stock plans with automatic IBKR short-share locate checks.",
    whenToUse: "Turn on only if you understand short-selling risk and margin requirements.",
  },
  {
    key: "enablePyramidAdds",
    title: "Controlled pyramid adds (Lot 2+)",
    description: "Unlock adding a second lot to a winning trade once Lot 1's stop is at or above breakeven.",
    whenToUse: "Turn on if you scale into winners while keeping your initial trade risk-free.",
  },
  {
    key: "showRawGreeks",
    title: "Raw option Greeks",
    description: "Show Delta, Gamma, Theta, Vega, and IV alongside plain-English move estimates.",
    whenToUse: "Turn on when comparing option contracts by sensitivity and time decay.",
  },
  {
    key: "showExtendedHours",
    title: "Extended-hours chart candles (display only)",
    description: "Include premarket and after-hours bars on intraday charts. Orders always remain regular-hours only.",
    whenToUse: "Turn on to inspect overnight gaps and premarket highs/lows before the 9:30 AM ET open.",
  },
  {
    key: "showPortfolioRiskMatrix",
    title: "Detailed correlation matrix & beta table",
    description: "Show the full 60-day pairwise correlation matrix alongside the plain-English portfolio heat summary.",
    whenToUse: "Turn on when managing 4+ concurrent swing positions and auditing overlapping risk.",
  },
];

export function ExperienceSettings() {
  const prefs = useFoundationPreferences();
  const anyProOn = PRO_FEATURES.some((item) => prefs[item.key]);

  const setPreset = (enableAll: boolean) => {
    prefs.set({
      proDetails: enableAll,
      showLevel2Card: enableAll,
      showExecutionStyle: enableAll,
      enableShortSelling: enableAll,
      enablePyramidAdds: enableAll,
      showRawGreeks: enableAll,
      showExtendedHours: enableAll,
      showPortfolioRiskMatrix: enableAll,
    });
  };

  return (
    <section className="foundation-card settings-card" aria-label="Experience and features">
      <h2>Experience &amp; Features</h2>
      <p>Core risk-managed essentials stay on by default. Turn on advanced controls only when you need them.</p>
      <div className="setting-row">
        <div>
          <h3>Workspace mode</h3>
          <p>Simple keeps jargon translated and hides advanced order controls. Pro turns all advanced tools on.</p>
        </div>
        <div className="theme-choices">
          <Toggle aria-label="Simple mode" pressed={!anyProOn} onPressedChange={() => setPreset(false)}>Simple</Toggle>
          <Toggle aria-label="Pro mode" pressed={anyProOn} onPressedChange={() => setPreset(true)}>Pro</Toggle>
        </div>
      </div>
      {PRO_FEATURES.map((item) => (
        <div className="setting-row" key={item.key}>
          <div>
            <h3>{item.title}</h3>
            <p>{item.description} <span>{item.whenToUse}</span></p>
          </div>
          <Toggle
            aria-label={item.title}
            pressed={prefs[item.key]}
            onPressedChange={(value) => prefs.set({ [item.key]: value })}
          >
            {prefs[item.key] ? "On" : "Off"}
          </Toggle>
        </div>
      ))}
    </section>
  );
}
