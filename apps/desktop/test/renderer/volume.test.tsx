import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { VolumeControl } from "../../src/renderer/src/components/VolumeControl";
import { getVolume, installVolume, setVolume } from "../../src/renderer/src/lib/volume";

describe("app volume", () => {
  it("applies to media as it plays, follows a media element's own control, and the slider sets it", () => {
    installVolume();
    setVolume(0.4);
    const a = document.createElement("audio");
    document.body.appendChild(a);
    a.dispatchEvent(new Event("play"));
    expect(a.volume).toBeCloseTo(0.4);
    a.volume = 0.7;
    a.dispatchEvent(new Event("volumechange"));
    expect(getVolume()).toBeCloseTo(0.7);
    render(<VolumeControl />);
    fireEvent.change(screen.getByTestId("volume"), { target: { value: "25" } });
    expect(getVolume()).toBeCloseTo(0.25);
    expect(a.volume).toBeCloseTo(0.25);
    fireEvent.click(screen.getByRole("button", { name: "Mute" }));
    expect(getVolume()).toBe(0);
    a.remove();
  });
});
