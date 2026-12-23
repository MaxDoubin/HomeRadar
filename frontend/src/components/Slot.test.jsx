import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Slot } from "./Slot";
import { plantSlots } from "../lib/slots";

beforeEach(() => { vi.spyOn(console, "error").mockImplementation(() => {}); });
afterEach(() => { cleanup(); plantSlots(); vi.restoreAllMocks(); });

const card = (id, order, more) => ({ id, order, Card: ({ word = "" }) => <p>{`${id} ${word}`.trim()}</p>, ...more });
const show = async (props) => { await act(async () => { render(<main>before<Slot {...props} /></main>); }); return screen.getByRole("main").textContent; };

describe("a place on a page", () => {
  it("draws nothing when nobody put something there", async () => {
    plantSlots({});
    expect(await show({ name: "health" })).toBe("before");
  });

  it("draws its parts in order and hands them what the page gives", async () => {
    plantSlots({ health: [card("second", 20), card("first", 10)] });
    expect(await show({ name: "health", word: "here" })).toBe("beforefirst heresecond here");
  });

  it("shows only what belongs here, and no more than fits", async () => {
    plantSlots({ health: [card("a", 1), card("b", 2), card("c", 3), card("d", 4)] });
    expect(await show({ name: "health", only: (entry) => entry.id !== "a", limit: 2 })).toBe("beforebc");
  });

  it("puts a frame around each part", async () => {
    plantSlots({ health: [card("a", 1, { title: "Hello" })] });
    await show({ name: "health", wrap: (entry, part) => <section aria-label={entry.title}>{part}</section> });
    expect(screen.getByRole("region", { name: "Hello" })).toHaveTextContent("a");
  });

  it("hides a part whose frame breaks", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    plantSlots({ health: [{ id: "a", order: 1, Card: () => <i>a</i> }, { id: "b", order: 2, Card: () => <i>b</i> }] });
    await act(async () => { render(<Slot name="health" wrap={(entry, part) => { if (entry.id === "a") throw new Error("no title"); return part; }} />); });
    expect(screen.getByText("b")).toBeInTheDocument();
    expect(screen.queryByText("a")).toBeNull();
  });

  it("hides a part that breaks and leaves the page and its neighbours alone", async () => {
    plantSlots({ health: [card("good", 1), card("bad", 2, { Card: () => { throw new Error("no data"); } }), card("fine", 3)] });
    expect(await show({ name: "health" })).toBe("beforegoodfine");
  });

  it("draws a part that broke again when there is news, and leaves the others as they are", async () => {
    const Bad = vi.fn(({ word }) => { if (!word) throw new Error("no data"); return <p>{`bad ${word}`}</p>; });
    plantSlots({ health: [card("field", 1, { Card: () => <input aria-label="Note" /> }), card("bad", 2, { Card: Bad })] });
    let page;
    await act(async () => { page = render(<Slot name="health" news={1} />); });
    const note = screen.getByLabelText("Note");
    Bad.mockClear();
    page.rerender(<Slot name="health" news={1} />);
    expect(Bad).not.toHaveBeenCalled(); // nothing new, so it isn't tried over and over
    page.rerender(<Slot name="health" news={2} />); // still no use: hidden again, and the page stays
    expect(Bad).toHaveBeenCalled();
    expect(screen.queryByText(/^bad/)).toBeNull();
    page.rerender(<Slot name="health" news={3} word="now" />);
    expect(screen.getByText("bad now")).toBeInTheDocument();
    expect(screen.getByLabelText("Note")).toBe(note);
  });
});
