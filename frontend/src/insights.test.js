import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "./lib/i18n";
import { distinctNames, deviceMaker, entryName, deviceMakerLabel, deviceName, deviceSubtitle, deviceTypeLabel, explainAlert, formatClock, friendlyError, gradeVerdict, letterGrade, overviewHeadline, plural, reportTips, usesPrivateAddress, vendorHint, vulnerabilitySummary } from "./insights";

describe("deviceTypeLabel", () => {
  it("formats device types for people, keeping acronyms intact", () => {
    expect(deviceTypeLabel("iot_camera")).toBe("Camera");
    expect(deviceTypeLabel("smart_tv")).toBe("Smart TV");
    expect(deviceTypeLabel(undefined)).toBe("Unknown");
  });
});

describe("letterGrade", () => {
  it.each([
    [100, "A+"], [97, "A+"], [96, "A"], [93, "A"], [92, "A-"], [90, "A-"],
    [89, "B+"], [85, "B"], [80, "B-"], [75, "C"], [70, "C-"], [65, "D"],
    [60, "D-"], [59, "F"], [0, "F"],
  ])("maps %i to %s", (score, grade) => {
    expect(letterGrade(score)).toBe(grade);
  });

  it("treats a missing score as a clean slate rather than failing", () => {
    expect(letterGrade(undefined)).toBe("A+");
  });

  it("gives every letter family a verdict", () => {
    expect(gradeVerdict("A-")).toMatch(/great shape/i);
    expect(gradeVerdict("B+")).toMatch(/reviewing/i);
    expect(gradeVerdict("C")).toMatch(/attention/i);
    expect(gradeVerdict("F")).toMatch(/action needed/i);
  });
});

describe("explainAlert", () => {
  it("explains a new device and offers both block and trust when it has a device", () => {
    const guide = explainAlert({ title: "New device connected", device_id: 4, description: "x" });
    expect(guide.kind).toBe("new_device");
    expect(guide.meaning).toMatch(/hasn't approved/i);
    expect(guide.canBlock).toBe(true);
    expect(guide.canTrust).toBe(true);
  });

  it("offers block but not trust for a malicious connection", () => {
    const guide = explainAlert({ title: "Suspicious connection: 203.0.113.9", device_id: 4 });
    expect(guide.kind).toBe("malicious");
    expect(guide.canBlock).toBe(true);
    expect(guide.canTrust).toBe(false);
  });

  it("never offers device actions for an over-the-air deauth attack", () => {
    const guide = explainAlert({ title: "Wi-Fi Deauthentication Attack Detected", device_id: 7 });
    expect(guide.kind).toBe("deauth");
    expect(guide.action).toMatch(/protected management frames/i);
    expect(guide.canBlock).toBe(false);
    expect(guide.canTrust).toBe(false);
  });

  it("says what encrypted DNS is, and never offers to block a phone for looking for it", () => {
    const tried = explainAlert({ title: "This device tried to use its own encrypted DNS", device_id: 7 });
    expect(tried.meaning).toBe("This device looked for its own encrypted DNS, which would skip Home Radar's protection. Browsers and phones often do this on their own. Home Radar did not let it through.");
    expect(tried).toMatchObject({ action: "You don't need to do anything.", canBlock: false, canTrust: false });
    const using = explainAlert({ title: "This device may be using its own encrypted DNS", device_id: 7 });
    expect(using.action).toMatch(/turn off “Secure DNS”.*“Block outside private DNS services”/);
    expect(using).toMatchObject({ canBlock: false, canTrust: false });
    setLanguage("es");
    try {
      expect(explainAlert({ title: "This device tried to use its own encrypted DNS" }).action).toBe("No tienes que hacer nada.");
      expect(explainAlert({ title: "This device may be using its own encrypted DNS" }).action).toMatch(/activa “Bloquear servicios externos de DNS privado”/);
    } finally {
      setLanguage("en");
    }
  });

  it("flags demo-mode alerts as simulated", () => {
    expect(explainAlert({ title: "x", description: "(Simulated for demonstration.)" }).simulated).toBe(true);
    expect(explainAlert({ title: "x", description: "real" }).simulated).toBe(false);
  });

  it("falls back to a generic explanation for unknown alerts", () => {
    expect(explainAlert({ title: "Something odd" }).kind).toBe("general");
  });
});

describe("reportTips", () => {
  it("leads with the household's actual problems and always returns three steps", () => {
    const tips = reportTips({
      devices: [
        { id: 1, hostname: "cam", is_authorized: 0, trust_score: 40 },
        { id: 2, hostname: "laptop", is_authorized: 1, trust_score: 95 },
      ],
      alerts: [{ title: "Suspicious connection: 1.2.3.4", severity: "critical" }],
    });
    expect(tips).toHaveLength(3);
    expect(tips[0]).toMatch(/review 1 new device/i);
    expect(tips[1]).toMatch(/1 high-priority alert/i);
    expect(tips[2]).toMatch(/check cam/i);
  });

  it("falls back to general advice for a quiet network", () => {
    const tips = reportTips({ devices: [], alerts: [] });
    expect(tips).toHaveLength(3);
    expect(tips[0]).toMatch(/router's admin password/i);
  });
});

describe("copy helpers", () => {
  it("pluralizes counts", () => {
    expect(plural(1, "open alert")).toBe("1\u00a0open alert");
    expect(plural(2, "open alert")).toBe("2\u00a0open alerts");
    expect(plural(2, "device needs", "devices need")).toBe("2\u00a0devices need");
  });

  it("leads the overview with what actually needs attention", () => {
    expect(overviewHeadline({ alerts: [], devices: [] }).text).toMatch(/nothing needs you/i);
    expect(overviewHeadline({ alerts: [], devices: [{ is_authorized: 0 }] }).text).toMatch(/^your home is protected\. 1\sdevice needs your review/i);
    expect(overviewHeadline({ alerts: [], devices: [{ is_authorized: 0 }], score: 74 }).text).toMatch(/^home radar is protecting your home\. 1\sdevice needs/i);
    expect(overviewHeadline({ alerts: [{ severity: "critical" }], devices: [] }).tone).toBe("danger");
  });

  it("only hints at what a vendor's chips usually power", () => {
    expect(vendorHint("Espressif Inc.")).toMatch(/usually power smart plugs/i);
    expect(vendorHint("Unknown Co")).toBe("");
  });

  it("turns developer errors into calm household language", () => {
    expect(friendlyError("SMTP host, sender, and recipient must be configured")).toMatch(/weekly email is off/i);
    expect(friendlyError("<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED]>")).toMatch(/couldn't update just now/i);
  });
});

describe("formatClock", () => {
  it("turns 24-hour times into friendly 12-hour times", () => {
    expect(formatClock("21:00")).toBe("9:00\u00a0PM");
    expect(formatClock("07:00:00")).toBe("7:00\u00a0AM");
    expect(formatClock("00:30")).toBe("12:30\u00a0AM");
    expect(formatClock("12:05")).toBe("12:05\u00a0PM");
  });

  it("returns nothing for values that aren't times", () => {
    expect(formatClock("25:99")).toBe("");
    expect(formatClock(null)).toBe("");
  });
});

describe("vulnerabilitySummary", () => {
  it("talks about the maker's products, not this device", () => {
    const text = vulnerabilitySummary({ status: "catalog_matches", kev_count: 1, brand: "TP-Link", advice: "x" });
    expect(text).toBe("1 known exploited vulnerability affects products from TP-Link.");
    expect(text).not.toMatch(/your device/i);
  });

  it("falls back to the server's advice for everything else", () => {
    expect(vulnerabilitySummary({ status: "chip_maker", kev_count: 0, advice: "Espressif makes network chips." })).toBe("Espressif makes network chips.");
  });
});

describe("reportTips with household insights", () => {
  it("adds a real vulnerability step and a bedtime suggestion", () => {
    const tips = reportTips({
      devices: [{ id: 1, device_type: "tablet", is_authorized: 1, trust_score: 90, hostname: "Kids tablet" }],
      alerts: [],
      extras: {
        vulnerabilities: { devices: [{ name: "Router", status: "catalog_matches", kev_count: 2, brand: "NETGEAR" }] },
        bedtime: { devices: [] },
      },
    });
    expect(tips[0]).toMatch(/update router: 2 known exploited vulnerabilities affect products from NETGEAR/i);
    expect(tips.some((tip) => /set a bedtime/i.test(tip))).toBe(true);
  });
});

describe("overviewHeadline counts", () => {
  it("uses the real open-alert count, not just the critical ones", () => {
    const alerts = [{ severity: "critical" }, { severity: "warn" }, { severity: "warn" }];
    expect(overviewHeadline({ alerts, devices: [], openAlerts: 3 }).text).toMatch(/caught something\. 3\salerts need you/i);
    expect(overviewHeadline({ alerts: [{ severity: "warn" }], devices: [], openAlerts: 4 }).text).toMatch(/4\salerts need your review/i);
    expect(overviewHeadline({ alerts: [{ severity: "warn" }], devices: [{ is_authorized: 0 }] }).text).toMatch(/1\salert needs your review/i);
  });
});

describe("deviceName", () => {
  afterEach(() => setLanguage("en"));
  const full = { display_name: "Dad's phone", friendly_name: "Pixel 8", hostname: "pixel-8", model: "GKWS6", vendor: "Google", device_type: "phone", mac_randomized: 1 };

  it("prefers display name, then friendly name, hostname and model", () => {
    expect(deviceName(full)).toBe("Dad's phone");
    expect(deviceName({ ...full, display_name: "" })).toBe("Pixel 8");
    expect(deviceName({ ...full, display_name: null, friendly_name: " " })).toBe("pixel-8");
    expect(deviceName({ ...full, display_name: null, friendly_name: null, hostname: null })).toBe("GKWS6");
  });

  it("names an unnamed private-address device by its type", () => {
    expect(deviceName({ device_type: "phone", mac_randomized: true, vendor: "Apple" })).toBe("Phone (private address)");
    expect(deviceName({ device_type: "unknown", mac_randomized: 1 })).toBe("Device (private address)");
  });

  it("falls back to maker plus type, then the maker alone, then unknown", () => {
    expect(deviceName({ vendor: "Apple", device_type: "phone" })).toBe("Apple phone");
    expect(deviceName({ vendor: "Samsung", device_type: "smart_tv" })).toBe("Samsung smart TV");
    expect(deviceName({ vendor: "Acme", device_type: "iot_camera" })).toBe("Acme camera");
    expect(deviceName({ vendor: "Shenzhen Foo", brand: "Wyze", device_type: "iot_camera" })).toBe("Wyze camera");
    expect(deviceName({ vendor: "Wi-Fi Alliance" })).toBe("Wi-Fi Alliance");
    expect(deviceName({})).toBe("Unknown device");
    expect(deviceName(undefined)).toBe("Unknown device");
  });

  it("never shows the legacy randomized-MAC placeholder as a name or maker", () => {
    const legacy = { vendor: "Private / randomized MAC", device_type: "tablet" };
    expect(deviceName(legacy)).toBe("Tablet (private address)");
    expect(deviceName({ vendor: "Private / randomized MAC" })).toBe("Device (private address)");
    expect(deviceMaker(legacy)).toBe("");
    expect(deviceSubtitle(legacy)).toBe("Tablet · Uses a private Wi-Fi address");
    expect(deviceSubtitle(legacy)).not.toMatch(/randomized/i);
  });

  it("builds the maker subtitle from brand, product family and vendor", () => {
    expect(deviceMaker({ brand: "Amazon", product_family: "Echo", vendor: "Amazon Technologies Inc." })).toBe("Amazon Echo");
    expect(deviceMaker({ brand: "Apple", product_family: "Apple TV" })).toBe("Apple TV");
    expect(deviceMaker({ vendor: "Dell" })).toBe("Dell");
    expect(deviceSubtitle({ device_type: "laptop", vendor: "Dell" })).toBe("Laptop · Dell");
    expect(deviceMakerLabel({ mac_randomized: 1, brand: "Apple" })).toBe("Apple");
    expect(deviceMakerLabel({ mac_randomized: 1 })).toBe("Uses a private Wi-Fi address");
    expect(deviceMakerLabel({})).toBe("Unknown maker");
  });

  it("uses the backend's display_name when it is a real name", () => {
    const base = { custom_name: null, friendly_name: null, hostname: null, model: null, vendor: "Apple", device_type: "phone" };
    expect(deviceName({ ...base, custom_name: "Mamá", display_name: "Mamá" })).toBe("Mamá");
    // The backend tidies announced names ("Anas-iPhone.local" -> "Anas iPhone").
    expect(deviceName({ ...base, hostname: "Anas-iPhone.local", display_name: "Anas iPhone" })).toBe("Anas iPhone");
    expect(deviceName({ ...base, friendly_name: "Living Room TV", hostname: "tizen-1", display_name: "Living Room TV" })).toBe("Living Room TV");
  });

  it("rebuilds the backend's made-up descriptions so they follow the language", () => {
    const base = { custom_name: null, friendly_name: null, hostname: null, model: null };
    const plug = { ...base, vendor: "Espressif", device_type: "iot_device", display_name: "Espressif smart device", uses_private_address: false };
    const tv = { ...base, vendor: "Samsung Electronics Co.,Ltd", device_type: "smart_tv", display_name: "Samsung TV" };
    const hidden = { ...base, vendor: null, device_type: "unknown", display_name: "Unknown device", uses_private_address: true };
    const junkHost = { ...base, hostname: "unknown", vendor: "Dell", device_type: "laptop", display_name: "Dell device" };
    // English readers get the backend's wording, so no page names one device two ways.
    expect(deviceName(plug)).toBe("Espressif smart device");
    expect(deviceName(tv)).toBe("Samsung TV");
    expect(deviceName(hidden)).toBe("Device (private address)");
    expect(deviceName(junkHost)).toBe("Dell device");
    expect(deviceName({ ...base, vendor: null, device_type: "printer", display_name: "Printer" })).toBe("Printer");
    expect(deviceName({ ...base, vendor: null, device_type: "unknown", display_name: "Unknown device" })).toBe("Unknown device");
    expect(usesPrivateAddress(hidden)).toBe(true);
    expect(deviceSubtitle(hidden)).toBe("Unknown · Uses a private Wi-Fi address");
    setLanguage("es");
    expect(deviceName(plug)).toBe("Dispositivo inteligente Espressif");
    expect(deviceName(junkHost)).toBe("Laptop Dell");
    expect(deviceName(hidden)).toBe("Dispositivo (dirección privada)");
    expect(deviceName({ ...base, vendor: "LCFC(HeFei) Electronics Technology co., ltd", vendor_name: "Lenovo", device_type: "computer", display_name: "Lenovo computer" })).toBe("Computadora Lenovo");
    expect(deviceName({ ...base, vendor: "Espressif", brand: "Shelly", device_type: "iot_device", display_name: "Shelly smart device" })).toBe("Dispositivo inteligente Shelly");
    expect(deviceName({ ...base, vendor: "Acme, Inc.", vendor_name: "Acme", device_type: "unknown", display_name: "Acme device" })).toBe("Dispositivo Acme");
    expect(deviceName({ ...base, vendor: null, device_type: "phone", display_name: "Phone (private address)", uses_private_address: true })).toBe("Teléfono (dirección privada)");
    expect(deviceName({ ...base, vendor: null, device_type: "unknown", display_name: "Unknown device" })).toBe("Dispositivo desconocido");
  });

  it("shows the maker as people say it, not the company's registered name", () => {
    expect(deviceMaker({ vendor: "Apple, Inc.", vendor_name: "Apple" })).toBe("Apple");
    expect(deviceSubtitle({ device_type: "laptop", vendor: "LCFC(HeFei) Electronics Technology co., ltd", vendor_name: "Lenovo" })).toBe("Laptop · Lenovo");
  });

  it("names a report row like the device it is about", () => {
    const row = { device_id: 4, name: "Phone (private address)", display_name: "Phone (private address)", custom_name: null, hostname: null, device_type: "phone", uses_private_address: true };
    expect(entryName(row)).toBe("Phone (private address)");
    expect(entryName({ device_id: 4, name: "Kitchen" })).toBe("Kitchen");
    setLanguage("es");
    expect(entryName(row)).toBe("Teléfono (dirección privada)");
    expect(entryName({ device_id: null, name: "Unrecognized device" })).toBe("Dispositivo no reconocido");
    expect(entryName({ ...row, name: "Mom's phone", custom_name: "Mom's phone", display_name: "Mom's phone" })).toBe("Mom's phone");
  });

  it("translates the generated names into Spanish", () => {
    setLanguage("es");
    expect(deviceName({ device_type: "phone", mac_randomized: 1 })).toBe("Teléfono (dirección privada)");
    expect(deviceName({ device_type: "unknown", mac_randomized: 1 })).toBe("Dispositivo (dirección privada)");
    expect(deviceName({ vendor: "Apple", device_type: "phone" })).toBe("Teléfono Apple");
    expect(deviceSubtitle({ device_type: "phone", mac_randomized: 1 })).toBe("Teléfono · Usa una dirección Wi-Fi privada");
  });
});

describe("names and makers", () => {
  const twin = { vendor: "Espressif", brand: "Espressif", device_type: "iot_device", custom_name: null, display_name: "Espressif smart device" };
  it("tells two devices with one name apart by their address, and only those", () => {
    expect(distinctNames([{ ...twin, ip: "192.168.1.5" }, { ...twin, ip: "192.168.1.6" }, { display_name: "Lamp", custom_name: "Lamp", ip: "192.168.1.7" }]))
      .toEqual(["Espressif smart device · 192.168.1.5", "Espressif smart device · 192.168.1.6", "Lamp"]);
    expect(distinctNames(undefined)).toEqual([]);
  });
  it("keeps a maker's own name when there is no nicer one", () => {
    expect(deviceMaker({ vendor: "Nintendo Co.,Ltd" })).toMatch(/^Nintendo/);
    expect(deviceName({ vendor: "Nintendo Co.,Ltd", device_type: "game_console" })).toMatch(/^Nintendo.* game console$/i);
  });
});
