// Timetable for the demo buses on the landing page. Every bus makes the same movement: pause at the
// stop, pull away, go once round the loop, brake into the stop. They differ only in when they arrive,
// so the gaps between them are uneven but they can never run into each other.
// A plain script rather than a module, so the page also works when opened straight from disk.
(() => {
  const SPEED = 5.5;      // metres per second
  const DWELL = 1.8;      // seconds standing at the stop
  const RAMP = 2;         // seconds to pull away, and to brake
  const HEADWAYS = [8.8, 12.4, 8.6, 14.5, 9.6, 8.7, 11.8, 10.2];   // seconds between arrivals; wide enough not to tailgate

  const PERIOD = HEADWAYS.reduce((sum, h) => sum + h, 0);
  const LOOP = SPEED * (PERIOD - DWELL - RAMP);       // metres
  const ARRIVES = HEADWAYS.map((_, i) => HEADWAYS.slice(0, i).reduce((sum, h) => sum + h, 0));

  // Where bus i is at time t: metres past the stop, total metres driven, and seconds until it is next there.
  function busAt(i, t) {
    const since = t - ARRIVES[i];
    const cycles = Math.floor(since / PERIOD);
    const phase = since - cycles * PERIOD;
    const accel = SPEED / RAMP;
    let past;
    if (phase < DWELL) past = 0;
    else if (phase < DWELL + RAMP) past = (accel / 2) * (phase - DWELL) ** 2;
    else if (phase < PERIOD - RAMP) past = (SPEED * RAMP) / 2 + SPEED * (phase - DWELL - RAMP);
    else past = LOOP - (accel / 2) * (PERIOD - phase) ** 2;
    return { past, driven: cycles * LOOP + past, atStop: phase < DWELL, eta: phase < DWELL ? 0 : PERIOD - phase };
  }

  globalThis.demoSchedule = { busAt, PERIOD, LOOP };
})();
