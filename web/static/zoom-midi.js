"use strict";
// Talk to a Zoom G1 On / G1X On over USB MIDI (Web MIDI API, Chrome/Edge).
// The server builds the SysEx messages (zoom/sysex.py); this file only finds the pedal,
// asks who it is, and sends messages one at a time, waiting for replies where needed.
//
// Edge cases handled here: no Web MIDI (browser, or http on a LAN address), permission refused,
// port held by another program (Zoom Guitar Lab, another tab), a pedal that doesn't answer,
// a Zoom that isn't a G1 On / G1X On, the cable pulled mid-way, double clicks, and two
// operations at once (they would interleave their messages, so the second waits its turn).

window.ZoomMidi = (() => {
  const SUPPORTED = { 0x63: "G1 On", 0x64: "G1X On" };
  let access = null, input = null, output = null, identity = null, connecting = null;
  let queue = Promise.resolve();
  const listeners = new Set(), watchers = new Set();
  const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(" ");
  const fromHex = (s) => new Uint8Array(s.trim().split(/\s+/).map((h) => parseInt(h, 16)));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const notify = () => { for (const fn of [...watchers]) { try { fn(api.connected()); } catch { /* a bad watcher can't break MIDI */ } } };

  function onMessage(ev) {
    for (const fn of [...listeners]) fn(ev.data);
  }

  function reset() {
    if (input) input.onmidimessage = null;
    input = output = identity = null;
    listeners.clear();
  }

  // The cable was pulled or the pedal switched off: forget it, so nothing is sent into the void.
  function onStateChange(ev) {
    const p = ev.port;
    if (p.state === "disconnected" && (p.id === input?.id || p.id === output?.id)) {
      reset();
      notify();
    }
  }

  // Wait for the first incoming message that passes `test`, or time out.
  function expect(test, ms, timeoutText) {
    return new Promise((resolve, reject) => {
      const fn = (data) => { if (test(data)) { listeners.delete(fn); clearTimeout(timer); resolve(data); } };
      const timer = setTimeout(() => { listeners.delete(fn); reject(new Error(timeoutText || "The pedal didn't answer. Check the cable, then press Connect again.")); }, ms);
      listeners.add(fn);
    });
  }

  function send(bytes) {
    if (!output || output.state !== "connected") {
      reset();
      notify();
      throw new Error("The pedal isn't connected any more. Plug it back in and press Connect.");
    }
    try {
      output.send(bytes);
    } catch (e) {
      throw new Error(`Couldn't send to the pedal (${e.message}). Press Connect again.`);
    }
  }

  function why() {
    if (!window.isSecureContext) {
      return "MIDI only works on a secure page: open the site as https://… or http://localhost, not a plain http:// network address.";
    }
    return "This browser can't use MIDI devices. Use Chrome or Edge on a computer (phones and Safari can't).";
  }

  async function doConnect() {
    if (!navigator.requestMIDIAccess) throw new Error(why());
    try {
      access = await navigator.requestMIDIAccess({ sysex: true });
    } catch {
      throw new Error("MIDI access was refused. Allow MIDI (with SysEx) for this site in the browser's site settings, then try again.");
    }
    access.onstatechange = onStateChange;
    reset();
    const outs = [...access.outputs.values()], ins = [...access.inputs.values()];
    const isZoom = (p) => /zoom|g1/i.test(`${p.manufacturer} ${p.name}`);
    const out = outs.find(isZoom);
    const inp = ins.find((p) => isZoom(p) && (!out || p.name === out.name)) || ins.find(isZoom);
    if (!out || !inp) {
      const seen = outs.map((p) => p.name).join(", ") || "none";
      throw new Error(`No Zoom pedal found (MIDI devices: ${seen}). Check the USB cable, switch the pedal on, then press Connect again.`);
    }
    try {
      await Promise.all([out.open(), inp.open()]);
    } catch {
      throw new Error("The pedal is busy: another program has it open. Close Zoom Guitar Lab (and other tabs of this site), then press Connect again.");
    }
    output = out;
    input = inp;
    input.onmidimessage = onMessage;
    // Universal identity request: every MIDI device should answer F0 7E <ch> 06 02 <maker> <family...> F7.
    const reply = expect((d) => d[0] === 0xf0 && d[1] === 0x7e && d[3] === 0x06 && d[4] === 0x02, 2000,
      "A Zoom is plugged in but didn't answer. Switch it off and on, close Zoom Guitar Lab if it's open, then press Connect again.");
    let d;
    try {
      send([0xf0, 0x7e, 0x7f, 0x06, 0x01, 0xf7]);
      d = await reply;
    } catch (e) {
      reset();
      throw e;
    }
    const id = { raw: hex(d), maker: d[5], model: d[6], channel: d[2],
                 version: String.fromCharCode(...d.slice(10, 14).filter((b) => b >= 0x20 && b < 0x7f)) };
    if (id.maker !== 0x52) { reset(); throw new Error(`That device isn't a Zoom (manufacturer ${id.maker}).`); }
    if (!SUPPORTED[id.model]) {
      reset();
      throw new Error(`That Zoom (model 0x${id.model.toString(16)}) isn't a G1 On or G1X On: this site only knows those two.`);
    }
    identity = id;
    return identity;
  }

  // One connect at a time: a second click waits for the first instead of opening the ports twice.
  function connect() {
    if (!connecting) connecting = doConnect().finally(() => { connecting = null; notify(); });
    return connecting;
  }

  // Operations run one after another, so two sends never interleave their messages.
  function exclusive(fn) {
    const run = queue.then(fn, fn);
    queue = run.catch(() => {});
    return run;
  }

  // messages: [{hex, wait_ms?, expect?: "hex prefix", label?}]
  function sendAll(messages, progress = () => {}) {
    return exclusive(async () => {
      if (!api.connected()) throw new Error("Connect the pedal first.");
      for (const [i, m] of messages.entries()) {
        progress(`${m.label || "Sending"} (${i + 1}/${messages.length})…`);
        let waiter = null;
        if (m.expect) {
          const prefix = fromHex(m.expect);
          waiter = expect((d) => prefix.every((b, k) => d[k] === b), m.timeout_ms || 2000,
            `The pedal stopped answering at '${m.label || "step " + (i + 1)}'. Nothing was stored; press Connect and try again.`);
        }
        send(fromHex(m.hex));
        if (waiter) await waiter;
        await sleep(m.wait_ms ?? 30);
      }
    });
  }

  // Send one request and return the reply (e.g. read the current patch).
  function request(m) {
    return exclusive(async () => {
      if (!api.connected()) throw new Error("Connect the pedal first.");
      const prefix = fromHex(m.expect);
      const waiter = expect((d) => prefix.every((b, k) => d[k] === b), m.timeout_ms || 2000);
      send(fromHex(m.hex));
      return hex(await waiter);
    });
  }

  const api = {
    connect, sendAll, request,
    available: () => Boolean(navigator.requestMIDIAccess),
    unavailableReason: why,
    connected: () => Boolean(output && identity && output.state === "connected"),
    info: () => identity,
    modelName: () => (identity ? SUPPORTED[identity.model] : ""),
    onChange: (fn) => watchers.add(fn),
    describe: () => identity
      ? `Connected: Zoom ${SUPPORTED[identity.model]} (firmware ${identity.version || "?"}).`
      : "Not connected.",
  };
  return api;
})();
