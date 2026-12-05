import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { Toggle } from "@ui-sdk/react/toggle";
import { useSettingsStore } from "@/store/settings";
import { PaperBrokerConnection } from "@/orbit/PaperBrokerConnection";
import { AgentSettings } from "../agent/AgentSettings";
import { ExperienceSettings } from "../settings/ExperienceSettings";

export default function Settings() {
  const { themeMode, setThemeMode } = useSettingsStore();
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#paper-broker") document.getElementById("paper-broker")?.scrollIntoView({ block: "start" });
  }, [hash]);
  return (
    <div className="workspace-content">
      <div className="screen-heading">
        <h1>Make Orbit yours.</h1>
        <p>Your workspace, your level of detail.</p>
      </div>
      <PaperBrokerConnection />
      <section className="foundation-card settings-card">
        <h2>Appearance</h2>
        <div className="setting-row">
          <div>
            <h3>Theme</h3>
            <p>Concrete light or Warm Graphite dark.</p>
          </div>
          <div className="theme-choices">
            <Toggle aria-label="Concrete light" pressed={themeMode === "light"} onPressedChange={() => setThemeMode("light")}>Concrete</Toggle>
            <Toggle aria-label="Warm Graphite dark" pressed={themeMode === "dark"} onPressedChange={() => setThemeMode("dark")}>Warm Graphite</Toggle>
          </div>
        </div>
      </section>
      <ExperienceSettings />
      <AgentSettings />
    </div>
  );
}
