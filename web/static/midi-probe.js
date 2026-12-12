"use strict";
// Looks for a pedal among the browser's MIDI devices, to find out whether the site could talk to
// it (step 1 of a Send button for the Ampero). It lists every MIDI port, and if one looks like the
// pedal, sends it the standard MIDI "who are you?" message (Universal Identity Request, which
// changes nothing on any device) and records any answer for a moment. Nothing else is sent.
window.MidiProbe = (() => {
  const hex = (bytes) => [...bytes].map((b) => b.toString(16).padStart(2, "0").toUpperCase()).join(" ");
  const IDENTITY = [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function run(match = /ampero|hotone/i, listenMs = 1500) {
    if (!navigator.requestMIDIAccess) {
      throw new Error(window.isSecureContext ? "This browser can't use MIDI devices. Use Chrome or Edge on a computer."
        : "MIDI only works on a secure page: open the site as http://localhost or https://….");
    }
    let access;
    try {
      access = await navigator.requestMIDIAccess({ sysex: true });
    } catch {
      throw new Error("MIDI access was refused. Allow MIDI (with SysEx) for this site in the browser's site settings, then try again.");
    }
    const port = (p, dir) => ({ dir, name: p.name || "(no name)", maker: p.manufacturer || "", state: p.state, id: p.id });
    const ports = [...[...access.inputs.values()].map((p) => port(p, "in")), ...[...access.outputs.values()].map((p) => port(p, "out"))];
    const looks = (p) => match.test(`${p.name} ${p.maker}`);
    const found = ports.filter(looks);
    const replies = [];
    const outs = [...access.outputs.values()].filter((p) => looks(port(p, "out")));
    const ins = [...access.inputs.values()].filter((p) => looks(port(p, "in")));
    if (outs.length) {
      const listen = (ev) => replies.push({ from: ev.target.name, bytes: hex(ev.data) });
      ins.forEach((i) => i.addEventListener("midimessage", listen));
      for (const o of outs) o.send(IDENTITY);
      await sleep(listenMs);
      ins.forEach((i) => i.removeEventListener("midimessage", listen));
    }
    return { ports, found, sentIdentity: outs.length > 0, replies, browser: navigator.userAgent };
  }

  // The result as plain text, to paste into a message.
  function report(r) {
    return [
      `MIDI ports the browser sees: ${r.ports.length || "none"}`,
      ...r.ports.map((p) => `  ${p.dir.padEnd(3)} ${p.name}${p.maker ? ` (${p.maker})` : ""} [${p.state}]`),
      `Looks like the pedal: ${r.found.length ? r.found.map((p) => `${p.dir} ${p.name}`).join(", ") : "no"}`,
      r.sentIdentity ? `Identity request sent; answers: ${r.replies.length || "none"}` : "Identity request not sent (no matching output)",
      ...r.replies.map((x) => `  ${x.from}: ${x.bytes}`),
      `Browser: ${r.browser}`,
    ].join("\n");
  }

  return { run, report };
})();
