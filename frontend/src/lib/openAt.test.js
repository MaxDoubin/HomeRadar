import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openAt } from "./openAt";

let watchers;
let heading;
beforeEach(() => {
  watchers = [];
  vi.stubGlobal("ResizeObserver", class {
    constructor(grown) { this.grown = grown; watchers.push(this); }
    observe(target) { this.target = target; }
    disconnect() { this.target = null; }
  });
  document.body.innerHTML = '<div class="content"><h2 id="here">Here</h2><button>Other</button></div>';
  heading = document.getElementById("here");
  heading.scrollIntoView = vi.fn();
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); document.body.innerHTML = ""; });

const grow = () => watchers.forEach((watcher) => watcher.target && watcher.grown());
const shown = () => heading.scrollIntoView.mock.calls.length;

describe("opening a page at one of its parts", () => {
  it("focuses the heading and keeps it in place while the cards above it grow", () => {
    openAt(heading);
    expect(heading).toHaveFocus();
    expect(watchers[0].target).toBe(document.querySelector(".content"));
    grow();
    grow();
    expect(shown()).toBe(3);
  });

  it.each(["wheel", "touchstart", "pointerdown", "keydown"])("never pulls back somebody who moved on (%s)", (name) => {
    openAt(heading);
    window.dispatchEvent(new Event(name));
    grow();
    expect(shown()).toBe(1);
  });

  it("lets go when the focus went elsewhere, after a while, and when the page is left", () => {
    vi.useFakeTimers();
    openAt(heading);
    document.querySelector("button").focus();
    grow();
    openAt(heading);
    vi.advanceTimersByTime(10_001);
    grow();
    openAt(heading)();
    grow();
    expect(shown()).toBe(3);
  });

  it("holds one part at a time", () => {
    openAt(heading);
    const other = document.querySelector("button");
    other.scrollIntoView = vi.fn();
    openAt(other);
    grow();
    expect(shown()).toBe(1);
    expect(other.scrollIntoView).toHaveBeenCalledTimes(2);
  });

  it("still opens there in a browser that can't watch sizes", () => {
    vi.stubGlobal("ResizeObserver", undefined);
    openAt(heading)();
    expect(heading).toHaveFocus();
    expect(shown()).toBe(1);
  });
});
