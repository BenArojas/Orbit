import { Toggle } from "@ui-sdk/react/toggle";
import { useSettingsStore } from "@/store/settings";
import { useFoundationPreferences } from "../preferences";
import { GatewayStatusPill } from "@/orbit/GatewayStatusPill";

export default function Settings() {
  const { themeMode, setThemeMode } = useSettingsStore();
  const { proDetails, sharePositions, set } = useFoundationPreferences();
  return <div className="workspace-content"><div className="screen-heading"><h1>Make Orbit yours.</h1><p>Your workspace, your level of detail.</p></div>
    <section className="foundation-card settings-card" data-agent-hidden><h2>Paper Gateway</h2>
      <GatewayStatusPill />
      <p>Connect IB Gateway or TWS paper, then return to Ideas and refresh the market and candidate pool.</p>
    </section>
    <section className="foundation-card settings-card"><h2>Appearance</h2>
      <div className="setting-row"><div><h3>Theme</h3><p>Concrete light or Warm Graphite dark.</p></div>
        <div className="theme-choices"><Toggle aria-label="Concrete light" pressed={themeMode === "light"} onPressedChange={() => setThemeMode("light")}>Concrete</Toggle>
          <Toggle aria-label="Warm Graphite dark" pressed={themeMode === "dark"} onPressedChange={() => setThemeMode("dark")}>Warm Graphite</Toggle></div></div>
      <div className="setting-row"><div><h3>Pro details</h3><p>Show technical details alongside plain-English decisions.</p></div>
        <Toggle aria-label="Show pro details" pressed={proDetails} onPressedChange={(value) => set({ proDetails: value })}>{proDetails ? "On" : "Off"}</Toggle></div>
    </section>
    <section className="foundation-card settings-card" data-agent-hidden=""><h2>Agent and privacy</h2>
      <div className="setting-row"><div><h3>Share positions with the model</h3><p>When a provider is connected, sharing permits sending holdings and P&amp;L. The provider’s terms apply. Account numbers and credentials stay private.</p></div>
        <Toggle aria-label="Share positions with the model" pressed={sharePositions} onPressedChange={(value) => set({ sharePositions: value })}>{sharePositions ? "On" : "Off"}</Toggle></div>
      <p>No provider is connected. Nothing is sent. API-key setup arrives in the agent phase.</p>
    </section>
  </div>;
}
