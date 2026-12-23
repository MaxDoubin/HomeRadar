/* Home Radar kiosk status screen.
 * Kept in its own same-origin file because the appliance CSP is
 * "script-src 'self'", which blocks inline scripts. */
(function () {
  "use strict";
  // The appliance sends the letter itself (security_grade in /status). These
  // cutoffs mirror backend/monitor/household_grade.py and are only a fallback
  // for an older appliance that sends a bare score.
  var CUTOFFS = [[97, "A+"], [90, "A"], [80, "B"], [70, "C"], [60, "D"]];

  var DICT = {
    en: {
      title: "Home Radar Status",
      subtitle: "Your household network is being watched over.",
      summaryLabel: "Network summary",
      extrasLabel: "Protection and internet",
      connecting: "CONNECTING",
      reconnecting: "RECONNECTING",
      unknown: "STATUS UNKNOWN",
      quiet: "NO OPEN ALERTS",
      limited: "ONLINE",
      limitedNote: "Details are only shown on the appliance's own screen, or on a paired device in the dashboard.",
      gettingStarted: "Getting started",
      openAlert: "{n} OPEN ALERT",
      openAlerts: "{n} OPEN ALERTS",
      grade: "SECURITY GRADE",
      devices: "DEVICES",
      alerts: "OPEN ALERTS",
      scoreTitle: "Score {n} out of 100",
      protection: "PROTECTION",
      internet: "INTERNET",
      prot_protected: "Protected",
      prot_partial: "Partly protected",
      prot_unprotected: "Not protected",
      prot_off: "Filtering off",
      protCount: "{a} of {b} devices protected",
      net_online: "Online",
      net_degraded: "Slow or unstable",
      net_offline: "Offline",
      net_unknown: "Not checked yet",
      lanIntro: "Open the dashboard from any device on your network: ",
      lanPairing: "First-time pairing code: see the appliance log (PAIRING CODE)."
    },
    es: {
      title: "Estado de Home Radar",
      subtitle: "Home Radar cuida la red de tu hogar.",
      summaryLabel: "Resumen de la red",
      extrasLabel: "Protección e internet",
      connecting: "CONECTANDO",
      reconnecting: "RECONECTANDO",
      unknown: "ESTADO DESCONOCIDO",
      quiet: "SIN ALERTAS ABIERTAS",
      limited: "EN LÍNEA",
      limitedNote: "Los detalles solo se muestran en la pantalla de la propia computadora, o en el panel desde un dispositivo vinculado.",
      gettingStarted: "Primeros pasos",
      openAlert: "{n} ALERTA ABIERTA",
      openAlerts: "{n} ALERTAS ABIERTAS",
      grade: "CALIFICACIÓN DE SEGURIDAD",
      devices: "DISPOSITIVOS",
      alerts: "ALERTAS ABIERTAS",
      scoreTitle: "Puntaje {n} de 100",
      protection: "PROTECCIÓN",
      internet: "INTERNET",
      prot_protected: "Protegido",
      prot_partial: "Protección parcial",
      prot_unprotected: "Sin protección",
      prot_off: "Filtrado desactivado",
      protCount: "{a} de {b} dispositivos protegidos",
      net_online: "En línea",
      net_degraded: "Lento o inestable",
      net_offline: "Sin conexión",
      net_unknown: "Aún sin comprobar",
      lanIntro: "Abre el panel desde cualquier dispositivo de tu red: ",
      lanPairing: "Código de vinculación inicial: consulta el registro de la computadora (PAIRING CODE)."
    }
  };

  // Language: ?lang= wins, then the dashboard's saved choice, then the browser.
  function pickLanguage() {
    var q = /[?&]lang=([a-zA-Z-]+)/.exec(window.location.search);
    var choice = q ? q[1] : null;
    if (!choice) {
      try { choice = window.localStorage.getItem("homeradar-language"); } catch (e) { choice = null; }
    }
    if (!choice) choice = navigator.language || "";
    return /^es/i.test(String(choice)) ? "es" : "en";
  }
  var lang = pickLanguage();
  var T = DICT[lang];
  function t(key, vars) {
    var s = T[key] || DICT.en[key] || key;
    if (vars) for (var k in vars) s = s.replace("{" + k + "}", vars[k]);
    return s;
  }
  function byId(id) { return document.getElementById(id); }

  document.documentElement.lang = lang;
  document.title = t("title");
  var nodes = document.querySelectorAll("[data-i18n]");
  for (var i = 0; i < nodes.length; i++) nodes[i].textContent = t(nodes[i].getAttribute("data-i18n"));
  byId("summary").setAttribute("aria-label", t("summaryLabel"));
  byId("extras").setAttribute("aria-label", t("extrasLabel"));

  var els = {
    score: byId("score"), devices: byId("devices"), alerts: byId("alerts"),
    state: byId("state"), text: byId("state-text"), lan: byId("lan"), note: byId("note"),
    extras: byId("extras"),
    protCard: byId("protection-card"), prot: byId("protection"), protDetail: byId("protection-detail"),
    netCard: byId("internet-card"), net: byId("internet")
  };

  function grade(score) {
    for (var i = 0; i < CUTOFFS.length; i++) if (score >= CUTOFFS[i][0]) return CUTOFFS[i][1];
    return "F";
  }
  function num(value) { return typeof value === "number" && isFinite(value) ? value : null; }
  // Letter for the grade card. A household that has not reviewed anything yet
  // is "getting started" and has no letter; never invent one for it.
  function gradeText(s, score) {
    var g = s && s.security_grade;
    if (g && typeof g === "object") {
      if (typeof g.letter === "string" && /^[A-F][+-]?$/.test(g.letter)) return g.letter;
      if (g.state === "getting_started") return t("gettingStarted");
      return "--";
    }
    return score === null ? "--" : grade(score);
  }
  function show(value) { return value === null ? "--" : String(value); }
  // Only touch the DOM on change so the live region is not re-announced every poll.
  function setText(el, text) { if (el.textContent !== text) el.textContent = text; }
  function setState(cls, text) {
    if (els.state.className !== cls) els.state.className = cls;
    setText(els.text, text);
    document.title = "Home Radar - " + text;
  }

  // The kiosk launcher passes the appliance's LAN address in the URL hash.
  var lanMatch = /[#&]lan=([^&]+)/.exec(window.location.hash);
  var lanUrl = window.location.origin;
  try { if (lanMatch) lanUrl = decodeURIComponent(lanMatch[1]); } catch (e) { /* keep origin */ }
  if (/^https?:\/\/[\w.:\-]+$/.test(lanUrl) && !/127\.0\.0\.1|localhost/.test(lanUrl)) {
    els.lan.textContent = t("lanIntro");
    var code = document.createElement("code");
    code.textContent = lanUrl;
    els.lan.appendChild(code);
    els.lan.appendChild(document.createElement("br"));
    els.lan.appendChild(document.createTextNode(t("lanPairing")));
  }

  async function getJson(path) {
    var r = await fetch(path, { cache: "no-store" });
    if (!r.ok) throw new Error(path + " " + r.status);
    return r.json();
  }

  var TONE = {
    protected: "ok", partial: "warn-t", unprotected: "bad-t", off: "warn-t",
    online: "ok", degraded: "warn-t", offline: "bad-t", unknown: ""
  };
  function showExtras() {
    els.extras.hidden = els.protCard.hidden && els.netCard.hidden;
  }

  // True while /status answers in its short form for unpaired remote devices.
  var limited = false;

  async function refresh() {
    try {
      var s = await getJson("/status");
      var score = num(s && s.security_score);
      var devices = num(s && s.device_count);
      var open = num(s && s.open_alert_count);
      var letter = gradeText(s, score);
      setText(els.score, letter);
      els.score.className = letter.length > 2 ? "words" : "";
      els.score.title = score === null || letter.length > 2 ? "" : t("scoreTitle", { n: score });
      setText(els.devices, show(devices));
      setText(els.alerts, show(open));
      // A device that is not the appliance and is not paired only gets
      // {"status": "ok"}: say so plainly instead of showing a warning.
      limited = open === null && devices === null && s && s.status === "ok";
      setText(els.note, limited ? t("limitedNote") : "");
      els.note.hidden = !limited;
      if (limited) setState("", t("limited"));
      else if (open === null) setState("warn", t("unknown"));
      else if (open > 0) setState(open >= 3 ? "bad" : "warn", t(open === 1 ? "openAlert" : "openAlerts", { n: open }));
      else setState("", t("quiet"));
    } catch (e) {
      setState("bad", t("reconnecting"));
    }
  }

  // Optional extras: each card stays hidden unless its endpoint answers with a known value.
  async function refreshExtras() {
    if (limited) {
      // Those routes need pairing from another device; don't ask for what will be refused.
      els.protCard.hidden = true;
      els.netCard.hidden = true;
      showExtras();
      return;
    }
    try {
      var p = await getJson("/protection/status");
      var level = p && p.level;
      if (!T["prot_" + level]) throw new Error("unknown level");
      setText(els.prot, t("prot_" + level));
      els.prot.className = TONE[level] || "";
      var a = num(p.protected_devices), b = num(p.total_devices);
      setText(els.protDetail, a !== null && b !== null && b > 0 && level !== "off" ? t("protCount", { a: a, b: b }) : "");
      els.protCard.hidden = false;
    } catch (e) {
      els.protCard.hidden = true;
    }
    try {
      var n = await getJson("/internet-health/status");
      var status = n && n.status;
      if (!T["net_" + status]) throw new Error("unknown status");
      setText(els.net, t("net_" + status));
      els.net.className = TONE[status] || "";
      els.netCard.hidden = false;
    } catch (e) {
      els.netCard.hidden = true;
    }
    showExtras();
  }

  refresh().then(refreshExtras);
  setInterval(refresh, 3000);
  setInterval(refreshExtras, 15000);
})();
