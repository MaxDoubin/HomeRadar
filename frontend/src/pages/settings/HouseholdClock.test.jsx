import React, { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../../api", () => ({ api: mocks.api }));

import { COMMON_US_ZONES, HouseholdClock, browserTimezone, otherZones, timeInZone } from "./HouseholdClock";
import { setLanguage, t } from "../../lib/i18n";
import es from "../../i18n/es/timezone";

function Harness({ initial }) {
  const [settings, setSettings] = useState(initial);
  return <HouseholdClock settings={settings} setSettings={setSettings} />;
}

function deviceTimezone(zone) {
  const Real = Intl.DateTimeFormat;
  // Only "which zone is this device on" is faked; formatting a time still uses the real thing.
  vi.spyOn(Intl, "DateTimeFormat").mockImplementation(function fake(...args) {
    return args.length ? new Real(...args) : { resolvedOptions: () => ({ timeZone: zone }) };
  });
}

const patches = () => mocks.api.mock.calls.filter((c) => c[1]?.method === "PATCH").map((c) => JSON.parse(c[1].body));

beforeEach(() => {
  mocks.api.mockReset();
  mocks.api.mockImplementation((path, options) => Promise.resolve({ household_timezone: "", wake_time: "07:00", ...JSON.parse(options.body) }));
});
afterEach(() => {
  vi.restoreAllMocks();
  setLanguage("en");
});

describe("HouseholdClock", () => {
  it("lists the common US zones first, starting with Los Angeles", () => {
    deviceTimezone("America/Chicago");
    render(<Harness initial={{ household_timezone: "", wake_time: "07:00" }} />);
    const select = screen.getByRole("combobox", { name: "Time zone" });
    const values = within(select).getAllByRole("option").map((o) => o.value);
    expect(values.slice(0, COMMON_US_ZONES.length)).toEqual(COMMON_US_ZONES.map(([id]) => id));
    expect(values[0]).toBe("America/Los_Angeles");
    expect(new Set(values).size).toBe(values.length);
  });

  it("starts on this device's timezone when none is saved, and says it isn't saved yet", async () => {
    deviceTimezone("America/Los_Angeles");
    const user = userEvent.setup();
    render(<Harness initial={{ household_timezone: "", wake_time: "07:00" }} />);
    expect(screen.getByRole("combobox", { name: "Time zone" })).toHaveValue("America/Los_Angeles");
    expect(screen.getByText(/not chosen yet.*America\/Los Angeles/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/wake-up time/i)).toHaveValue("07:00");
    await user.click(screen.getByRole("button", { name: /save clock/i }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(patches()).toEqual([{ household_timezone: "America/Los_Angeles", wake_time: "07:00" }]);
    expect(screen.queryByText(/not chosen yet/i)).not.toBeInTheDocument();
  });

  it("keeps the saved timezone over the device's, and saves a new zone and wake-up time", async () => {
    deviceTimezone("America/Los_Angeles");
    const user = userEvent.setup();
    render(<Harness initial={{ household_timezone: "America/New_York", wake_time: "06:30" }} />);
    const select = screen.getByRole("combobox", { name: "Time zone" });
    expect(select).toHaveValue("America/New_York");
    expect(screen.getByLabelText(/wake-up time/i)).toHaveValue("06:30");
    await user.selectOptions(select, "America/Denver");
    const wake = screen.getByLabelText(/wake-up time/i);
    await user.clear(wake);
    await user.type(wake, "08:15");
    await user.click(screen.getByRole("button", { name: /save clock/i }));
    await screen.findByText("Saved.");
    expect(patches()).toEqual([{ household_timezone: "America/Denver", wake_time: "08:15" }]);
  });

  it("can show a device timezone outside the US list", () => {
    deviceTimezone("Europe/Madrid");
    render(<Harness initial={{ household_timezone: "", wake_time: "07:00" }} />);
    expect(screen.getByRole("combobox", { name: "Time zone" })).toHaveValue("Europe/Madrid");
    expect(otherZones("Europe/Madrid", "America/Chicago")).toContain("Europe/Madrid");
    expect(otherZones("America/Chicago")).not.toContain("America/Chicago");
  });

  it("shows the server's field error next to the field", async () => {
    deviceTimezone("America/Chicago");
    mocks.api.mockRejectedValue(Object.assign(new Error("bad"), { fields: { wake_time: "Wake-up time must look like 07:00." } }));
    const user = userEvent.setup();
    render(<Harness initial={{ household_timezone: "America/Chicago", wake_time: "07:00" }} />);
    await user.click(screen.getByRole("button", { name: /save clock/i }));
    expect(await screen.findByText("Wake-up time must look like 07:00.")).toBeInTheDocument();
    expect(screen.getByLabelText(/wake-up time/i)).toHaveAttribute("aria-invalid", "true");
  });

  it("falls back to no timezone when the browser can't tell", () => {
    vi.spyOn(Intl, "DateTimeFormat").mockImplementation(() => { throw new Error("no Intl"); });
    expect(browserTimezone()).toBe("");
    render(<Harness initial={{ household_timezone: "", wake_time: "07:00" }} />);
    expect(screen.getByRole("button", { name: /save clock/i })).toBeDisabled();
  });

  it("is fully translated to Spanish", () => {
    deviceTimezone("America/Los_Angeles");
    setLanguage("es");
    render(<Harness initial={{ household_timezone: "", wake_time: "07:00" }} />);
    expect(screen.getByRole("combobox", { name: "Zona horaria" })).toBeInTheDocument();
    expect(screen.getByLabelText("Hora de despertar")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar reloj" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Hora del Pacífico (Los Ángeles)" })).toBeInTheDocument();
    for (const [, label] of COMMON_US_ZONES) expect(es[label], label).toBeTruthy();
    expect(t("Save clock")).toBe("Guardar reloj");
    expect(screen.getByText(/Hora actual de esa zona: .+m\.$/)).toBeInTheDocument();
  });

  it("names each field by its label alone and ties the help text to it", () => {
    deviceTimezone("America/Chicago");
    render(<Harness initial={{ household_timezone: "America/Chicago", wake_time: "07:00" }} />);
    expect(screen.getByRole("form", { name: "Household clock" })).toBeInTheDocument();
    const select = screen.getByRole("combobox", { name: "Time zone" });
    expect(document.getElementById(select.getAttribute("aria-describedby"))).toHaveTextContent(/^It is .+ there now\.$/);
    expect(screen.getByLabelText("Wake-up time")).toHaveAccessibleDescription("\"Pause until tomorrow\" ends at this time.");
  });

  it("shows the time in the chosen zone so the choice can be checked against a clock", async () => {
    deviceTimezone("America/Chicago");
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-07-14T19:05:00Z"));
    try {
      render(<Harness initial={{ household_timezone: "America/Los_Angeles", wake_time: "07:00" }} />);
      expect(timeInZone("America/Los_Angeles", "en")).toBe("Tuesday 12:05\u00a0PM");
      expect(screen.getByText("It is Tuesday 12:05 PM there now.")).toBeInTheDocument();
      expect(timeInZone("Not/AZone", "en")).toBe("");
    } finally {
      vi.useRealTimers();
    }
  });
});
