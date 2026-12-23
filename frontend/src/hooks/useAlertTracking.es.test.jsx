import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";
import { useAlertTracking } from "./useAlertTracking";

const shown = [];
class FakeNotification {
  static permission = "granted";
  constructor(title, options) { shown.push({ title, body: options.body }); }
}

beforeEach(() => { shown.length = 0; vi.stubGlobal("Notification", FakeNotification); setLanguage("es"); });
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

it("writes browser notifications in Spanish", () => {
  const { rerender, result } = renderHook(({ alerts }) => useAlertTracking(alerts, true), { initialProps: { alerts: [] } });
  act(() => rerender({ alerts: [{ id: 1, is_resolved: 0, title: "New device connected", description: "Kitchen Pi joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and could not be identified yet." }] }));
  expect(shown).toEqual([{
    title: "Home Radar: Se conectó un dispositivo nuevo",
    body: "Kitchen Pi se conectó a la red en 192.168.1.20 (aa:bb:cc:dd:ee:ff) y todavía no se pudo identificar.",
  }]);
  expect(result.current.announcement).toBe("Alerta nueva: Se conectó un dispositivo nuevo");
});
