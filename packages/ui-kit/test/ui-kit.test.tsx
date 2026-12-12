import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { Badge, Button, Drawer, Tabs, ThemeProvider, Tooltip } from "../src/index.js";

describe("ui-kit", () => {
  it("ThemeProvider sets theme attribute", () => {
    const { container } = render(<ThemeProvider theme="dark">x</ThemeProvider>);
    expect(container.firstElementChild?.getAttribute("data-lla-theme")).toBe("dark");
  });
  it("Button pressed state and click", () => {
    const f = vi.fn();
    render(<Button pressed onClick={f}>Go</Button>);
    const b = screen.getByRole("button", { name: "Go" });
    expect(b.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(b);
    expect(f).toHaveBeenCalled();
  });
  it("Tabs select + arrow keys", () => {
    const f = vi.fn();
    render(<Tabs tabs={[{ id: "a", label: "A" }, { id: "b", label: "B", badge: 3 }]} value="a" onChange={f} />);
    expect(screen.getByRole("tab", { name: "A" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(screen.getByRole("tablist"), { key: "ArrowRight" });
    expect(f).toHaveBeenCalledWith("b");
    expect(screen.getByText("3")).toBeTruthy();
  });
  it("Drawer renders only when open and closes", () => {
    const f = vi.fn();
    const { rerender } = render(<Drawer open={false} title="T" onClose={f}>body</Drawer>);
    expect(screen.queryByText("body")).toBeNull();
    rerender(<Drawer open title="T" onClose={f}>body</Drawer>);
    fireEvent.click(screen.getByLabelText("Close"));
    expect(f).toHaveBeenCalled();
  });
  it("Tooltip shows on hover; Badge renders", () => {
    render(<Tooltip text="tip"><button>t</button></Tooltip>);
    fireEvent.mouseEnter(screen.getByRole("button").parentElement!);
    expect(screen.getByRole("tooltip").textContent).toBe("tip");
    render(<Badge tone="ok">ok</Badge>);
  });
});
