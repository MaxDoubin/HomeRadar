import React from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HomeNotices } from "./HomeNotices";
import { forgetCheckList, markUpdated } from "../lib/checkList";
import { plantSlots } from "../lib/slots";
import whatMoved from "../slots/check-list/what-moved";

beforeEach(() => { forgetCheckList(); vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 23, 9) }); });
afterEach(() => { cleanup(); plantSlots(); forgetCheckList(); vi.useRealTimers(); vi.restoreAllMocks(); });

const notice = (id, priority, more) => ({ id, priority, live: (features) => features[id] ?? null, Card: ({ data }) => <p className="n">{`${id}: ${data.text}`}</p>, ...more });
const task = (id, order) => ({ id, order, live: (features) => features[id] ?? null, Task: ({ done }) => <button onClick={done}>{`Finish ${id}`}</button> });
const show = async (props) => { let view; await act(async () => { view = render(<HomeNotices features={{}} home={{}} onNavigate={() => {}} {...props} />); }); return view; };
const shown = () => [...document.querySelectorAll(".n")].map((el) => el.textContent);

describe("what Home has to say", () => {
  const three = [notice("care", 60), notice("moved", 100), notice("request", 80)];
  const features = { care: { text: "dusty" }, moved: { text: "elsewhere" }, request: { text: "a game" } };

  it("shows the two most important notices, then and 1 more", async () => {
    plantSlots({ "home-notices": three });
    await show({ features });
    expect(shown()).toEqual(["moved: elsewhere", "request: a game"]);
    const more = screen.getByRole("button", { name: "and 1 more" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(more);
    expect(shown()).toEqual(["moved: elsewhere", "request: a game", "care: dusty"]);
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(shown()).toHaveLength(2);
  });

  it("counts more than one that waits", async () => {
    plantSlots({ "home-notices": [...three, notice("easy", 70)] });
    await show({ features: { ...features, easy: { text: "on" } } });
    expect(screen.getByRole("button", { name: "and 2 more" })).toBeInTheDocument();
  });

  it("takes no room at all when all is quiet", async () => {
    plantSlots({ "home-notices": three });
    const { container } = await show({ features: undefined });
    expect(container).toBeEmptyDOMElement();
  });

  it("lets the next one move up when a card breaks", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    plantSlots({ "home-notices": [...three, notice("bad", 95, { live: () => ({}), Card: () => { throw new Error("no"); } })] });
    const onBroken = vi.fn();
    await show({ features, onBroken });
    expect(shown()).toEqual(["moved: elsewhere", "request: a game"]);
    expect(screen.getByRole("button", { name: "and 1 more" })).toBeInTheDocument();
    expect(onBroken).toHaveBeenCalledExactlyOnceWith("bad");
  });

  it("gives a notice what the dashboard knows already", async () => {
    plantSlots({ "home-notices": [notice("here", 100, { live: (_, home) => (home.protection.moved ? { text: home.status } : null) })] });
    await show({ home: { protection: { moved: true }, status: "ok" } });
    expect(shown()).toEqual(["here: ok"]);
  });
});

describe("things to check after an update", () => {
  const tasks = [whatMoved, task("names", 10), task("bedtime", 20)];
  const features = { names: {}, bedtime: {} };

  it("never bothers somebody who did not know the old menu", async () => {
    plantSlots({ "check-list": [whatMoved] });
    const { container } = await show();
    expect(container).toBeEmptyDOMElement();
  });

  it("explains the menu once, with a way to each new place", async () => {
    markUpdated("1.0");
    plantSlots({ "check-list": [whatMoved] });
    const onNavigate = vi.fn();
    const { container } = await show({ onNavigate });
    expect(screen.getByRole("article", { name: "What moved" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Devices, tab “Live map”" }));
    expect(onNavigate).toHaveBeenCalledWith("Live", undefined);
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(container).toBeEmptyDOMElement();
    cleanup();
    expect((await show()).container).toBeEmptyDOMElement();
  });

  it("does not explain the shorter menu to somebody whose first version already had it", async () => {
    markUpdated("2.0");
    plantSlots({ "check-list": [whatMoved, task("names", 10)] });
    await show({ features: { names: {} } });
    expect(screen.getByRole("heading", { name: "1 thing to check" })).toBeInTheDocument();
    expect(screen.queryByText(/The menu is shorter now/)).toBeNull();
  });

  it("names each place so that no two buttons sound the same", async () => {
    markUpdated("0");
    plantSlots({ "check-list": [whatMoved] });
    await show();
    const names = screen.getAllByRole("button").map((button) => button.textContent);
    expect(new Set(names).size).toBe(names.length);
    expect(names).toEqual(expect.arrayContaining(["Protection, “Check a website”", "Protection, “Always allowed websites”"]));
  });

  it("shows one task a day and goes away with the last one", async () => {
    markUpdated("1.0");
    plantSlots({ "check-list": tasks });
    const { container, unmount } = await show({ features });
    expect(screen.getByRole("heading", { name: "What moved, and 2 things to check" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Finish names" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(container).toBeEmptyDOMElement();
    unmount();

    vi.setSystemTime(new Date(2026, 11, 24, 9));
    const second = await show({ features });
    expect(screen.getByRole("heading", { name: "2 things to check" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Finish names" }));
    second.unmount();

    vi.setSystemTime(new Date(2026, 11, 25, 9));
    await show({ features });
    expect(screen.getByRole("heading", { name: "1 thing to check" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Finish bedtime" }));
    cleanup();

    vi.setSystemTime(new Date(2026, 11, 26, 9));
    expect((await show({ features })).container).toBeEmptyDOMElement();
  });

  it("can be sent away whole", async () => {
    markUpdated("1.0");
    plantSlots({ "check-list": tasks });
    await show({ features });
    fireEvent.click(screen.getByRole("button", { name: "Don't show this list again" }));
    cleanup();
    vi.setSystemTime(new Date(2027, 0, 5, 9));
    expect((await show({ features })).container).toBeEmptyDOMElement();
  });

  it("is one of the two notices, behind what is more urgent", async () => {
    markUpdated("1.0");
    plantSlots({ "check-list": [whatMoved], "home-notices": [notice("a", 90), notice("b", 80)] });
    await show({ features: { a: { text: "1" }, b: { text: "2" } } });
    expect(screen.queryByTestId("check-list")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "and 1 more" }));
    expect(screen.getByTestId("check-list")).toBeInTheDocument();
  });
});
