import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { ToastProvider, useToast } from "./Toast";

let toast;
function Grab() { toast = useToast(); return null; }
function setup() { return render(<ToastProvider><Grab /></ToastProvider>); }

describe("Toast", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("shows success/info politely and errors as alerts, stacked", () => {
    setup();
    act(() => { toast.success("Saved"); toast.info("FYI"); toast.error("Broke"); });
    expect(screen.getByText("Saved")).toBeInTheDocument();
    expect(screen.getByText("FYI")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Broke");
    expect(screen.getByText("Saved").closest('[role="status"]')).toHaveAttribute("aria-live", "polite");
  });

  it("is a named region, and can offer one button that also closes it", () => {
    setup();
    const go = vi.fn();
    act(() => { toast.info("Marked as blocked.", { label: "See Protection", onClick: go }); });
    expect(screen.getByRole("region", { name: "Notifications" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "See Protection" }));
    expect(go).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Marked as blocked.")).not.toBeInTheDocument();
  });

  it("auto-hides after about five seconds", () => {
    setup();
    act(() => { toast.success("Saved"); });
    act(() => { vi.advanceTimersByTime(4900); });
    expect(screen.getByText("Saved")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("pauses while hovered and can be dismissed", () => {
    setup();
    act(() => { toast.error("Oops"); });
    const region = screen.getByRole("region", { name: "Notifications" });
    fireEvent.mouseEnter(region);
    act(() => { vi.advanceTimersByTime(20000); });
    expect(screen.getByText("Oops")).toBeInTheDocument();
    fireEvent.mouseLeave(region);
    act(() => { vi.advanceTimersByTime(5100); });
    expect(screen.queryByText("Oops")).not.toBeInTheDocument();
    act(() => { toast.info("Manual"); });
    fireEvent.click(screen.getByRole("button", { name: /dismiss/i }));
    expect(screen.queryByText("Manual")).not.toBeInTheDocument();
  });

  it("caps the stack and is a harmless no-op without a provider", () => {
    setup();
    act(() => { for (let i = 0; i < 7; i += 1) toast.info(`m${i}`); });
    expect(screen.queryByText("m0")).not.toBeInTheDocument();
    expect(screen.getByText("m6")).toBeInTheDocument();
    let bare;
    function Bare() { bare = useToast(); return null; }
    render(<Bare />);
    expect(() => bare.error("x")).not.toThrow();
  });
});
