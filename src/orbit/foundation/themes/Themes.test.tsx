import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { themesApi } from "@/services/themesApi";
import type {
  ThemeDetailResponse,
  ThemeHoldsResponse,
  ThemesBoardResponse,
} from "@/types/themes";
import { liveApi } from "../live/api";
import Themes from "../screens/Themes";

vi.mock("../safety", () => ({
  RiskReducingButton: ({ label, onAction, disabled = false }: {
    label: string; onAction: () => void; disabled?: boolean;
  }) => (
    <button type="button" data-agent-hidden="" disabled={disabled} onClick={() => { if (!disabled) onAction(); }}>
      {label}
    </button>
  ),
}));

vi.mock("@/hooks/usePaperBrokerConnection", () => ({
  usePaperBrokerStatus: () => ({
    sidecar: { status: "ready" },
    status: { isError: false, data: { connected: true, account_mode: "paper" } },
  }),
}));

vi.mock("../live/api", () => ({
  liveApi: {
    partialTrim: vi.fn(),
    trimHolding: vi.fn(),
  },
}));

vi.mock("@/services/themesApi", () => ({
  themesApi: {
    board: vi.fn(),
    detail: vi.fn(),
    holds: vi.fn(),
    refresh: vi.fn(),
    createCustom: vi.fn(),
    updateCustom: vi.fn(),
    deleteCustom: vi.fn(),
    updateThresholds: vi.fn(),
  },
}));

const baseThresholds = {
  entry_max_atr: 2.0,
  trim_min_atr: 5.0,
  breadth_floor_pct: 45,
  min_price_usd: 15,
  min_avg_dollar_vol: 25_000_000,
};

const sampleBoard: ThemesBoardResponse = {
  as_of_session: "2026-12-29",
  market_summary: { spy_atr50: 1.4, healthy_themes_pct: 68, tracked_count: 2 },
  thresholds: baseThresholds,
  actionable_hold_count: 1,
  refreshing: false,
  emerging_clusters: [
    { id: "optical", label: "Optical Networking", symbols: ["COHR", "LITE", "CIEN"], avg_rs_percentile: 92, stock_count: 3 },
  ],
  themes: [
    {
      id: "cyber",
      name: "Cybersecurity",
      benchmark_symbol: "CIBR",
      source: "curated",
      category: "Tech",
      rank: 1,
      rs_score: 95,
      rs_1m_pct: 8.2,
      rs_3m_pct: 21.6,
      rs_6m_pct: 32.1,
      weeks_leading: 14,
      weeks_above_sma50: 20,
      breadth_pct: 82,
      group_atr50: 2.3,
      group_pct50: 6.4,
      alert_state: "normal",
      posture_note: "Healthy #1 leader.",
      coverage: "ready",
      constituent_count: 3,
    },
    {
      id: "pending-theme",
      name: "Semiconductors",
      benchmark_symbol: "SMH",
      source: "curated",
      category: "Tech",
      rank: 4,
      rs_score: 70,
      rs_1m_pct: null,
      rs_3m_pct: null,
      rs_6m_pct: null,
      weeks_leading: 0,
      weeks_above_sma50: 0,
      breadth_pct: null,
      group_atr50: null,
      group_pct50: null,
      alert_state: "normal",
      posture_note: "Bars pending.",
      coverage: "pending",
      constituent_count: 2,
    },
  ],
};

const cyberDetail: ThemeDetailResponse = {
  theme: sampleBoard.themes[0],
  missing_symbols: [],
  stocks: [
    {
      symbol: "CRWD",
      conid: 1,
      name: "CrowdStrike",
      rank_in_theme: 1,
      price: 418.4,
      sma50: 399.2,
      sma50_rising: true,
      atr14: 13.7,
      atr_from_sma50: 1.4,
      pct_from_sma50: 4.8,
      stretch_percentile_1y: 42,
      rs_percentile: 97,
      rs_new_high: true,
      stage2_pass: true,
      setup_tag: "Tight base",
      action_signal: "entry_ready",
      held_summary: { shares: 65, trims_logged: 1, remaining_pct_estimate: 65 },
      sparkline: { closes: [390, 400, 410, 418.4], sma50: [385, 390, 395, 399.2] },
      note: "Reset smoothly above rising 50 SMA.",
    },
    {
      symbol: "PANW",
      conid: 2,
      name: "Palo Alto Networks",
      rank_in_theme: 2,
      price: 224.8,
      sma50: 192.3,
      sma50_rising: true,
      atr14: 5.6,
      atr_from_sma50: 5.8,
      pct_from_sma50: 16.9,
      stretch_percentile_1y: 96,
      rs_percentile: 94,
      rs_new_high: true,
      stage2_pass: true,
      setup_tag: "Vertical stretch",
      action_signal: "trim_strength",
      held_summary: null,
      sparkline: { closes: [195, 205, 215, 224.8], sma50: [185, 188, 190, 192.3] },
      note: "Trim 25-35% into strength.",
    },
    {
      symbol: "NET",
      conid: 3,
      name: "Cloudflare",
      rank_in_theme: 3,
      price: 138.9,
      sma50: 124.7,
      sma50_rising: true,
      atr14: 4.58,
      atr_from_sma50: 3.1,
      pct_from_sma50: 11.4,
      stretch_percentile_1y: 65,
      rs_percentile: 93,
      rs_new_high: false,
      stage2_pass: true,
      setup_tag: "Trend",
      action_signal: "hold",
      held_summary: { shares: 70, trims_logged: 0, remaining_pct_estimate: 70 },
      sparkline: { closes: [120, 128, 134, 138.9], sma50: [115, 118, 122, 124.7] },
      note: "Hold quietly.",
    },
  ],
};

const pendingDetail: ThemeDetailResponse = {
  theme: sampleBoard.themes[1],
  stocks: [],
  missing_symbols: ["NVDA", "AVGO"],
};

const sampleHolds: ThemeHoldsResponse = {
  thresholds: baseThresholds,
  items: [
    {
      symbol: "PANW",
      conid: 2,
      theme_id: "cyber",
      theme_name: "Cybersecurity",
      theme_rank: 1,
      theme_weeks_leading: 14,
      theme_breadth_pct: 82,
      shares: 100,
      avg_cost: 180,
      price: 224.8,
      sma50: 192.3,
      atr_from_sma50: 5.8,
      pct_from_sma50: 16.9,
      trims_logged: 0,
      action_signal: "trim_strength",
      guidance: "Trim 30% into strength.",
    },
  ],
};

function renderThemes(openAgentPrompt = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    openAgentPrompt,
    ...render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/themes"]}>
          <Routes>
            <Route element={<Outlet context={{ openAgentPrompt }} />}>
              <Route path="/themes" element={<Themes />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(themesApi.board).mockResolvedValue(sampleBoard);
  vi.mocked(themesApi.detail).mockImplementation(async (id) =>
    id === "pending-theme" ? pendingDetail : cyberDetail,
  );
  vi.mocked(themesApi.holds).mockResolvedValue(sampleHolds);
  vi.mocked(liveApi.trimHolding).mockResolvedValue({
    conid: 101,
    symbol: "CRWD",
    trimmed_quantity: "3",
    surviving_quantity: "7",
  });
  vi.mocked(liveApi.partialTrim).mockResolvedValue({
    plan_id: "plan-1",
    trimmed_quantity: "3",
    surviving_quantity: "7",
    resized_stops: [],
    protection_status: "pending_reconcile",
  });
  vi.mocked(themesApi.createCustom).mockResolvedValue({
    id: "custom-optical",
    name: "Optical Networking",
    benchmark_symbol: null,
    symbols: ["COHR", "LITE", "CIEN"],
    created_at: "2026-12-29T00:00:00Z",
    updated_at: "2026-12-29T00:00:00Z",
  });
  vi.mocked(themesApi.updateThresholds).mockResolvedValue({ ...baseThresholds, trim_min_atr: 5.5 });
});

afterEach(() => {
  cleanup();
});

describe("Themes screen", () => {
  it("renders board rail, header stats, quiet hold text, and actionable badges", async () => {
    renderThemes();
    expect(await screen.findByRole("heading", { name: "Cybersecurity" })).toBeInTheDocument();
    expect(screen.getByText("14w in Top 5")).toBeInTheDocument();
    expect(screen.getByText(/SPY \+1.4 ATR above 50 SMA/)).toBeInTheDocument();

    expect((await screen.findAllByText("Entry Ready")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Trim Strength")).toHaveClass("theme-badge");
    const holdLabel = screen.getByText("Hold core");
    expect(holdLabel).toHaveClass("theme-action-muted");
    expect(holdLabel).not.toHaveClass("theme-badge");
  });

  it("filters stocks and supports live Trim 30% on held stocks and asking the Agent", async () => {
    const openAgentPrompt = vi.fn();
    renderThemes(openAgentPrompt);
    await screen.findByRole("heading", { name: "Cybersecurity" });
    await screen.findByText("NET");

    fireEvent.click(screen.getByRole("button", { name: "Actionable only" }));
    expect(screen.queryByText("NET")).not.toBeInTheDocument();
    expect(screen.getAllByText("CRWD").length).toBeGreaterThanOrEqual(1);

    const trimBtn = screen.getByRole("button", { name: "Trim 30%" });
    expect(trimBtn).toBeEnabled();
    expect(trimBtn).toHaveAttribute("data-agent-hidden", "");
    fireEvent.click(trimBtn);
    await waitFor(() => {
      expect(liveApi.trimHolding).toHaveBeenCalledWith(1, "0.30");
    });

    fireEvent.click(screen.getByRole("button", { name: "Ask Agent" }));
    expect(openAgentPrompt).toHaveBeenCalledWith(
      expect.stringContaining("CRWD"),
      expect.objectContaining({ replace: true, ticker: "CRWD" }),
    );
  });

  it("shows pending TWS refresh prompt for uncached themes", async () => {
    renderThemes();
    await screen.findByRole("heading", { name: "Cybersecurity" });
    fireEvent.click(screen.getByRole("button", { name: /Semiconductors/ }));
    expect(await screen.findByText(/Market bars are missing for 2 symbols/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh Bars (TWS)" })).toBeInTheDocument();
  });

  it("opens custom theme modal pre-filled from emerging cluster and submits", async () => {
    renderThemes();
    await screen.findByRole("heading", { name: "Cybersecurity" });
    fireEvent.click(screen.getByRole("button", { name: "+ Track" }));
    expect(screen.getByDisplayValue("Optical Networking")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Create Theme" }));
    await waitFor(() => {
      expect(themesApi.createCustom).toHaveBeenCalledWith({
        name: "Optical Networking",
        benchmark_symbol: null,
        symbols: ["COHR", "LITE", "CIEN"],
      });
    });
  });

  it("switches to My Holds and Thresholds tabs cleanly", async () => {
    renderThemes();
    await screen.findByRole("heading", { name: "Cybersecurity" });

    fireEvent.click(screen.getByRole("button", { name: /My Holds/ }));
    expect(await screen.findByRole("button", { name: "Trim 30%" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Thresholds" }));
    const slider = await screen.findByLabelText(/partial trim trigger/i);
    fireEvent.change(slider, { target: { value: "5.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save thresholds" }));
    await waitFor(() => {
      expect(themesApi.updateThresholds).toHaveBeenCalledWith(
        expect.objectContaining({ trim_min_atr: 5.5 }),
      );
    });
  });
});
