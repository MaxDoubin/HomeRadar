import React, { useEffect, useRef } from "react";
import { Icon } from "../icons";
import { CopyValue } from "./CopyValue";
import { setAddressReserved } from "../lib/protectionApi";
import { useSaving } from "../hooks/useSaving";
import { t } from "../lib/i18n";

// Phones and computers can invent a Wi-Fi hardware address; the second digit gives it away.
const looksPrivate = (mac) => /^.[26AE]/i.test(mac || "");

function FixedAddress({ address }) {
  return <details className="isp-note" open={address.keeps_changing || undefined}>
    <summary>{t("If your router can't do this, or the address keeps changing")}</summary>
    {address.keeps_changing && <p><b>{t("It has changed {count} times in the last three months.", { count: address.changes })}</b></p>}
    <p>{t("Try the reservation above first. If your router can't do that, give this computer a fixed address yourself. Home Radar can't change its own address, so this happens in the computer's own settings:")}</p>
    <ol className="step-list">
      <li>{t("On this computer, open the network settings and choose the connection it uses. On Windows, look for IP assignment. On a Mac, look for TCP/IP. On Linux, look for IPv4.")}</li>
      <li>{t("Change it from automatic (DHCP) to manual.")}</li>
      <li>{t("Type these values, and leave the DNS server as it is now:")}
        <dl className="address-values">
          <div><dt>{t("Address")}</dt><dd>{address.address}</dd></div>
          <div><dt>{t("Subnet mask")}</dt><dd>{address.netmask || t("the one shown there now")}</dd></div>
          <div><dt>{t("Router or gateway")}</dt><dd>{address.router || t("the one shown there now")}</dd></div>
        </dl>
      </li>
      <li>{t("Save, then come back here and run the protection test.")}</li>
    </ol>
    <p className="subtle">{t("If you can, set your router to start handing out addresses after this one, so no other device gets the same number.")}</p>
  </details>;
}

function Ipv6Hint({ servers }) {
  if (!servers?.length) return null;
  return <details className="isp-note">
    <summary>{t("Some devices might be able to skip Home Radar")}</summary>
    <p>{t("Your network also seems to offer a name server over IPv6, the newer kind of internet address: {servers}. Devices that use it may look up websites without asking Home Radar. It's only a possibility.", { servers: servers.join(", ") })}</p>
    <ul>
      <li>{t("How to tell: if a phone keeps showing “Not yet” on the Protection page after you change the router, open its Wi-Fi details and look for a DNS address with colons, like fe80::1.")}</li>
      <li>{t("What to do: in your router, look for IPv6 DNS or DNSv6 and turn it off. If you can't find it, turning IPv6 off in the router also works in most homes.")}</li>
    </ul>
  </details>;
}

// "Keep this address": why it matters, how to reserve it in the router, and a green tick once
// it is steady. `address` is the `address` block of GET /protection/setup.
export function KeepAddress({ address, as: Heading = "h3", onChange }) {
  const { busy, error, save, button } = useSaving();
  const answer = useRef(null); // the green line, or the button that is there without it
  const pressed = useRef(false);
  const reserved = Boolean(address?.reserved);
  // The button that was pressed disappears, so focus moves to what took its place.
  useEffect(() => {
    if (pressed.current) answer.current?.focus();
    pressed.current = false;
  }, [reserved]);
  if (!address || address.state === "no_network") return null;
  const setReserved = (value) => save(async () => {
    const next = await setAddressReserved(address.address, value);
    pressed.current = true;
    onChange?.(next);
  });
  const title = <Heading>{t("Keep this address")}</Heading>;
  if (address.state === "unknown") return <div className="dns-guide-step keep-address" data-testid="keep-address">
    {title}
    <p>{t("Home Radar runs inside a container (Docker), so it can't see this computer's address or warn you when it changes. Reserve the address of the computer that runs Docker in your router, so it always stays the same.")}</p>
  </div>;

  // Right after a move the address can already be a fixed one: only the router is behind.
  const steady = address.state === "steady" || address.reserved || address.temporary === false;
  return <div className="dns-guide-step keep-address" data-testid="keep-address">
    {title}
    {address.simulated && <p><em className="sim-tag">{t("Simulated")}</em> {t("This is a demo, so these addresses are made up.")}</p>}
    <div role="status">{steady && <p className="notice good address-steady" ref={reserved ? answer : undefined} tabIndex={-1}><Icon name="check" /><span>{address.reserved
      ? t("Done. You told us your router keeps {address} for this computer.", { address: address.address })
      : t("Good: this computer has a fixed address, so {address} stays the same.", { address: address.address })}</span></p>}</div>
    {steady
      ? address.reserved
        ? <p><button type="button" className="text-button" onClick={() => setReserved(false)} {...button}>{t("Undo: I haven't reserved it")}</button></p>
        : <p className="subtle">{t("If you can, reserve it in your router too, so no other device gets the same number.")}</p>
      : <>
        <p>{address.temporary === null
          ? t("Home Radar can't tell on this computer whether its address can change, so it's safest to make sure it doesn't. If it changes, your router sends everyone to the wrong place and websites stop opening at home.")
          : t("Your router only lends this address and can give out another one later, for example after a power cut. Then it would send everyone to the wrong place, and websites would stop opening at home. A reservation prevents that:")}</p>
        <ol className="step-list">
          <li>{t("Open your router's settings page and sign in.")}{address.router && <> {t("It's usually at {address}.", { address: address.router })}</>}</li>
          <li>{t("Look for “Address reservation”, “DHCP reservation” or “Static lease”. It's often under LAN or DHCP.")}</li>
          <li>{address.mac
            ? <>{t("Pick this computer from the list, or type its hardware address (MAC):")}<CopyValue small hardware value={address.mac} label={t("Hardware address {address}", { address: address.mac })} /></>
            : t("Pick this computer from the list. It's the device with the address {address}.", { address: address.address })}</li>
          <li>{t("Enter {address} as the address to keep, and save.", { address: address.address })}</li>
        </ol>
        {looksPrivate(address.mac) && <p className="notice warn">{t("This hardware address may be a private one that changes by itself. If this computer uses Wi-Fi, turn off private or random addresses for your network first, then reload this page.")}</p>}
        <p><button type="button" className="primary" ref={answer} onClick={() => setReserved(true)} disabled={address.simulated} {...button}>{busy ? t("Saving…") : t("I've reserved it")}</button></p>
      </>}
    {error && <p className="inline-error" role="alert">{error}</p>}
    {!steady && <FixedAddress key={String(address.keeps_changing)} address={address} />}
    <Ipv6Hint servers={address.ipv6_name_servers} />
  </div>;
}
