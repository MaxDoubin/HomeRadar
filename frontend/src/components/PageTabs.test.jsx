import React, { useState } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PageTabs } from "./PageTabs";
import { Fold } from "./Fold";
import { pretendAccess } from "../hooks/useAccess";
import { plantSlots } from "../lib/slots";

vi.mock("../api", () => ({ api: vi.fn() }));
afterEach(() => { cleanup(); plantSlots(); act(() => pretendAccess()); });

const TABS = [{ tab: "list", label: "List" }, { tab: "map", label: "Live map", parentsOnly: true }, { tab: "experiments", label: "Experiments", slot: "health" }];
function Page({ onTab = () => {}, start = "list" }) {
  const [tab, setTab] = useState(start);
  return <PageTabs label="Devices" tabs={TABS} tab={tab} onTab={(next) => { setTab(next); onTab(next); }}>{(open) => <h1>{`page ${open}`}</h1>}</PageTabs>;
}
const tabs = () => screen.getAllByRole("tab").map((tab) => tab.textContent);

describe("the tabs of a page", () => {
  it("open one view at a time and say which", () => {
    const onTab = vi.fn();
    render(<Page onTab={onTab} />);
    expect(tabs()).toEqual(["List", "Live map"]);
    expect(screen.getByRole("tabpanel", { name: "List" })).toHaveTextContent("page list");
    fireEvent.click(screen.getByRole("tab", { name: "Live map" }));
    expect(onTab).toHaveBeenCalledWith("map");
    expect(screen.getByRole("tab", { name: "Live map" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Live map" })).toHaveTextContent("page map");
  });

  it("move with the arrow keys, and only one of them is a stop for Tab", () => {
    render(<Page />);
    const [list, map] = screen.getAllByRole("tab");
    expect([list.tabIndex, map.tabIndex]).toEqual([0, -1]);
    list.focus();
    fireEvent.keyDown(list, { key: "ArrowRight" });
    expect(map).toHaveFocus();
    fireEvent.keyDown(map, { key: "ArrowRight" });
    expect(list).toHaveFocus();
    fireEvent.keyDown(list, { key: "End" });
    expect(map).toHaveFocus();
  });

  it("grow by one when a slot gets its first file, and fall back when the asked one is not there", () => {
    const first = render(<Page start="experiments" />);
    expect(screen.getByRole("heading")).toHaveTextContent("page list");
    first.unmount();
    plantSlots({ health: [{ id: "x", order: 1, Card: () => null }] });
    render(<Page start="experiments" />);
    expect(tabs()).toEqual(["List", "Live map", "Experiments"]);
    expect(screen.getByRole("heading")).toHaveTextContent("page experiments");
  });

  it("tell a phone that may only look why a view stays closed", () => {
    act(() => pretendAccess({ role: "viewer", can_change: false }));
    render(<Page start="map" />);
    expect(screen.getByRole("heading", { name: "Live map" })).toBeInTheDocument();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("This device can look at Home Radar, but not at this page.");
    fireEvent.click(screen.getByRole("tab", { name: "List" }));
    expect(screen.getByRole("heading")).toHaveTextContent("page list");
  });
});

describe("a closed line", () => {
  it("draws what is behind it only once it is opened", () => {
    render(<Fold title="This week" hint="3 cards"><p>inside</p></Fold>);
    const line = screen.getByText("This week").closest("details");
    expect(line.open).toBe(false);
    expect(screen.queryByText("inside")).toBeNull();
    line.open = true;
    fireEvent(line, new Event("toggle"));
    expect(screen.getByText("inside")).toBeInTheDocument();
  });

  it("opens for a link that leads inside, and again after somebody closed it", () => {
    const { rerender } = render(<Fold title="This week"><p>inside</p></Fold>);
    const line = document.querySelector("details");
    rerender(<Fold title="This week" asked={{}}><p>inside</p></Fold>);
    expect(line.open).toBe(true);
    expect(screen.getByText("inside")).toBeInTheDocument();
    line.open = false;
    rerender(<Fold title="This week" asked={{}}><p>inside</p></Fold>);
    expect(line.open).toBe(true);
  });
});
