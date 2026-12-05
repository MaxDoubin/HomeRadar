import React from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { GradeMark } from "./GradeMark";

describe("GradeMark", () => {
  it("adds a check badge for a healthy score, not for a weak one", () => {
    const { container, rerender } = render(<GradeMark score={95} />);
    expect(container.querySelector(".grade-check")).not.toBeNull();
    expect(screen.getByTestId("household-grade")).toBeInTheDocument();
    rerender(<GradeMark score={50} />);
    expect(container.querySelector(".grade-check")).toBeNull();
  });
});
