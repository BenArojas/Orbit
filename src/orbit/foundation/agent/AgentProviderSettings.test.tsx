import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "@/services/agentApi";
import type { AgentModelCatalog, AgentSettings as AgentSettingsValue, AgentStatus } from "@/types/agent";
import { AgentProviderSettings } from "./AgentProviderSettings";
import { AgentSettings } from "./AgentSettings";

function makeStatus(overrides: Partial<AgentStatus> = {}, model: string | null = null): AgentStatus {
  return {
    settings: {
      share_positions: false,
      memory_level: 1,
      connection: { provider: "openai", model, custom_images: false, custom_tools: false },
    },
    credential: "missing",
    credentials: { openai: "missing", openrouter: "missing", vercel: "missing" },
    supports_images: true,
    supports_tools: true,
    memory: [],
    cli_available: false,
    ...overrides,
  };
}

function submitTrusted(form: HTMLFormElement) {
  const propsKey = Object.keys(form).find((key) => key.startsWith("__reactProps$"));
  if (!propsKey) throw new Error("React props missing on form element");
  const props = (form as unknown as Record<string, { onSubmit?: (event: unknown) => void }>)[propsKey];
  act(() => {
    props.onSubmit?.({ preventDefault() {}, nativeEvent: { isTrusted: true } });
  });
}

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("AgentProviderSettings readiness and explicit migration", () => {
  it("shows a retiring notice with unverified-candidate disclosure and never migrates automatically", () => {
    const modelsSpy = vi.spyOn(agentApi, "models");
    const onSave = vi.fn();
    const status = makeStatus({
      readiness: {
        effective_model: "gpt-4.1-mini",
        state: "retiring",
        retirement_date: "2027-01-14",
        replacement_candidate: "gpt-6-luna",
      },
    }, "gpt-4.1-mini");

    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={onSave} />);

    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("gpt-4.1-mini");
    expect(notice).toHaveTextContent("2027-01-14");
    expect(notice).toHaveTextContent("gpt-6-luna");
    expect(notice).toHaveTextContent(/not yet been verified/i);
    expect(modelsSpy).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();

    const saveButton = screen.getByRole("button", { name: "Save provider and model" });
    expect(saveButton).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Select gpt-6-luna" }));
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Custom model ID")).toHaveValue("gpt-6-luna");
    expect(screen.getByLabelText("Enable screenshots")).not.toBeChecked();
    expect(screen.getByLabelText("Enable market quote tool")).not.toBeChecked();
    expect(saveButton).toBeEnabled();

    const form = screen.getByRole("form", { name: "Provider and model" }) as HTMLFormElement;
    fireEvent.submit(form);
    expect(onSave).not.toHaveBeenCalled();

    submitTrusted(form);
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledWith({
      provider: "openai",
      model: "gpt-6-luna",
      custom_images: false,
      custom_tools: false,
    });
  });

  it("hides the OpenAI candidate shortcut when drafting another provider so the provider cannot revert", () => {
    const status = makeStatus({
      readiness: {
        effective_model: "gpt-4.1-mini",
        state: "retiring",
        retirement_date: "2027-01-14",
        replacement_candidate: "gpt-6-luna",
      },
    }, "gpt-4.1-mini");
    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Select gpt-6-luna" })).toBeVisible();
    const providerSelect = screen.getByLabelText("Agent provider");
    fireEvent.change(providerSelect, { target: { value: "openrouter" } });
    expect(providerSelect).toHaveValue("openrouter");
    expect(screen.queryByRole("button", { name: "Select gpt-6-luna" })).toBeNull();

    fireEvent.change(providerSelect, { target: { value: "openai" } });
    expect(screen.getByRole("button", { name: "Select gpt-6-luna" })).toBeVisible();
  });

  it("keeps custom choices quiet when catalog is absent and readiness is unknown", () => {
    const modelsSpy = vi.spyOn(agentApi, "models");
    const status = makeStatus({
      settings: {
        share_positions: true,
        memory_level: 1,
        connection: { provider: "openrouter", model: "google/gemini-2.5-flash", custom_images: false, custom_tools: false },
      },
      supports_images: false,
      supports_tools: false,
      readiness: {
        effective_model: "google/gemini-2.5-flash",
        state: "unknown",
        retirement_date: null,
        replacement_candidate: null,
      },
    });

    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={vi.fn()} />);

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByLabelText("Custom model ID")).toHaveValue("google/gemini-2.5-flash");
    expect(screen.getByRole("button", { name: "Save provider and model" })).toBeDisabled();
    expect(modelsSpy).not.toHaveBeenCalled();
  });

  it("warns on unsupported and retired active models without altering the saved selection", () => {
    const unsupported = makeStatus({
      settings: {
        share_positions: false,
        memory_level: 1,
        connection: { provider: "openai", model: "text-embedding-3-large", custom_images: false, custom_tools: false },
      },
      supports_images: false,
      supports_tools: false,
      readiness: {
        effective_model: "text-embedding-3-large",
        state: "unavailable",
        retirement_date: null,
        replacement_candidate: null,
      },
    });

    const { rerender } = renderWithQuery(<AgentProviderSettings status={unsupported} pending={false} onSave={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("text-embedding-3-large is unavailable");
    expect(screen.queryByRole("button", { name: /^Select / })).toBeNull();
    expect(screen.getByLabelText("Custom model ID")).toHaveValue("text-embedding-3-large");

    const retired = makeStatus({
      settings: {
        share_positions: false,
        memory_level: 1,
        connection: { provider: "openai", model: "gpt-4.1-nano", custom_images: false, custom_tools: false },
      },
      readiness: {
        effective_model: "gpt-4.1-nano",
        state: "unavailable",
        retirement_date: "2026-10-23",
        replacement_candidate: "gpt-6-luna",
      },
    });
    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AgentProviderSettings key="retired" status={retired} pending={false} onSave={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("retired on 2026-10-23");
    expect(screen.getByRole("button", { name: "Select gpt-6-luna" })).toBeEnabled();
  });

  it("disables expired gateway models and warns on retiring gateway models in the picker", async () => {
    const status = makeStatus({
      credential: "configured",
      credentials: { openai: "missing", openrouter: "configured", vercel: "missing" },
      settings: {
        share_positions: false,
        memory_level: 1,
        connection: { provider: "openrouter", model: "acme/expired-chat", custom_images: false, custom_tools: false },
      },
      readiness: {
        effective_model: "acme/expired-chat",
        state: "unknown",
        retirement_date: null,
        replacement_candidate: null,
      },
    });
    const catalog: AgentModelCatalog = {
      provider: "openrouter",
      items: [
        { id: "acme/expired-chat", label: "Expired Chat", compatibility: "compatible", retirement_date: "2026-10-01" },
        { id: "acme/retiring-chat", label: "Retiring Chat", compatibility: "compatible", retirement_date: "2099-06-01" },
      ],
    };
    vi.spyOn(agentApi, "models").mockResolvedValue(catalog);

    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={vi.fn()} />);
    expect(screen.queryByRole("status")).toBeNull();

    fireEvent.click(screen.getByRole("combobox", { name: /^Model / }));
    const expiredOption = await screen.findByRole("option", { name: /Expired Chat/ });
    expect(expiredOption).toHaveAttribute("aria-disabled", "true");
    expect(expiredOption).toHaveTextContent(/retired on 2026-10-01/i);
    expect(screen.getByRole("option", { name: /Retiring Chat/ })).toHaveTextContent("Retiring 2099-06-01");
    expect(screen.getByText(/Active model acme\/expired-chat retired on 2026-10-01/)).toBeVisible();

    fireEvent.click(screen.getByRole("option", { name: /Retiring Chat/ }));
    expect(screen.getByText(/Selected model acme\/retiring-chat is scheduled to retire on 2099-06-01/)).toBeVisible();
  });

  it("resets position sharing when explicitly picking a replacement model in AgentSettings", async () => {
    const initial = makeStatus({
      credential: "configured",
      credentials: { openai: "configured", openrouter: "missing", vercel: "missing" },
      settings: {
        share_positions: true,
        memory_level: 1,
        connection: { provider: "openai", model: "gpt-4.1-mini", custom_images: false, custom_tools: false },
      },
      readiness: {
        effective_model: "gpt-4.1-mini",
        state: "retiring",
        retirement_date: "2027-01-14",
        replacement_candidate: "gpt-6-luna",
      },
    });
    const catalog: AgentModelCatalog = {
      provider: "openai",
      items: [
        { id: "gpt-4.1-mini", label: "GPT-4.1 Mini", compatibility: "unknown" },
        { id: "gpt-6-luna", label: "GPT-6 Luna", compatibility: "unknown" },
        { id: "text-embedding-3-large", label: "Embedding", compatibility: "incompatible", reason: "No text chat." },
      ],
    };
    vi.spyOn(agentApi, "status").mockResolvedValue(initial);
    const modelsSpy = vi.spyOn(agentApi, "models").mockResolvedValue(catalog);
    const saveSpy = vi.spyOn(agentApi, "settings").mockImplementation(async (value: AgentSettingsValue) => value);

    renderWithQuery(<AgentSettings />);

    expect(await screen.findByText(/scheduled to retire on 2027-01-14/)).toBeVisible();
    expect(modelsSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("combobox", { name: /^Model / }));
    expect(await screen.findByRole("option", { name: /Embedding/ })).toHaveAttribute("aria-disabled", "true");
    const option = screen.getByRole("option", { name: /GPT-6 Luna/ });
    fireEvent.click(option);
    expect(saveSpy).not.toHaveBeenCalled();

    submitTrusted(screen.getByRole("form", { name: "Provider and model" }) as HTMLFormElement);
    await waitFor(() => expect(saveSpy).toHaveBeenCalledTimes(1));
    expect(saveSpy).toHaveBeenCalledWith({
      share_positions: false,
      memory_level: 1,
      connection: { provider: "openai", model: null, custom_images: false, custom_tools: false },
    });
  });

  it("renders no notice when readiness is omitted or available", () => {
    const { rerender } = renderWithQuery(
      <AgentProviderSettings status={makeStatus()} pending={false} onSave={vi.fn()} />,
    );
    expect(screen.queryByRole("status")).toBeNull();
    const available = makeStatus({
      readiness: { effective_model: "gpt-6-luna", state: "available", retirement_date: null, replacement_candidate: null },
    });
    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AgentProviderSettings status={available} pending={false} onSave={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("blocks offline built-in and typed retired selections without applying OpenAI dates to gateways", async () => {
    const status = makeStatus({model_policy: {
      openai_retirements: {"gpt-4.1-nano": "2026-10-23"}, non_chat_prefixes: ["text-embedding-"],
    }});
    const save = vi.fn();
    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={save} />);
    const picker = screen.getByRole("combobox", {name: /^Model /});
    fireEvent.click(picker);
    expect(await screen.findByRole("option", {name: /GPT-4.1 Nano/})).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("option", {name: /Enter custom model ID/}));
    const input = await screen.findByLabelText("Custom model ID");
    const button = screen.getByRole("button", {name: "Save provider and model"});
    for (const model of ["gpt-4.1-nano", "text-embedding-3-large"]) {
      fireEvent.change(input, {target: {value: model}});
      expect(button).toBeDisabled();
      submitTrusted(screen.getByRole("form", { name: "Provider and model" }) as HTMLFormElement);
      expect(save).not.toHaveBeenCalled();
    }
    fireEvent.change(screen.getByLabelText("Agent provider"), {target: {value: "vercel"}});
    fireEvent.click(await screen.findByRole("combobox", {name: /^Model /}));
    expect(await screen.findByRole("option", {name: /GPT-4.1 Nano/})).not.toHaveAttribute("aria-disabled", "true");
  });

  it("uses the real default ID and honors an earlier retirement in the user-loaded catalog", async () => {
    const status = makeStatus({ credential: "configured",
      credentials: {openai:"configured", vercel:"missing", openrouter:"missing"},
      readiness: {effective_model:"gpt-6-luna",state:"retiring",retirement_date:"2099-01-01",replacement_candidate:null},
    });
    vi.spyOn(agentApi, "models").mockResolvedValue({provider:"openai",items:[
      {id:"gpt-6-luna",label:"GPT-6 Luna",compatibility:"incompatible",retirement_date:"2025-01-01"},
    ]});
    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={vi.fn()} />);
    fireEvent.click(screen.getByRole("combobox",{name:/^Model /}));
    expect(await screen.findByText(/Active model gpt-6-luna retired on 2025-01-01/)).toBeVisible();
    expect(screen.getByRole("option",{name:/Provider default/})).toHaveAttribute("aria-disabled","true");
  });

  it("keeps an incompatibility separate from a future retirement date", async () => {
    const status = makeStatus({ credential: "configured",
      credentials: {openai:"configured", vercel:"missing", openrouter:"missing"},
      readiness: {effective_model:"gpt-6-luna",state:"retiring",retirement_date:"2099-01-01",replacement_candidate:null},
    });
    vi.spyOn(agentApi, "models").mockResolvedValue({provider:"openai",items:[
      {id:"gpt-6-luna",label:"GPT-6 Luna",compatibility:"incompatible",retirement_date:"2099-01-01"},
    ]});
    renderWithQuery(<AgentProviderSettings status={status} pending={false} onSave={vi.fn()} />);
    fireEvent.click(screen.getByRole("combobox",{name:/^Model /}));
    expect(await screen.findByText(/Active model gpt-6-luna is unavailable/)).toBeVisible();
    expect(screen.queryByText(/retired on 2099/)).toBeNull();
    expect(screen.getByText("Screenshots off")).toBeVisible();
  });
});
