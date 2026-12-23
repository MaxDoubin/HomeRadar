import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { deviceIconName } from "./icons";
import { DEVICE_TYPES, deviceTypeLabel } from "./insights";
import { setLanguage } from "./lib/i18n";

// The backend's own lists of device types, read from its source so a type added there
// without an icon and a name here fails this test instead of showing a question mark.
const backend = (path) => readFileSync(resolve(process.cwd(), "../backend", path), "utf8");
const block = (source, start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
const quoted = (text) => [...text.matchAll(/"([a-z][a-z_]+)"/g)].map((match) => match[1]);

function backendTypes() {
  const priority = quoted(block(backend("discovery/classifier_data.py"), "CATEGORY_PRIORITY", "\n)"));
  const nouns = [...block(backend("insights/naming.py"), "TYPE_NOUNS", "\n}").matchAll(/^\s+"([a-z_]+)":/gm)].map((match) => match[1]);
  const assigned = ["api/demo_routes.py", "monitor/habits.py", "insights/demo_household.py"]
    .flatMap((path) => [...backend(path).matchAll(/device_type="([a-z_]+)"/g)].map((match) => match[1]));
  // demo_household.py lists its devices as tuples: key, address, name, maker, type, ...
  return [...new Set([...priority, ...nouns, ...assigned, "laptop"])];
}

describe("device types", () => {
  afterEach(() => setLanguage("en"));

  it("finds the backend's lists", () => {
    expect(backendTypes().length).toBeGreaterThan(20);
    expect(backendTypes()).toEqual(expect.arrayContaining(["iot_device", "smart_tv", "virtual_machine", "router", "camera"]));
  });

  it("has an icon and a name in both languages for each of them", () => {
    for (const type of backendTypes()) {
      expect(DEVICE_TYPES, type).toHaveProperty(type);
      expect(deviceIconName(type), `icon for ${type}`).not.toBe("unknown");
      setLanguage("en");
      const english = deviceTypeLabel(type);
      setLanguage("es");
      const spanish = deviceTypeLabel(type);
      expect(english, type).not.toMatch(/iot|_/i);
      if (type !== "router" && type !== "laptop" && type !== "smart_tv") expect(spanish, type).not.toBe(english);
    }
  });

  it("still reads as words for a type it has never heard of", () => {
    expect(deviceTypeLabel("garage_door")).toBe("Garage door");
    expect(deviceIconName("garage_door")).toBe("unknown");
    expect(deviceTypeLabel(undefined)).toBe("Unknown");
  });
});
