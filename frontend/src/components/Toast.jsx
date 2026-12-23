import { t } from "../lib/i18n";
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

export const TOAST_MS = 5000;
const MAX_TOASTS = 4;

const noop = () => 0;
const FALLBACK = { success: noop, error: noop, info: noop, dismiss: noop };
const ToastContext = createContext(FALLBACK);

// toast.success(msg) / toast.error(msg) / toast.info(msg) / toast.dismiss(id).
// A second argument { label, onClick } adds one button, for the page where it is fixed.
// Outside a provider (an isolated component test) the calls are harmless no-ops.
export function useToast() {
  return useContext(ToastContext);
}

function ToastItem({ toast, paused, onDismiss }) {
  const remaining = useRef(TOAST_MS);
  const startedAt = useRef(0);
  useEffect(() => {
    if (paused) return undefined;
    startedAt.current = Date.now();
    const timer = setTimeout(() => onDismiss(toast.id), remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current = Math.max(500, remaining.current - (Date.now() - startedAt.current));
    };
  }, [paused, toast.id, onDismiss]);
  return <div className={`toast toast-${toast.kind}`} role={toast.kind === "error" ? "alert" : undefined}>
    <span className="toast-mark" aria-hidden="true">{toast.kind === "error" ? "!" : toast.kind === "success" ? "✓" : "i"}</span>
    <p>{toast.message}{toast.action && <> <button type="button" className="link-button" onClick={() => { toast.action.onClick(); onDismiss(toast.id); }}>{toast.action.label}</button></>}</p>
    <button type="button" className="toast-close" aria-label={t("Dismiss notification")} onClick={() => onDismiss(toast.id)}>×</button>
  </div>;
}

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const [paused, setPaused] = useState(false);
  const counter = useRef(0);

  const dismiss = useCallback((id) => setToasts((current) => current.filter((toast) => toast.id !== id)), []);
  const api = useMemo(() => {
    const push = (kind) => (message, action) => {
      if (!message) return 0;
      counter.current += 1;
      const id = counter.current;
      setToasts((current) => [...current.slice(-(MAX_TOASTS - 1)), { id, kind, message: String(message), action }]);
      return id;
    };
    return { success: push("success"), error: push("error"), info: push("info"), dismiss };
  }, [dismiss]);

  // Hovering or focusing inside the stack pauses every timer so a message can be read.
  const blurOut = (event) => { if (!event.currentTarget.contains(event.relatedTarget)) setPaused(false); };
  return <ToastContext.Provider value={api}>
    {children}
    <div className="toast-region" role="region" aria-label={t("Notifications")}
      onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)} onBlur={blurOut}>
      {/* Success/info go into a persistent polite region (mounted empty, then filled); errors are role=alert when inserted. */}
      <div className="toast-stack" role="status" aria-live="polite">
        {toasts.filter((toast) => toast.kind !== "error").map((toast) => <ToastItem key={toast.id} toast={toast} paused={paused} onDismiss={dismiss} />)}
      </div>
      <div className="toast-stack">
        {toasts.filter((toast) => toast.kind === "error").map((toast) => <ToastItem key={toast.id} toast={toast} paused={paused} onDismiss={dismiss} />)}
      </div>
    </div>
  </ToastContext.Provider>;
}
