// Opens a page at the part a link asked for: scrolls there and moves the focus to its heading.
// Cards further up may still be loading and grow afterwards, so the heading is kept in place
// until the page has settled, or until the person scrolls, taps, types or goes elsewhere.
// `scrollTo` is what to bring to the top when that is not the heading itself. Returns a
// function that lets go; there is only ever one part held in place.
const SETTLE_MS = 10_000;
const PERSON = ["wheel", "touchstart", "pointerdown", "keydown"];
let letGo = () => {};

export function openAt(heading, scrollTo = heading) {
  letGo();
  const show = () => scrollTo.scrollIntoView?.({ block: "start" });
  if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
  show();
  heading.focus({ preventScroll: true });
  if (typeof ResizeObserver === "undefined") return letGo;

  const watch = new ResizeObserver(show);
  watch.observe(heading.closest(".content") || document.body);
  const onFocus = (event) => { if (event.target !== heading) stop(); };
  const timer = setTimeout(() => stop(), SETTLE_MS);
  function stop() {
    watch.disconnect();
    clearTimeout(timer);
    PERSON.forEach((name) => window.removeEventListener(name, stop, true));
    window.removeEventListener("focusin", onFocus);
  }
  PERSON.forEach((name) => window.addEventListener(name, stop, { capture: true, passive: true }));
  window.addEventListener("focusin", onFocus);
  letGo = stop;
  return stop;
}
