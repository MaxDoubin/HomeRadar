import { afterEach, beforeEach, expect, it } from "vitest";
import { forgetCheckList, markUpdated, wasUpdated } from "./checkList";

beforeEach(forgetCheckList);
afterEach(forgetCheckList);

it("remembers the oldest version this browser knew, and asks by version", () => {
  expect([wasUpdated(), wasUpdated("2.0")]).toEqual([false, false]);
  markUpdated("2.0");
  expect([wasUpdated(), wasUpdated("2.0"), wasUpdated("2.1"), wasUpdated("2.0.1"), wasUpdated("10.0")]).toEqual([true, false, true, true, true]);
  markUpdated("1.4"); // a backup of the browser, or two updates in one go
  expect(wasUpdated("2.0")).toBe(true);
  markUpdated("2.1");
  expect(wasUpdated("2.0")).toBe(true);
});

it("counts a browser that did not leave its version as the oldest", () => {
  markUpdated("0");
  expect(wasUpdated("1.0")).toBe(true);
});
