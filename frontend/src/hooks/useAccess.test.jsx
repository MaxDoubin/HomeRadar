import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { ACCESS_ROUTE, pretendAccess, refreshAccess, useAccess } from "./useAccess";

vi.mock("../api", () => ({ api: vi.fn() }));
afterEach(() => { cleanup(); act(() => pretendAccess()); api.mockReset(); });

function Who({ exists }) {
  return <output>{JSON.stringify(useAccess(exists))}</output>;
}
const known = () => JSON.parse(screen.getByRole("status").textContent);
const PARENT = { role: "parent", canChange: true, demo: false, name: "" };

describe("who is using this dashboard", () => {
  it("asks the appliance as soon as the route is there, and not before", () => {
    // Built the access route? Set ACCESS_ROUTE in hooks/useAccess.js to true.
    const documented = readFileSync("../docs/API.md", "utf8").includes("/access/me");
    expect(ACCESS_ROUTE).toBe(documented);
  });

  it("is a parent who may change things while there is no such route, without asking", () => {
    render(<Who exists={false} />);
    expect(known()).toEqual(PARENT);
    expect(api).not.toHaveBeenCalled();
  });

  it("tells every part of the page the answer after one question", async () => {
    api.mockResolvedValue({ role: "viewer", name: "Grandma's phone", local: true, can_change: false, demo: false });
    await act(async () => { render(<><Who exists /><Who exists /></>); });
    expect(api).toHaveBeenCalledOnce();
    for (const each of screen.getAllByRole("status")) expect(JSON.parse(each.textContent)).toEqual({ role: "viewer", canChange: false, demo: false, name: "Grandma's phone" });
  });

  it("stays a parent when the answer never comes or makes no sense", async () => {
    api.mockRejectedValue(new Error("Not Found"));
    await act(async () => { render(<Who exists />); });
    expect(known()).toEqual(PARENT);
    api.mockResolvedValue({ role: "root", can_change: "yes", name: 7 });
    await act(refreshAccess);
    expect(known()).toEqual(PARENT);
  });
});
