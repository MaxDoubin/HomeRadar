import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api }));

import { EmailSettings } from "./EmailSettings";
import { setLanguage } from "../lib/i18n";

let view;
let schedule;
let testReply;

function impl(path, options = {}) {
  const body = options.body ? JSON.parse(options.body) : undefined;
  if (path === "/settings/email" && options.method === "PUT") {
    const { password, ...rest } = body;
    view = { ...view, ...rest, password_set: password === undefined ? view.password_set : password !== "" };
    return Promise.resolve({ ...view });
  }
  if (path === "/settings/email") return Promise.resolve({ ...view });
  if (path === "/settings/email/test") return testReply instanceof Error ? Promise.reject(testReply) : Promise.resolve(testReply);
  if (path === "/settings/digest-schedule" && options.method === "PUT") {
    schedule = { ...schedule, ...body, status: body.enabled ? "idle" : "disabled", next_send_at: body.enabled ? "2026-12-11T07:30:00+00:00" : null };
    return Promise.resolve({ ...schedule });
  }
  if (path === "/settings/digest-schedule") return Promise.resolve({ ...schedule });
  return Promise.resolve({});
}

const calls = (path, method) => mocks.api.mock.calls.filter((c) => c[0] === path && c[1]?.method === method).map((c) => JSON.parse(c[1].body));

async function open() {
  const user = userEvent.setup();
  render(<EmailSettings />);
  await screen.findByDisplayValue("smtp.example.com");
  return user;
}

beforeEach(() => {
  setLanguage("en");
  view = { host: "smtp.example.com", port: 587, tls_mode: "starttls", username: "radar", password_set: true, from: "radar@example.com", to: "me@example.com", configured: true };
  schedule = { enabled: true, day: 4, time: "07:30", timezone: "Europe/Madrid", next_send_at: "2026-12-11T07:30:00+01:00", last_sent_at: "2026-12-04T07:30:00+01:00", last_error: null, last_error_at: null, status: "sent" };
  testReply = { ok: true, message: "Test email sent to me@example.com" };
  mocks.api.mockReset();
  mocks.api.mockImplementation(impl);
});
afterEach(() => setLanguage("en"));

describe("EmailSettings", () => {
  it("loads the SMTP settings and never prefills the password", async () => {
    await open();
    expect(screen.getByLabelText("Port")).toHaveValue(587);
    expect(screen.getByLabelText("Connection security")).toHaveValue("starttls");
    expect(screen.getByLabelText("Username")).toHaveValue("radar");
    expect(screen.getByLabelText("Send from")).toHaveValue("radar@example.com");
    expect(screen.getByLabelText("Send to")).toHaveValue("me@example.com");
    expect(screen.getByLabelText(/^Password/)).toHaveValue("");
    expect(screen.getByTestId("password-saved")).toHaveTextContent("A password is saved.");
  });

  it("does not claim a saved password when none is set", async () => {
    view.password_set = false;
    await open();
    expect(screen.queryByTestId("password-saved")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove saved password" })).not.toBeInTheDocument();
  });

  it("saves without a password field unless one was typed", async () => {
    const user = await open();
    await user.clear(screen.getByLabelText("Server address"));
    await user.type(screen.getByLabelText("Server address"), "mail.example.org");
    await user.selectOptions(screen.getByLabelText("Connection security"), "ssl");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await screen.findByText("Email settings saved.");
    expect(calls("/settings/email", "PUT")[0]).toEqual({ host: "mail.example.org", port: 587, tls_mode: "ssl", username: "radar", from: "radar@example.com", to: "me@example.com" });

    await user.type(screen.getByLabelText(/^Password/), "s3cret");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await waitFor(() => expect(calls("/settings/email", "PUT")).toHaveLength(2));
    expect(calls("/settings/email", "PUT")[1].password).toBe("s3cret");
    await waitFor(() => expect(screen.getByLabelText(/^Password/)).toHaveValue(""));
  });

  it("removes the saved password on request", async () => {
    const user = await open();
    await user.click(screen.getByRole("button", { name: "Remove saved password" }));
    await screen.findByText("Saved password removed.");
    expect(calls("/settings/email", "PUT")[0]).toEqual({ password: "" });
    expect(screen.queryByTestId("password-saved")).not.toBeInTheDocument();
  });

  it("shows field errors from the backend", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/settings/email" && options.method === "PUT") return Promise.reject(Object.assign(new Error("Enter a hostname like smtp.example.com"), { fields: { host: "Enter a hostname like smtp.example.com" } }));
      return impl(path, options);
    });
    const user = await open();
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await waitFor(() => expect(screen.getByLabelText(/^Server address/)).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getAllByText("Enter a hostname like smtp.example.com").length).toBeGreaterThan(0);
  });

  it("sends a test email with the unsaved form and shows the backend's message", async () => {
    const user = await open();
    await user.clear(screen.getByLabelText("Send to"));
    await user.type(screen.getByLabelText("Send to"), "other@example.com");
    await user.click(screen.getByRole("button", { name: "Send test email" }));
    const ok = await screen.findByText("Test email sent to me@example.com");
    expect(ok.closest(".notice")).toHaveClass("good");
    const sent = calls("/settings/email/test", "POST")[0];
    expect(sent.to).toBe("other@example.com");
    expect(sent).not.toHaveProperty("password");

    testReply = { ok: false, message: "Connection refused" };
    await user.click(screen.getByRole("button", { name: "Send test email" }));
    const bad = await screen.findByText("Connection refused");
    expect(bad.closest(".notice")).toHaveClass("warn");
    expect(screen.queryByText("Test email sent to me@example.com")).not.toBeInTheDocument();
  });

  it("shows and saves the weekly schedule", async () => {
    const user = await open();
    const form = screen.getByRole("form", { name: "Weekly schedule" });
    const day = within(form).getByLabelText("Day of the week");
    await waitFor(() => expect(day).toHaveValue("4"));
    expect(within(form).getByLabelText("Time")).toHaveValue("07:30");
    expect(within(form).getByText("Last email sent")).toBeInTheDocument();
    expect(within(form).getByText("Next email").nextSibling.textContent).toMatch(/2026/);
    expect(within(form).getByText("Last sent").nextSibling.textContent).toMatch(/2026/);
    expect(within(form).getByText("Europe/Madrid")).toBeInTheDocument();

    await user.selectOptions(day, "0");
    await user.click(within(form).getByRole("checkbox"));
    await user.click(within(form).getByRole("button", { name: "Save schedule" }));
    await screen.findByText("Schedule saved.");
    expect(calls("/settings/digest-schedule", "PUT")[0]).toEqual({ enabled: false, day: 0, time: "07:30" });
    expect(within(form).getByText("Not scheduled")).toBeInTheDocument();
    expect(within(form).getByText("Turned off")).toBeInTheDocument();
  });

  it("shows the last error and a skipped status", async () => {
    schedule = { ...schedule, status: "skipped: SMTP host is not set", last_error: "Login failed", last_error_at: "2026-12-04T07:30:00+01:00", last_sent_at: null };
    await open();
    expect(await screen.findByText("Skipped: SMTP host is not set")).toBeInTheDocument();
    expect(screen.getByText(/Login failed/)).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
  });

  it("survives a failed load", async () => {
    mocks.api.mockImplementation(() => Promise.reject(new Error("boom")));
    render(<EmailSettings />);
    expect(await screen.findByText("Couldn't load the email settings.")).toBeInTheDocument();
    expect(await screen.findByText("Couldn't load the schedule.")).toBeInTheDocument();
  });

  it("renders in Spanish", async () => {
    setLanguage("es");
    await open();
    expect(screen.getByRole("button", { name: "Enviar correo de prueba" })).toBeInTheDocument();
    expect(screen.getByText("Hay una contraseña guardada.")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Viernes" })).toBeInTheDocument();
  });
});
