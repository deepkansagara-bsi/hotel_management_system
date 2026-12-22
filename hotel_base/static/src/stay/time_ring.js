/**
 * The clock of a guest request, the same on the guest's phone and on the staff's board. Times in milliseconds.
 * `share` of the promised time that is used (0 to 1), `minutes` left (below 0: late), `planned`: its time is still to come.
 */
export function timeRing({ start, deadline, state }, now) {
    if (state === "done") {
        return { share: 1, minutes: 0, planned: false, late: false };
    }
    return {
        share: Math.min(Math.max((now - start) / Math.max(deadline - start, 1), 0), 1),
        minutes: Math.ceil((deadline - now) / 60e3),
        planned: start - now > 60e3,
        late: now > deadline,
    };
}
