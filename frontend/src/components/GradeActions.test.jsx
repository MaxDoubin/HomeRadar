import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";
import { GradeActions, gradeActions } from "./GradeActions";

afterEach(() => setLanguage("en"));

const derivedData = {
  devices: [{ id: 1, is_authorized: 0 }, { id: 2, is_authorized: 1 }, { id: 3 }, { id: 4, is_authorized: 2 }],
  alerts: [{ id: 1, severity: "critical" }, { id: 2, severity: "warning" }],
  protection: { level: "off" },
};

describe("GradeActions", () => {
  it("derives actions from current data and navigates to the right screen", () => {
    const onNavigate = vi.fn();
    render(<GradeActions data={derivedData} onNavigate={onNavigate} />);
    expect(screen.getByText("How to raise your grade")).toBeInTheDocument();
    expect(screen.getByText("Deal with 1 threat alert")).toBeInTheDocument();
    expect(screen.getByText("Review 2 new devices")).toBeInTheDocument();
    expect(screen.getByText("Turn protection back on")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Go to Devices"));
    fireEvent.click(screen.getByText("Go to Alerts"));
    fireEvent.click(screen.getByText("Go to Protection"));
    expect(onNavigate.mock.calls.map((call) => call[0])).toEqual(["Devices", "Alerts", "Protection"]);
  });

  it("renders nothing when there is nothing to do or the data is missing", () => {
    const { container, rerender } = render(<GradeActions data={{ devices: [{ id: 1, is_authorized: 1 }], alerts: [] }} onNavigate={() => {}} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<GradeActions data={undefined} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<GradeActions data={{ household: { actions: "nope", breakdown: 7 }, grade: null, devices: null, alerts: {} }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("prefers actions sent by the server, with points, biggest first", () => {
    const onNavigate = vi.fn();
    const data = { ...derivedData, household: { actions: [
      { id: "x", label: "Name your devices", points: 3, screen: "devices" },
      { title: "Turn on safe search", points: 8, target: "Protection" },
      { label: "Already done", points: 5, done: true },
      { label: "Mystery step", screen: "nowhere" },
      null, 42,
    ] } };
    render(<GradeActions data={data} onNavigate={onNavigate} />);
    const items = screen.getAllByRole("listitem").map((item) => item.querySelector("strong").textContent);
    expect(items).toEqual(["Turn on safe search", "Name your devices", "Mystery step"]);
    expect(screen.getByText("+8 points")).toBeInTheDocument();
    expect(screen.queryByText("Turn protection back on")).toBeNull();
    expect(screen.getAllByRole("button")).toHaveLength(2);
    fireEvent.click(screen.getByText("Go to Protection"));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
  });

  it("reads data.grade.actions and falls back to a breakdown of lost points", () => {
    expect(gradeActions({ grade: { actions: ["Update your router"] } })).toEqual([{ id: "a0", label: "Update your router", points: null, screen: null }]);
    const fromBreakdown = gradeActions({ household: { breakdown: { devices: { label: "Unreviewed devices", points: 10, max: 25 }, alerts: { label: "Alerts", points: 20, max: 20 }, protection: -1 } } });
    expect(fromBreakdown.map((a) => [a.label, a.points, a.screen])).toEqual([["Unreviewed devices", 15, "Devices"], ["protection", 1, "Protection"]]);
  });

  it("speaks Spanish", () => {
    setLanguage("es");
    render(<GradeActions data={derivedData} onNavigate={() => {}} />);
    expect(screen.getByText("Cómo subir tu calificación")).toBeInTheDocument();
    expect(screen.getByText("Revisa 2 dispositivos nuevos")).toBeInTheDocument();
    expect(screen.getByText("Ir a Protección")).toBeInTheDocument();
  });
});
