"use strict";
// Talk to a Zoom G1 On / G1X On over USB MIDI (Web MIDI API, Chrome/Edge).
// The server builds the SysEx messages (zoom/sysex.py); this file only finds the pedal,
// asks who it is, and sends messages one at a time, waiting for replies where needed.

window.ZoomMidi = (() => {
  let access = null, input = null, output = null, identity = null;
  const listeners = new Set();
  const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(" ");
  const fromHex = (s) => new Uint8Array(s.trim().split(/\s+/).map((h) => parseInt(h, 16)));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function onMessage(ev) {
    for (const fn of [...listeners]) fn(ev.data);
  }

  // Wait for the first incoming message that passes `test`, or time out.
  function expect(test, ms = 1500) {
    return new Promise((resolve, reject) => {
      const fn = (data) => { if (test(data)) { listeners.delete(fn); clearTimeout(timer); resolve(data); } };
      const timer = setTimeout(() => { listeners.delete(fn); reject(new Error("The pedal didn't answer.")); }, ms);
      listeners.add(fn);
    });
  }

  async function connect() {
    if (!navigator.requestMIDIAccess) throw new Error("This browser can't use MIDI devices. Use Chrome or Edge on a computer.");
    try {
      access = await navigator.requestMIDIAccess({ sysex: true });
    } catch {
      throw new Error("MIDI access was refused. Allow MIDI (with SysEx) for this site in the browser's site settings, then try again.");
    }
    const outs = [...access.outputs.values()], ins = [...access.inputs.values()];
    const isZoom = (p) => /zoom|g1/i.test(`${p.manufacturer} ${p.name}`);
    output = outs.find(isZoom);
    input = ins.find(isZoom);
    if (!output || !input) {
      const seen = outs.map((p) => p.name).join(", ") || "none";
      throw new Error(`No Zoom pedal found (MIDI devices: ${seen}). Check the USB cable, switch the pedal on, then press Connect again.`);
    }
    input.onmidimessage = onMessage;
    // Universal identity request: every MIDI device should answer F0 7E <ch> 06 02 <maker> <family...> F7.
    const reply = expect((d) => d[0] === 0xf0 && d[1] === 0x7e && d[3] === 0x06 && d[4] === 0x02);
    output.send([0xf0, 0x7e, 0x7f, 0x06, 0x01, 0xf7]);
    const d = await reply;
    identity = { raw: hex(d), maker: d[5], model: d[6], channel: d[2],
                 version: String.fromCharCode(...d.slice(10, 14).filter((b) => b >= 0x20 && b < 0x7f)) };
    if (identity.maker !== 0x52) throw new Error(`That device isn't a Zoom (manufacturer ${identity.maker}).`);
    return identity;
  }

  // messages: [{hex, wait_ms?, expect?: "hex prefix", label?}]
  async function sendAll(messages, progress = () => {}) {
    if (!output) throw new Error("Connect the pedal first.");
    for (const [i, m] of messages.entries()) {
      progress(`${m.label || "Sending"} (${i + 1}/${messages.length})…`);
      let waiter = null;
      if (m.expect) {
        const prefix = fromHex(m.expect);
        waiter = expect((d) => prefix.every((b, k) => d[k] === b), m.timeout_ms || 2000);
      }
      output.send(fromHex(m.hex));
      if (waiter) await waiter;
      await sleep(m.wait_ms ?? 30);
    }
  }

  // Send one request and return the reply (e.g. read the current patch).
  async function request(m) {
    const prefix = fromHex(m.expect);
    const waiter = expect((d) => prefix.every((b, k) => d[k] === b), m.timeout_ms || 2000);
    output.send(fromHex(m.hex));
    return hex(await waiter);
  }

  return {
    connect, sendAll, request,
    connected: () => Boolean(output && identity),
    info: () => identity,
    describe: () => identity
      ? `Connected: ${output.name} (Zoom model 0x${identity.model.toString(16)}, firmware ${identity.version || "?"}).`
      : "Not connected.",
  };
})();
