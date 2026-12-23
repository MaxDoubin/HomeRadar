"use strict";
// Words for loading.html and error.html, which show while the dashboard (and its own
// translations) is not there yet. The page follows the computer's language.
const PAGE_TEXT = {
  en: {
    loadingTitle: "Starting Home Radar…",
    loadingBody: "Getting your network protection ready. The first launch can take a little longer, especially on an older computer.",
    loadingHint: "The dashboard opens automatically. No action needed.",
    loadingLabel: "Starting",
    restartingTitle: "Home Radar stopped for a moment",
    restartingBody: "It is starting again and will take you back to your page.",
    errorTitle: "Home Radar couldn't start",
    crashedTitle: "Home Radar keeps stopping",
    problems: {
      stopped: { message: "The part that watches your network stopped before it was ready." },
      timeout: { message: "Home Radar took too long to start. The computer may be very busy." },
      crashed: { message: "Home Radar stopped several times in the last few minutes. Choose Try again to start it." },
      missing: {
        message: "Part of Home Radar is missing. An antivirus program may have removed it.",
        needsDownload: true,
        steps: [
          "If an antivirus removed it, allow Home Radar there first.",
          "Download Home Radar, close this window and install it again. Your data is kept.",
        ],
      },
      "newer-data": {
        message: "Your data was saved by a newer version of Home Radar than this one. Nothing was changed.",
        needsDownload: true,
        steps: ["Download the newest version, close this window and install it. Your data is kept."],
      },
      "disk-full": {
        message: "This computer's disk is full, so Home Radar can't save anything.",
        steps: ["Empty the trash, or delete large files you no longer need.", "Then choose Try again."],
      },
    },
    thingsToTry: "Things to try",
    // For the problems above that have no steps of their own.
    steps: [
      "Quit Home Radar and open it again.",
      "Restart your computer, then try once more.",
      "If it keeps happening, share the details below when you ask for help.",
    ],
    retry: "Try again",
    download: "Download Home Radar",
    openLog: "Open log folder",
    details: "Technical details",
    noDetails: "No diagnostic output was captured.",
    fullLog: "Full log:",
    noLog: "There is no log yet.",
  },
  es: {
    loadingTitle: "Iniciando Home Radar…",
    loadingBody: "Preparando la protección de tu red. El primer inicio puede tardar un poco más, sobre todo en una computadora antigua.",
    loadingHint: "El panel se abre solo. No tienes que hacer nada.",
    loadingLabel: "Iniciando",
    restartingTitle: "Home Radar se detuvo un momento",
    restartingBody: "Se está iniciando de nuevo y te llevará a la página donde estabas.",
    errorTitle: "Home Radar no pudo iniciarse",
    crashedTitle: "Home Radar se detiene una y otra vez",
    problems: {
      stopped: { message: "La parte que vigila tu red se detuvo antes de estar lista." },
      timeout: { message: "Home Radar tardó demasiado en iniciarse. Puede que la computadora esté muy ocupada." },
      crashed: { message: "Home Radar se detuvo varias veces en los últimos minutos. Elige Intentar de nuevo para iniciarlo." },
      missing: {
        message: "Falta una parte de Home Radar. Puede que un antivirus la haya eliminado.",
        needsDownload: true,
        steps: [
          "Si un antivirus la eliminó, primero permite Home Radar en ese programa.",
          "Descarga Home Radar, cierra esta ventana y vuelve a instalarlo. Tus datos se conservan.",
        ],
      },
      "newer-data": {
        message: "Tus datos se guardaron con una versión de Home Radar más nueva que esta. No se cambió nada.",
        needsDownload: true,
        steps: ["Descarga la versión más reciente, cierra esta ventana e instálala. Tus datos se conservan."],
      },
      "disk-full": {
        message: "El disco de esta computadora está lleno, así que Home Radar no puede guardar nada.",
        steps: ["Vacía la papelera o borra archivos grandes que ya no necesites.", "Luego elige Intentar de nuevo."],
      },
    },
    thingsToTry: "Qué puedes probar",
    steps: [
      "Cierra Home Radar y vuelve a abrirlo.",
      "Reinicia la computadora e inténtalo otra vez.",
      "Si sigue pasando, comparte los detalles de abajo cuando pidas ayuda.",
    ],
    retry: "Intentar de nuevo",
    download: "Descargar Home Radar",
    openLog: "Abrir la carpeta del registro",
    details: "Detalles técnicos",
    noDetails: "No se capturó información de diagnóstico.",
    fullLog: "Registro completo:",
    noLog: "Todavía no hay registro.",
  },
};

function pickLanguage(locale) {
  return String(locale || "").toLowerCase().startsWith("es") ? "es" : "en";
}

function fillPage(document, locale) {
  const language = pickLanguage(locale);
  const text = PAGE_TEXT[language];
  document.documentElement.lang = language;
  for (const element of document.querySelectorAll("[data-t]")) element.textContent = text[element.dataset.t];
  for (const element of document.querySelectorAll("[data-t-label]")) {
    element.setAttribute("aria-label", text[element.dataset.tLabel]);
  }
  return text;
}

if (typeof module !== "undefined") module.exports = { PAGE_TEXT, fillPage, pickLanguage };
