import React from "react";
import { SLOTS, useSlot } from "../lib/slots";

// Hides what breaks inside it instead of taking the whole page away. React writes the error
// to the console by itself. What broke gets another chance when `news` changes.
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

  componentDidUpdate(before, { broken }) {
    if (broken && this.state.broken && before.news !== this.props.news) this.setState({ broken: false });
  }

  render() {
    return this.state.broken ? null : this.props.children;
  }
}

// For pages with cards of their own: what stands above them (an order below 0) and below.
export const above = (entry) => (entry.order ?? 0) < 0;
export const below = (entry) => !above(entry);

function belongs(only, entry) {
  try {
    return !only || Boolean(only(entry));
  } catch (err) {
    console.error(`Home Radar: ${entry.id} could not tell whether it belongs here`, err);
    return false;
  }
}

// A component of its own, so that a frame that breaks is caught as well.
const Framed = ({ wrap, entry, part }) => wrap(entry, part);

// Draws what features have put into one place of a page (lib/slots.js); nothing when nobody did.
//   only   which entries belong here, such as (entry) => entry.group === "rules"
//   limit  the most this place may show
//   wrap   (entry, part) => a frame around each of them
//   news   when this changes, a part that broke is drawn again; the others stay as they are
// Everything else is handed to the parts.
export function Slot({ name, only, limit = Infinity, wrap, news, ...props }) {
  const Part = SLOTS[name];
  return useSlot(name).filter((entry) => belongs(only, entry)).slice(0, limit).map((entry) => {
    const Show = entry[Part];
    const part = <Show {...props} />;
    return <Guard key={entry.id} news={news}>{wrap ? <Framed wrap={wrap} entry={entry} part={part} /> : part}</Guard>;
  });
}
