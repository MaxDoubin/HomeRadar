import React from "react";
import { letterGrade } from "../insights";
import { Icon } from "../icons";
import { tone } from "../lib/status";

export function GradeMark({ score }) {
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  const grade = letterGrade(score);
  return <div className={`grade-mark ${tone(score)}`}>
    <svg viewBox="0 0 100 100" aria-hidden="true">
      <circle className="track" cx="50" cy="50" r={radius} />
      <circle className="value" cx="50" cy="50" r={radius} strokeDasharray={circumference} strokeDashoffset={circumference * (1 - score / 100)} />
    </svg>
    <strong data-testid="household-grade">{grade}</strong>
    {tone(score) === "good" && <span className="grade-check" aria-hidden="true"><Icon name="check" /></span>}
  </div>;
}
