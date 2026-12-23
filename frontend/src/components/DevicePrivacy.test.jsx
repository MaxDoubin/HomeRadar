import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { setLanguage } from "../lib/i18n";
import { DevicePrivacy } from "./DevicePrivacy";

afterEach(() => setLanguage("en"));

it("translates the kind of tracking and keeps the company's name", async () => {
  api.mockResolvedValue({ dns_queries: 90, tracker_requests: 12, companies: [{ company: "Samsung", category: "TV viewing data", requests: 12 }] });
  setLanguage("es");
  render(<DevicePrivacy deviceId={3} />);
  expect(await screen.findByText(/^Samsung/)).toBeInTheDocument();
  expect(screen.getByText(/Datos de lo que ves en la TV/)).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/viewing data/);
});
