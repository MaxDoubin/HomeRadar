import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MoreMenu } from "./MoreMenu";
import { NAV } from "../lib/nav";

describe("phone navigation", () => {
  it("keeps at most five bottom tabs", () => {
    const tabs = NAV.filter((item) => !item.more);
    expect(tabs.length + 1).toBeLessThanOrEqual(5);
    expect(NAV.filter((item) => item.more).map((item) => item.id)).toEqual(["Family", "Timeline", "Protection", "Privacy", "Traffic", "Health", "Settings"]);
  });

  it("opens a sheet with Traffic, Report card and Settings and navigates", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    const onOpenReport = vi.fn();
    render(<MoreMenu page="Overview" onNavigate={onNavigate} onOpenReport={onOpenReport} />);
    await user.click(screen.getByRole("button", { name: "More" }));
    const sheet = screen.getByRole("dialog", { name: /more pages/i });
    expect(within(sheet).getByRole("button", { name: "Traffic" })).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Settings" })).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Traffic" }));
    expect(onNavigate).toHaveBeenCalledWith("Traffic");
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.click(screen.getByRole("button", { name: "Report card" }));
    expect(onOpenReport).toHaveBeenCalled();
  });

  it("closes on Escape and returns focus to the tab", async () => {
    const user = userEvent.setup();
    render(<MoreMenu page="Overview" onNavigate={() => {}} onOpenReport={() => {}} />);
    const toggle = screen.getByRole("button", { name: "More" });
    await user.click(toggle);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(toggle).toHaveFocus();
  });

  it("marks More active when a page inside it is current", () => {
    render(<MoreMenu page="Traffic" onNavigate={() => {}} onOpenReport={() => {}} />);
    expect(screen.getByRole("button", { name: "More" })).toHaveClass("active");
  });
});
