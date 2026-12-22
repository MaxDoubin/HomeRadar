// Buttons are switched off while they work ("Saving…"), and a browser takes the keyboard
// focus away from a control that is switched off. This gives it back once the control is on
// again, unless the person has moved on in the meantime. Returns a function that stops it.
export function keepFocus(root = document) {
  let last = null;
  const onFocus = (event) => { last = event.target; };
  const onPress = (event) => { if (last && !last.contains(event.target)) last = null; };
  const observer = new MutationObserver((records) => {
    for (const { target } of records) {
      const lost = !root.activeElement || root.activeElement === root.body;
      if (target === last && !target.disabled && target.isConnected && lost) target.focus({ preventScroll: true });
    }
  });
  root.addEventListener("focusin", onFocus);
  root.addEventListener("pointerdown", onPress, true);
  observer.observe(root.documentElement, { subtree: true, attributes: true, attributeFilter: ["disabled"] });
  return () => {
    root.removeEventListener("focusin", onFocus);
    root.removeEventListener("pointerdown", onPress, true);
    observer.disconnect();
  };
}
