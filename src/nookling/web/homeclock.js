// Advance a server clock at normal speed, independent of the browser's clock and time zone.
export class HomeClock {
  set(snapshot) {
    if (!snapshot) return;
    this.snapshot = snapshot;
    this.received = performance.now();
    this.formatter = snapshot.timezone ? new Intl.DateTimeFormat("en-CA", {
      timeZone: snapshot.timezone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }) : null;
  }

  date() {
    if (!this.snapshot) return new Date();
    const stamp = this.snapshot.timestamp * 1000 + performance.now() - this.received;
    if (this.formatter) {
      const p = Object.fromEntries(this.formatter.formatToParts(new Date(stamp)).map(p => [p.type, p.value]));
      return new Date(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour), Number(p.minute), Number(p.second));
    }
    const utc = new Date(stamp + this.snapshot.utc_offset * 1000);
    return new Date(utc.getUTCFullYear(), utc.getUTCMonth(), utc.getUTCDate(), utc.getUTCHours(), utc.getUTCMinutes(), utc.getUTCSeconds());
  }

  localInput() {
    const d = this.date(), pad = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  current() {
    return this.snapshot ? { ...this.snapshot, timestamp: this.snapshot.timestamp + (performance.now() - this.received) / 1000 } : null;
  }
}

// Send clock changes in order while dragging. Keep only the latest waiting value, and always flush the end.
export class ClockUpdates {
  constructor({ save, settled, failed, interval = 160 }) {
    Object.assign(this, { save, settled, failed, interval, queued: null, running: false, timer: null, last: -Infinity });
  }
  get pending() { return this.running || this.queued !== null; }
  put(value, immediate = false) {
    this.queued = value;
    this.urgent = this.urgent || immediate;
    this.schedule();
  }
  flush() { this.urgent = true; this.schedule(); }
  schedule() {
    if (this.closed || this.running || this.queued === null) return;
    clearTimeout(this.timer);
    const wait = this.urgent ? 0 : Math.max(0, this.interval - (performance.now() - this.last));
    if (wait) this.timer = setTimeout(() => this.run(), wait);
    else this.run();
  }
  async run() {
    this.timer = null;
    const value = this.queued;
    this.queued = null;
    this.urgent = false;
    this.running = true;
    this.last = performance.now();
    let result, error;
    try { result = await this.save(value); } catch (err) { error = err; }
    this.running = false;
    if (this.closed) return;
    if (this.queued !== null) this.schedule();
    else if (error) this.failed(error);
    else this.settled(result);
  }
  dispose() { this.closed = true; this.queued = null; clearTimeout(this.timer); }
}
