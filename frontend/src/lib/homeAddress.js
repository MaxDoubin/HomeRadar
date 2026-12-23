const PRIVATE_IPV4 = /^(10|192\.168|172\.(1[6-9]|2\d|3[01]))(\.\d{1,3}){2,3}$/;

// What the server writes in its steps where it doesn't know the address (backend/protection.py).
export const NO_ADDRESS = "this appliance's IP address";

// The address this page was opened at, when that is one on the home network. In a container
// the appliance can't see the computer's address, but the browser just used it.
export function openedAt(location = window.location) {
  return PRIVATE_IPV4.test(location.hostname || "") ? location.hostname : null;
}
