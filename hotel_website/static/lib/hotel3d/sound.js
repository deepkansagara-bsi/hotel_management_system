// The sounds of the hotel, all made on the spot (no recordings): sea, night insects, birds, a piano in the lobby, steps, bell and lift.
const clamp = (v, low = 0, high = 1) => Math.min(Math.max(v, low), high), tone = (midi) => 440 * 2 ** ((midi - 69) / 12);
const CHORDS = [[48, 55, 64, 71, 74], [45, 52, 60, 67, 71], [41, 53, 60, 64, 69], [43, 55, 59, 62, 69], [40, 52, 59, 67, 71], [45, 57, 60, 64, 72], [38, 50, 57, 65, 72], [43, 50, 59, 65, 69]]; // a slow walk round C, one chord a bar
const MELODY = [76, null, 79, 74, null, 72, null, 71, 72, null, 69, 67, null, 71, 74, null], BEAT = .42;

/** Silent until ``toggle(true)``, which has to come from a click: browsers ask for that. */
export function createSound() {
    let ctx, out, hall, on = false, next = 0, beat = 0, tune = 0, chirp = 0; const beds = {};
    const noise = (seconds, shape = () => 1) => { const b = ctx.createBuffer(2, ctx.sampleRate * seconds, ctx.sampleRate); for (let c = 0; c < 2; c++) { const d = b.getChannelData(c); for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * shape(i / d.length); } return b; };
    const gain = (value, to = out) => { const g = ctx.createGain(); g.gain.value = value; g.connect(to); return g; };
    const filter = (type, frequency, to, Q = .7) => { const f = Object.assign(ctx.createBiquadFilter(), { type }); f.frequency.value = frequency; f.Q.value = Q; f.connect(to); return f; };
    const loop = (buffer, to, rate = 1) => { const s = Object.assign(ctx.createBufferSource(), { buffer, loop: true }); s.playbackRate.value = rate; s.connect(to); s.start(); };
    const sway = (param, frequency, depth) => { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = frequency; g.gain.value = depth; o.connect(g).connect(param); o.start(); };
    /** A struck string or bar: partials [times the pitch, strength, seconds]. */
    const strike = (frequency, at, strength, partials, to) => {
        for (const [times, part, seconds] of partials) { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = frequency * times; g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(strength * part, at + .006); g.gain.exponentialRampToValueAtTime(1e-4, at + seconds); o.connect(g).connect(to); o.start(at); o.stop(at + seconds + .05); }
    };
    const key = (midi, at, strength) => { const f = tone(midi), long = clamp(3.4 - (midi - 48) * .035, .9, 3.4); strike(f, at, strength, [[1, 1, long], [2.002, .42, long * .7], [3.006, .16, long * .5], [4.012, .08, long * .35], [6.03, .03, .2]], beds.piano); };
    const puff = (at, strength, frequency, seconds) => { const s = Object.assign(ctx.createBufferSource(), { buffer: puff.air ??= noise(.4, (k) => (1 - k) ** 6) }), g = gain(strength, out); s.playbackRate.value = .4 / seconds; s.connect(filter('lowpass', frequency, g)); g.connect(hall); s.start(at); };
    const build = () => {
        ctx = new AudioContext(); const soft = ctx.createDynamicsCompressor(); soft.connect(ctx.destination); out = gain(0, soft);
        hall = ctx.createConvolver(); hall.buffer = noise(2.4, (k) => (1 - k) ** 3.2 * .5); hall.connect(gain(.32));
        const air = noise(7); beds.sea = gain(0); const waves = gain(.5, beds.sea); loop(air, filter('lowpass', 620, waves)); sway(waves.gain, .087, .3); sway(waves.gain, .13, .16); loop(air, filter('bandpass', 1900, gain(.06, waves)), .8);
        beds.night = gain(0); for (const [f, rate, slow] of [[4100, 31, .7], [4620, 27, .43], [3350, 19, .29]]) { const o = ctx.createOscillator(), pulse = gain(.012, beds.night), group = gain(.5, pulse); o.frequency.value = f; o.connect(group); sway(group.gain, rate, .5); sway(pulse.gain, slow, .012); o.start(); }
        beds.day = gain(0); beds.room = gain(0); loop(air, filter('lowpass', 210, beds.room), .7); beds.motor = gain(0); for (const f of [54, 81.3]) { const o = Object.assign(ctx.createOscillator(), { type: 'sawtooth' }); o.frequency.value = f; o.connect(filter('lowpass', 190, beds.motor)); o.start(); }
        beds.piano = gain(0); beds.piano.connect(hall); beds.day.connect(hall);
    };
    const to = (param, value, seconds = .6) => param.setTargetAtTime(value, ctx.currentTime, seconds);
    return {
        get on() { return on; },
        toggle(wanted = !on) { if (wanted && !ctx) build(); on = wanted; if (!ctx) return; if (on) ctx.resume(); to(out.gain, on ? .8 : 0, .25); },
        /** Every frame. sea, open (air from outside), piano, motor: 0…1; day: level of daylight. */
        update({ sea = 0, open = 0, piano = 0, motor = 0, day = 0 }) {
            if (!on || ctx.state !== 'running') return; const now = ctx.currentTime;
            to(beds.sea.gain, .05 + sea * .5); to(beds.night.gain, open * (1 - day)); to(beds.day.gain, open * day); to(beds.room.gain, (1 - open) * .14); to(beds.motor.gain, motor * .16, .3); to(beds.piano.gain, tune ? .5 : piano * .34);
            if (next < now) next = now + .1;
            while (next < now + .3) { // the piano plays on, a moment ahead
                const bar = Math.floor(beat / 8), step = beat % 8, chord = CHORDS[bar % CHORDS.length], lazy = () => Math.random() * .018, m = MELODY[(beat * 3 + bar * 5) % MELODY.length];
                if (!step) key(chord[0], next, .3); if (step === 4) key(chord[1], next + lazy(), .16); if (step % 2) key(chord[2 + (step >> 1) % 3], next + lazy(), .13);
                if (m && step % 2 === 0 && (bar % 4 !== 3 || !step)) key(chord.includes(m - 12) || step ? m : chord[4] + 12, next + lazy(), .2 + (tune ? .08 : 0));
                beat++; next += BEAT * (step === 7 && bar % 4 === 3 ? 1.25 : 1); if (tune) tune--;
            }
            if (day * open > .3 && now > chirp) { // a bird, now here, now there
                chirp = now + .8 + Math.random() * 3.5; const side = ctx.createStereoPanner(), high = 2400 + Math.random() * 1900; side.pan.value = Math.random() * 1.6 - .8; side.connect(beds.day);
                for (let i = 0, n = 2 + Math.random() * 4 | 0; i < n; i++) { const o = ctx.createOscillator(), g = gain(0, side), at = now + i * .13; o.frequency.setValueAtTime(high, at); o.frequency.exponentialRampToValueAtTime(high * (Math.random() > .5 ? 1.35 : .78), at + .08); g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(.05, at + .02); g.gain.linearRampToValueAtTime(0, at + .09); o.connect(g); o.start(at); o.stop(at + .1); }
            }
        },
        step() { if (on) puff(ctx.currentTime, .05 + Math.random() * .025, 520 + Math.random() * 320, .16); },
        door() { if (on) { puff(ctx.currentTime, .22, 260, .5); puff(ctx.currentTime + .5, .1, 900, .12); } },
        bell() { if (on) strike(2093, ctx.currentTime, .16, [[1, 1, 2.2], [2.76, .5, 1.2], [5.4, .22, .6]], hall); },
        ding() { if (on) [[76, 0], [72, .42]].forEach(([m, wait]) => strike(tone(m), ctx.currentTime + wait, .14, [[1, 1, 1.6], [3, .2, .7]], hall)); },
        /** The visitor sits down at the piano: louder for a while, from the first bar. */
        play() { if (on) { beat = 0; tune = 64; next = ctx.currentTime + .1; } },
        dispose() { ctx?.close(); },
    };
}
