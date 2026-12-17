import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { BrowserLinkStatus, EngineInfo, LlaBridge } from "../../src/shared/ipc";
import { BrowserConnection } from "../../src/renderer/src/components/BrowserConnection";
import { EngineProvider } from "../../src/renderer/src/lib/engine";

const ID = "b".repeat(32);
const info: EngineInfo = { mode: "real", status: "running", restarts: 0, baseUrl: "http://127.0.0.1:4000" };

function bridge(status: BrowserLinkStatus, install = vi.fn(async (): Promise<BrowserLinkStatus> => status)): LlaBridge {
  return { getBrowserLink: vi.fn(async () => status), installBrowserLink: install } as unknown as LlaBridge;
}

describe("Settings → Browser", () => {
  it("shows the pairing code and engine address for pairing by hand", async () => {
    const b = bridge({ available: true, hosts: [], pairingCode: "654321", engineUrl: "http://127.0.0.1:4000" });
    render(<EngineProvider info={info} bridge={b}><BrowserConnection /></EngineProvider>);
    expect(await screen.findByTestId("pairing-code")).toHaveTextContent("654321");
    expect(screen.getByTestId("engine-url")).toHaveTextContent("http://127.0.0.1:4000");
    expect(screen.getByText(/Not set up yet/)).toBeInTheDocument();
    expect(screen.getByTestId("extension-id")).toHaveTextContent("likjfggeckcdpcncckocadmigfafcjna");
  });

  it("sets up the automatic connection for a pasted extension id", async () => {
    const user = userEvent.setup();
    const done: BrowserLinkStatus = { available: true, hosts: [{ browser: "brave", manifest: "/m", launcherExists: true, extensionIds: [ID] }] };
    const install = vi.fn(async () => done);
    render(<EngineProvider info={info} bridge={bridge({ available: true, hosts: [] }, install)}><BrowserConnection /></EngineProvider>);
    const button = await screen.findByRole("button", { name: "Set up" });
    await user.type(screen.getByLabelText("Extension ID"), "not-an-id");
    expect(button).toBeDisabled();
    await user.clear(screen.getByLabelText("Extension ID"));
    await user.type(screen.getByLabelText("Extension ID"), ID);
    await user.click(button);
    expect(install).toHaveBeenCalledWith(ID);
    await waitFor(() => expect(screen.getByLabelText("Browsers set up")).toHaveTextContent(`Brave: set up for extension ${ID}`));
    expect(screen.getByRole("status")).toHaveTextContent(/Retry connection/);
  });

  it("explains why it is unavailable (mock engine)", async () => {
    render(<EngineProvider info={info} bridge={bridge({ available: false, reason: "The mock engine has no browser connection.", hosts: [] })}><BrowserConnection /></EngineProvider>);
    expect(await screen.findByText("The mock engine has no browser connection.")).toBeInTheDocument();
  });
});

describe("Settings → Browser, custom profile", () => {
  it("names the profile folder of a browser started with --user-data-dir", async () => {
    const host = { browser: "brave", manifest: "/p/NativeMessagingHosts/com.lla.engine.json", launcherExists: true, extensionIds: [ID], profile: "/home/u/.cache/profile" };
    render(<EngineProvider info={info} bridge={bridge({ available: true, hosts: [host] })}><BrowserConnection /></EngineProvider>);
    expect(await screen.findByLabelText("Browsers set up")).toHaveTextContent("Brave (profile /home/u/.cache/profile): set up for extension");
  });
});
