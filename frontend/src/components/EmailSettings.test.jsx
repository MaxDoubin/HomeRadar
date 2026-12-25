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
    // One address to manage: it is edited in the box above, and only shown here.
    expect(screen.queryByLabelText("Send to")).toBeNull();
    expect(screen.getByTestId("email-recipient")).toHaveTextContent("Emails go to me@example.com.");
    expect(screen.getByLabelText(/^Password/)).toHaveValue("");
    expect(screen.getByTestId("password-saved")).toHaveTextContent("A password is saved. It is never shown here.");
  });

  it("does not claim a saved password when none is set", async () => {
    view.password_set = false;
    await open();
    expect(screen.queryByTestId("password-saved")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove saved password" })).not.toBeInTheDocument();
  });

  it.each([true, false])("asks for the password again after a backup was restored, until it is saved (weekly email on: %s)", async (weekly) => {
    schedule.enabled = weekly;
    Object.assign(view, { password_set: false, password_needed: true });
    const user = await open();
    expect(screen.getByText(/^Backups never contain your email password.*Type it again below/)).toBeInTheDocument();
    expect(screen.queryByText(/weekly email is paused/) !== null).toBe(weekly);
    expect(screen.getByLabelText(/^Password/)).toHaveAccessibleDescription("Type it again here, then save.");
    mocks.api.mockImplementation(async (path, options) => {
      if (path === "/settings/email" && options?.method === "PUT") return { ...view, password_set: true, password_needed: false };
      return impl(path, options);
    });
    await user.type(screen.getByLabelText(/^Password/), "secret");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await screen.findByText("Email settings saved.");
    expect(screen.queryByText(/Backups never contain/)).toBeNull();
    expect(screen.getByLabelText(/^Password/)).not.toHaveAccessibleDescription();
  });

  it("saves without a password field unless one was typed", async () => {
    const user = await open();
    await user.clear(screen.getByLabelText("Server address"));
    await user.type(screen.getByLabelText("Server address"), "mail.example.org");
    await user.selectOptions(screen.getByLabelText("Connection security"), "ssl");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await screen.findByText("Email settings saved.");
    expect(calls("/settings/email", "PUT")[0]).toEqual({ host: "mail.example.org", port: 587, tls_mode: "ssl", username: "radar", from: "radar@example.com" });

    await user.type(screen.getByLabelText(/^Password/), "s3cret");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await waitFor(() => expect(calls("/settings/email", "PUT")).toHaveLength(2));
    expect(calls("/settings/email", "PUT")[1].password).toBe("s3cret");
    await waitFor(() => expect(screen.getByLabelText(/^Password/)).toHaveValue(""));
  });

  it("asks for the password again when the server changed", async () => {
    const user = await open();
    mocks.api.mockImplementation((path, options = {}) => (options.method === "PUT"
      ? Promise.resolve({ ...view, host: "other.example.com", password_set: false, password_dropped: true }) : impl(path, options)));
    const host = screen.getByLabelText("Server address");
    await user.clear(host);
    await user.type(host, "other.example.com");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    expect(await screen.findByText("Saved. The mail server changed, so type the email password again and save.")).toBeInTheDocument();
    expect(screen.queryByTestId("password-saved")).toBeNull();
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
    expect(screen.getByLabelText(/^Server address/)).toHaveAccessibleDescription("Enter a hostname like smtp.example.com");
    expect(screen.getByText("Fix the highlighted fields, then try again.")).toBeInTheDocument();
  });

  it("sends a test email with the unsaved form and shows the backend's message", async () => {
    const user = await open();
    await user.clear(screen.getByLabelText("Server address"));
    await user.type(screen.getByLabelText("Server address"), "mail.example.org");
    await user.click(screen.getByRole("button", { name: "Send test email" }));
    const ok = await screen.findByText("Test email sent to me@example.com");
    expect(ok.closest(".notice")).toHaveClass("good");
    const sent = calls("/settings/email/test", "POST")[0];
    expect(sent.host).toBe("mail.example.org");
    expect(sent).not.toHaveProperty("to");
    expect(sent).not.toHaveProperty("password");
    expect(calls("/settings/email", "PUT")).toHaveLength(0);

    testReply = { ok: false, message: "Couldn't connect to mail.example.org:587" };
    await user.click(screen.getByRole("button", { name: "Send test email" }));
    const bad = await screen.findByText("Couldn't connect to mail.example.org:587");
    expect(bad.closest(".notice")).toHaveClass("warn");
    expect(screen.queryByText("Test email sent to me@example.com")).not.toBeInTheDocument();
  });

  it("turns the server's short reasons into plain words", async () => {
    const user = await open();
    for (const [reason, plain] of [
      ["SMTP host is not set", "Add your mail server's address first."],
      ["The email password has to be typed again", "Type your email password again first."],
      ["No recipient address is set", "Add the address the summary goes to first, in the box above."],
      ["Login was rejected", "The mail server didn't accept that username and password."],
    ]) {
      testReply = { ok: false, message: reason };
      await user.click(screen.getByRole("button", { name: "Send test email" }));
      expect(await screen.findByText(plain)).toBeInTheDocument();
      expect(screen.queryByText(reason)).toBeNull();
    }
  });

  it("never holds or shows the saved password, even after saving a new one", async () => {
    const user = await open();
    await user.type(screen.getByLabelText(/^Password/), "hunter2-secret");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));
    await screen.findByText("Email settings saved.");
    expect(screen.getByLabelText(/^Password/)).toHaveValue("");
    expect(screen.getByTestId("password-saved")).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain("hunter2-secret");
    // The next test send relies on the saved password instead of sending it again.
    await user.click(screen.getByRole("button", { name: "Send test email" }));
    await screen.findByText("Test email sent to me@example.com");
    expect(calls("/settings/email/test", "POST")[0]).not.toHaveProperty("password");
  });

  it("re-reads who the email goes to when the address above is saved, keeping typed edits", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<EmailSettings recipient="me@example.com" />);
    await screen.findByDisplayValue("smtp.example.com");
    await user.clear(screen.getByLabelText("Username"));
    await user.type(screen.getByLabelText("Username"), "typed-not-saved");
    view.to = "family@example.com";
    rerender(<EmailSettings recipient="family@example.com" />);
    await waitFor(() => expect(screen.getByTestId("email-recipient")).toHaveTextContent("Emails go to family@example.com."));
    expect(screen.getByLabelText("Username")).toHaveValue("typed-not-saved");
  });

  it("says so when there is no address to send to", async () => {
    view.to = "";
    await open();
    expect(screen.getByTestId("email-recipient")).toHaveTextContent("No address to send to yet. Add one in the box above.");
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
    expect(within(form).getByText(/^Europe\/Madrid/)).toBeInTheDocument();

    await user.selectOptions(day, "0");
    await user.click(within(form).getByRole("checkbox"));
    await user.click(within(form).getByRole("button", { name: "Save schedule" }));
    await screen.findByText("Schedule saved.");
    expect(calls("/settings/digest-schedule", "PUT")[0]).toEqual({ enabled: false, day: 0, time: "07:30" });
    expect(within(form).getByText("Not scheduled")).toBeInTheDocument();
    expect(within(form).getByText("Turned off")).toBeInTheDocument();
  });

  it("shows the last error and a skipped status", async () => {
    schedule = { ...schedule, status: "skipped: SMTP host is not set", last_error: "Login was rejected", last_error_at: "2026-12-04T07:30:00+01:00", last_sent_at: null };
    await open();
    expect(await screen.findByText("Not sent: Add your mail server's address first.")).toBeInTheDocument();
    expect(screen.getByText(/The mail server didn't accept that username and password\./)).toBeInTheDocument();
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
    expect(screen.getByText("Hay una contraseña guardada. Nunca se muestra aquí.")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Viernes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar programación" })).toBeInTheDocument();
    // Nothing a parent reads stays in English (STARTTLS and SSL/TLS are the options' own names).
    expect(document.body.textContent).not.toMatch(/\b(Save|Send|Password|Schedule|Status|Never)\b/);
    expect(screen.getByTestId("email-recipient")).toHaveTextContent("Los correos se envían a me@example.com.");
    const user = userEvent.setup();
    testReply = { ok: false, message: "Couldn't connect to smtp.example.com:587" };
    await user.click(screen.getByRole("button", { name: "Enviar correo de prueba" }));
    expect(await screen.findByText("No se pudo conectar con smtp.example.com:587")).toBeInTheDocument();
    testReply = { ok: true, message: "Test email sent to me@example.com" };
    await user.click(screen.getByRole("button", { name: "Enviar correo de prueba" }));
    expect(await screen.findByText("Correo de prueba enviado a me@example.com")).toBeInTheDocument();
  });
});
