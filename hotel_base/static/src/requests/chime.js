import { browser } from "@web/core/browser/browser";

const KEY = "hotel_requests_chime";
let context;

/** A soft bell, made in the browser. `notes` in hertz, one after the other. */
function ring(notes, volume) {
    context ??= new AudioContext();
    context.resume(); // browsers keep it silent until the first click on the page
    notes.forEach((note, index) => {
        const start = context.currentTime + index * 0.17;
        for (const [overtone, share] of [[1, 1], [2.76, 0.28]]) {
            const tone = context.createOscillator(), level = context.createGain();
            tone.frequency.value = note * overtone;
            level.gain.setValueAtTime(0, start);
            level.gain.linearRampToValueAtTime(volume * share, start + 0.012);
            level.gain.exponentialRampToValueAtTime(0.0001, start + 1.5);
            tone.connect(level).connect(context.destination);
            tone.start(start);
            tone.stop(start + 1.6);
        }
    });
}

/** The sound of a new request: off until someone switches it on, remembered on this computer. */
export const chime = {
    get isOn() {
        return browser.localStorage.getItem(KEY) === "1";
    },
    toggle() {
        browser.localStorage.setItem(KEY, this.isOn ? "0" : "1");
        this.play();
        return this.isOn;
    },
    play() {
        if (this.isOn) {
            ring([660, 880], 0.12);
        }
    },
    call: () => ring([784, 988, 1175], 0.22), // a wake-up call always rings
};
