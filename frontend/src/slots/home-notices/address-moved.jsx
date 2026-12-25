import React from "react";
import { AddressMoved } from "../../components/AddressMoved";
import { addressMoved } from "../../lib/protectionApi";

// This computer has another address than the router knows: websites may not open at home.
// After "Yes, I moved it" the Protection page takes over; it thanks the family, watches the
// devices come back and offers the new rescue card.
function Card({ data, onNavigate }) {
  return <AddressMoved address={data} onConfirmed={() => onNavigate("Protection")} />;
}

export default {
  id: "address-moved",
  priority: 100,
  live: (features, { protection }) => (addressMoved(protection) ? protection.address : null),
  Card,
};
