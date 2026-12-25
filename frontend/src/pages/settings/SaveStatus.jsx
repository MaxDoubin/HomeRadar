import React from "react";

// The result text next to a Save button: an error is announced as an alert, success politely.
export function SaveStatus({ formError, message }) {
  if (formError) return <span className="danger-text" role="alert">{formError}</span>;
  return <span className="good-text" role="status" aria-live="polite">{message}</span>;
}
