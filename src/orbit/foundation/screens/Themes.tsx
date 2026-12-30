import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { usePaperBrokerStatus } from "@/hooks/usePaperBrokerConnection";
import type {
  CustomThemePayload,
  EmergingCluster,
  ThemeHoldItem,
  ThemesBoardResponse,
  ThemeStockRow,
  ThemeSummary,
  ThemeThresholds,
} from "@/types/themes";
import type { AgentShellOutletContext } from "../agent/useAgentCoaching";
import { useAgentWorkspaceTicker } from "../agent/useAgentWorkspaceTicker";
import { CreateThemeModal, type CustomThemeInitialValues } from "../themes/CreateThemeModal";
import { formatSignedAtr } from "../themes/domain/themeFormatters";
import { StockDetailPanel } from "../themes/StockDetailPanel";
import { ThemeHeader } from "../themes/ThemeHeader";
import { ThemeHoldsTable } from "../themes/ThemeHoldsTable";
import { ThemeRail } from "../themes/ThemeRail";
import {
  filterThemeStocks,
  ThemeStocksTable,
  type StockFilterMode,
} from "../themes/ThemeStocksTable";
import { ThemeThresholdsPanel } from "../themes/ThemeThresholdsPanel";
import {
  useThemeDetail,
  useThemeHolds,
  useThemesBoard,
  useThemesMutations,
} from "../themes/useThemesWorkspace";
import "../themes/themes.css";

type ThemesTab = "board" | "holds" | "thresholds";

interface NoticeState {
  text: string;
  tone: "neutral" | "down";
}

function ThemesSubBar({
  tab,
  board,
  refreshing,
  onTab,
  onRefreshAll,
}: {
  tab: ThemesTab;
  board: ThemesBoardResponse;
  refreshing: boolean;
  onTab: (tab: ThemesTab) => void;
  onRefreshAll: () => void;
}) {
  const spyAtr = board.market_summary.spy_atr50;
  const spyText = spyAtr === null ? "SPY pending" : `SPY ${formatSignedAtr(spyAtr)} above 50 SMA`;
  const healthyText = `${Math.round(board.market_summary.healthy_themes_pct)}% themes healthy`;
  const actionCount = board.actionable_hold_count;

  return (
    <div className="themes-subbar">
      <nav className="themes-tabs" aria-label="Themes views">
        <button type="button" className="themes-tab" aria-current={tab === "board" ? "page" : undefined} onClick={() => onTab("board")}>
          Themes
        </button>
        <button type="button" className="themes-tab" aria-current={tab === "holds" ? "page" : undefined} onClick={() => onTab("holds")}>
          My Holds{actionCount > 0 && <span className="themes-tab-count">({actionCount})</span>}
        </button>
        <button type="button" className="themes-tab" aria-current={tab === "thresholds" ? "page" : undefined} onClick={() => onTab("thresholds")}>
          Thresholds
        </button>
      </nav>
      <div className="themes-market-meta themes-tabular">
        <span>{spyText}</span>
        <span>·</span>
        <span>{healthyText}</span>
        <button type="button" className="themes-quiet-btn" disabled={refreshing} onClick={onRefreshAll}>
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
      </div>
    </div>
  );
}

function ThemesNotice({ notice, onClose }: { notice: NoticeState; onClose: () => void }) {
  return (
    <div className="themes-notice" data-tone={notice.tone} role="status">
      <span>{notice.text}</span>
      <button type="button" className="themes-link-btn" onClick={onClose}>
        Close
      </button>
    </div>
  );
}

function buildAskPrompt(stock: ThemeStockRow, themeName: string): string {
  return `Analyze ${stock.symbol} inside the ${themeName} theme. It is at $${stock.price.toFixed(2)}, ${formatSignedAtr(stock.atr_from_sma50)} from its 50 SMA ($${stock.sma50.toFixed(2)}), RS ${Math.round(stock.rs_percentile)}. Should I enter, hold core, trim partial, or exit?`;
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return fallback;
}

function ThemeBoardView({
  board,
  selectedThemeId,
  selectedSymbol,
  filter,
  brokerConnected,
  refreshing,
  trimming,
  onSelectTheme,
  onSelectStock,
  onFilterChange,
  onRefreshTheme,
  onTrackCluster,
  onOpenCreate,
  onEditCustom,
  onDeleteCustom,
  onLiveTrim,
  onAskAgent,
}: {
  board: ThemesBoardResponse;
  selectedThemeId: string | null;
  selectedSymbol: string | null;
  filter: StockFilterMode;
  brokerConnected: boolean;
  refreshing: boolean;
  trimming: boolean;
  onSelectTheme: (id: string) => void;
  onSelectStock: (symbol: string) => void;
  onFilterChange: (filter: StockFilterMode) => void;
  onRefreshTheme: (themeId: string) => void;
  onTrackCluster: (cluster: EmergingCluster) => void;
  onOpenCreate: () => void;
  onEditCustom: (theme: ThemeSummary, symbols: string[]) => void;
  onDeleteCustom: (theme: ThemeSummary) => void;
  onLiveTrim: (stock: ThemeStockRow) => void;
  onAskAgent: (stock: ThemeStockRow, themeName: string) => void;
}) {
  const detail = useThemeDetail(selectedThemeId);
  const activeTheme = detail.data?.theme ?? board.themes.find((item) => item.id === selectedThemeId) ?? null;
  const stocks = detail.data?.stocks ?? [];
  const missingSymbols = detail.data?.missing_symbols ?? [];
  const visible = filterThemeStocks(stocks, filter);
  const activeStock = visible.find((item) => item.symbol === selectedSymbol) ?? visible[0] ?? null;
  const editSymbols = [...stocks.map((item) => item.symbol), ...missingSymbols];
  useAgentWorkspaceTicker(activeStock?.symbol ?? null);

  return (
    <div className="themes-board-grid">
      <ThemeRail
        themes={board.themes}
        selectedThemeId={selectedThemeId}
        emergingClusters={board.emerging_clusters}
        onSelect={onSelectTheme}
        onTrackCluster={onTrackCluster}
        onOpenCreate={onOpenCreate}
      />
      <div className="themes-right-stack">
        {activeTheme ? (
          <>
            <ThemeHeader
              theme={activeTheme}
              refreshing={refreshing}
              onRefreshTheme={onRefreshTheme}
              onEditCustom={(theme) => onEditCustom(theme, editSymbols)}
              onDeleteCustom={onDeleteCustom}
            />
            <ThemeStocksTable
              stocks={stocks}
              coverage={activeTheme.coverage}
              missingSymbols={missingSymbols}
              thresholds={board.thresholds}
              filter={filter}
              selectedSymbol={activeStock?.symbol ?? null}
              refreshing={refreshing}
              loading={detail.isLoading}
              onFilterChange={onFilterChange}
              onSelectStock={onSelectStock}
              onRefreshTheme={() => onRefreshTheme(activeTheme.id)}
            />
            {activeStock && (
              <StockDetailPanel
                stock={activeStock}
                themeName={activeTheme.name}
                coverage={activeTheme.coverage}
                thresholds={board.thresholds}
                brokerConnected={brokerConnected}
                trimming={trimming}
                refreshing={refreshing}
                onLiveTrim={onLiveTrim}
                onAskAgent={onAskAgent}
                onRefresh={() => onRefreshTheme(activeTheme.id)}
              />
            )}
          </>
        ) : (
          <div className="themes-panel themes-empty">
            <p>Select a theme to inspect its leading stocks.</p>
          </div>
        )}
      </div>
    </div>
  );
}

function useThemesScreenState(themes: ThemeSummary[]) {
  const [tab, setTab] = useState<ThemesTab>("board");
  const [selectedThemeId, setSelectedThemeId] = useState<string | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [filter, setFilter] = useState<StockFilterMode>("all");
  const [notice, setNotice] = useState<NoticeState | null>(null);
  const [modalInitial, setModalInitial] = useState<CustomThemeInitialValues | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  useEffect(() => {
    if (!themes.length) return;
    if (!selectedThemeId || !themes.some((item) => item.id === selectedThemeId)) {
      setSelectedThemeId(themes[0].id);
    }
  }, [themes, selectedThemeId]);

  return {
    tab, setTab, selectedThemeId, setSelectedThemeId,
    selectedSymbol, setSelectedSymbol, filter, setFilter,
    notice, setNotice, modalInitial, setModalInitial, modalOpen, setModalOpen,
  };
}

function ThemesBody({
  board,
  state,
}: {
  board: ThemesBoardResponse;
  state: ReturnType<typeof useThemesScreenState>;
}) {
  const mutations = useThemesMutations();
  const holds = useThemeHolds(state.tab === "holds");
  const { status: broker } = usePaperBrokerStatus();
  const brokerConnected = !broker.isError && broker.data?.connected === true;
  const { openAgentPrompt } = useOutletContext<AgentShellOutletContext | undefined>() ?? {};
  const refreshing = board.refreshing || mutations.refresh.isPending;

  const notify = (text: string, tone: "neutral" | "down" = "neutral") => state.setNotice({ text, tone });
  const handleRefresh = (themeId?: string) => {
    mutations.refresh.mutate(themeId, {
      onSuccess: () => notify(themeId ? "Theme bars refreshed." : "Market theme bars refreshed."),
      onError: (err) => notify(errorMessage(err, "Refresh failed. Check TWS connection."), "down"),
    });
  };
  const handleLiveTrim = (symbol: string, conid: number | null, planId: string | null) => {
    mutations.liveTrim.mutate(
      { symbol, conid, planId, fraction: "0.30" },
      {
        onSuccess: (res) =>
          notify(`Submitted 30% live trim on ${res.symbol} (${res.trimmed_quantity} sh; ${res.surviving_quantity} sh remaining).`),
        onError: (err) => notify(errorMessage(err, "Could not submit live trim."), "down"),
      },
    );
  };
  const handleSaveTheme = (payload: CustomThemePayload, editId?: string) => {
    const onDone = (name: string) => {
      state.setModalOpen(false);
      notify(editId ? `Updated custom theme ${name}.` : `Created custom theme ${name}.`);
    };
    const onErr = (err: unknown) => notify(errorMessage(err, "Could not save custom theme."), "down");
    if (editId) {
      mutations.updateCustom.mutate({ id: editId, payload }, { onSuccess: (rec) => onDone(rec.name), onError: onErr });
      return;
    }
    mutations.createCustom.mutate(payload, {
      onSuccess: (rec) => {
        state.setSelectedThemeId(rec.id);
        onDone(rec.name);
      },
      onError: onErr,
    });
  };
  const handleDeleteTheme = (theme: ThemeSummary) => {
    mutations.deleteCustom.mutate(theme.id, {
      onSuccess: () => notify(`Deleted custom theme ${theme.name}.`),
      onError: (err) => notify(errorMessage(err, "Could not delete custom theme."), "down"),
    });
  };
  const handleSaveThresholds = (next: ThemeThresholds) => {
    mutations.updateThresholds.mutate(next, {
      onSuccess: () => notify("Updated theme extension and breadth thresholds."),
      onError: (err) => notify(errorMessage(err, "Could not update thresholds."), "down"),
    });
  };
  const handleInspectHold = (item: ThemeHoldItem) => {
    if (item.theme_id) state.setSelectedThemeId(item.theme_id);
    state.setSelectedSymbol(item.symbol);
    state.setTab("board");
  };
  const openModal = (initial: CustomThemeInitialValues | null) => {
    state.setModalInitial(initial);
    state.setModalOpen(true);
  };
  const handleAskAgent = (stock: ThemeStockRow, themeName: string) => {
    if (openAgentPrompt) {
      openAgentPrompt(buildAskPrompt(stock, themeName), { replace: true, ticker: stock.symbol });
    } else {
      notify(`Agent dock unavailable for ${stock.symbol}.`);
    }
  };

  return (
    <div className="workspace-content themes-workspace">
      <ThemesSubBar tab={state.tab} board={board} refreshing={refreshing} onTab={state.setTab} onRefreshAll={() => handleRefresh()} />
      {state.notice && <ThemesNotice notice={state.notice} onClose={() => state.setNotice(null)} />}
      {state.tab === "board" && (
        <ThemeBoardView
          board={board}
          selectedThemeId={state.selectedThemeId}
          selectedSymbol={state.selectedSymbol}
          filter={state.filter}
          brokerConnected={brokerConnected}
          refreshing={refreshing}
          trimming={mutations.liveTrim.isPending}
          onSelectTheme={(id) => { state.setSelectedThemeId(id); state.setSelectedSymbol(null); }}
          onSelectStock={state.setSelectedSymbol}
          onFilterChange={state.setFilter}
          onRefreshTheme={(id) => handleRefresh(id)}
          onTrackCluster={(cluster) => openModal({ name: cluster.label, benchmark_symbol: null, symbols: cluster.symbols })}
          onOpenCreate={() => openModal(null)}
          onEditCustom={(theme, symbols) => openModal({ id: theme.id, name: theme.name, benchmark_symbol: theme.benchmark_symbol, symbols })}
          onDeleteCustom={handleDeleteTheme}
          onLiveTrim={(stock) => handleLiveTrim(stock.symbol, stock.conid, stock.held_summary?.plan_id ?? null)}
          onAskAgent={handleAskAgent}
        />
      )}
      {state.tab === "holds" && (
        <ThemeHoldsTable
          items={holds.data?.items ?? []}
          thresholds={holds.data?.thresholds ?? board.thresholds}
          brokerConnected={brokerConnected}
          loading={holds.isLoading}
          trimmingSymbol={mutations.liveTrim.isPending ? (mutations.liveTrim.variables?.symbol ?? null) : null}
          onTrim={(item) => handleLiveTrim(item.symbol, item.conid, item.plan_id ?? null)}
          onInspect={handleInspectHold}
        />
      )}
      {state.tab === "thresholds" && (
        <ThemeThresholdsPanel thresholds={board.thresholds} saving={mutations.updateThresholds.isPending} onSave={handleSaveThresholds} />
      )}
      <CreateThemeModal
        open={state.modalOpen}
        initial={state.modalInitial}
        saving={mutations.createCustom.isPending || mutations.updateCustom.isPending}
        onClose={() => state.setModalOpen(false)}
        onSubmit={handleSaveTheme}
      />
    </div>
  );
}

export default function Themes() {
  const board = useThemesBoard();
  const state = useThemesScreenState(board.data?.themes ?? []);

  if (board.isLoading) {
    return (
      <div className="workspace-content themes-workspace">
        <div className="themes-panel themes-empty"><p>Loading market themes…</p></div>
      </div>
    );
  }
  if (board.isError || !board.data) {
    return (
      <div className="workspace-content themes-workspace">
        <div className="themes-panel themes-empty">
          <p>{errorMessage(board.error, "Could not load themes.")}</p>
          <button type="button" className="themes-primary-btn" onClick={() => void board.refetch()}>
            Retry
          </button>
        </div>
      </div>
    );
  }
  return <ThemesBody board={board.data} state={state} />;
}
