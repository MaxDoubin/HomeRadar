import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { keepFocus } from "./keepFocus";

let stop;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
beforeEach(() => {
  document.body.innerHTML = "<button id='save'>Save</button><button id='other'>Other</button><p id='text'>Text</p>";
  stop = keepFocus();
});
afterEach(() => { stop(); document.body.innerHTML = ""; });
const el = (id) => document.getElementById(id);
// What a browser does by itself to a focused button that is switched off.
const switchOff = (button) => { button.blur(); button.disabled = true; };

describe("keyboard focus around a button that is busy", () => {
  it("comes back when the button is on again", async () => {
    el("save").focus();
    switchOff(el("save"));
    await tick();
    expect(document.activeElement).toBe(document.body);
    el("save").disabled = false;
    await tick();
    expect(document.activeElement).toBe(el("save"));
  });

  it("stays where the person went in the meantime", async () => {
    el("save").focus();
    switchOff(el("save"));
    el("other").focus();
    el("save").disabled = false;
    await tick();
    expect(document.activeElement).toBe(el("other"));
  });

  it("is not pulled back after a tap elsewhere", async () => {
    el("save").focus();
    switchOff(el("save"));
    el("text").dispatchEvent(new Event("pointerdown", { bubbles: true }));
    el("save").disabled = false;
    await tick();
    expect(document.activeElement).toBe(document.body);
  });
});
