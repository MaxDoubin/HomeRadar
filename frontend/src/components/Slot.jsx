import React from "react";
import { SLOTS, useSlot } from "../lib/slots";

// Hides what breaks inside it instead of taking the whole page away. React writes the error
// to the console by itself.
export class Guard extends React.Component {
  constructor(props) {
    super(props);
    this.state = { broken: false };
  }

  static getDerivedStateFromError() {
    return { broken: true };
  }

  componentDidCatch() {
    this.props.onBroken?.();
  }

  render() {
    return this.state.broken ? null : this.props.children;
  }
}

// Draws what features have put into one place of a page (lib/slots.js); nothing when nobody did.
//   only   which entries belong here, such as (entry) => entry.group === "rules"
//   limit  the most this place may show
//   wrap   (entry, part) => a frame around each of them
// Everything else is handed to the parts.
export function Slot({ name, only, limit = Infinity, wrap, ...props }) {
  const Part = SLOTS[name];
  return useSlot(name).filter((entry) => !only || only(entry)).slice(0, limit).map((entry) => {
    const Show = entry[Part];
    const part = <Show {...props} />;
    return <Guard key={entry.id}>{wrap ? wrap(entry, part) : part}</Guard>;
  });
}
