/**
 * The sky ribbon: a stay drawn as the real sky over the hotel, from check-in to check-out, with what happens pinned on it.
 * `story` comes from hotel_base/tools/sky.py. Plain DOM, so the website, the guest's phone and the back office share it.
 */
const SVG = "http://www.w3.org/2000/svg";
const HOUR = 3600e3;
// Colours of the sky at the top, in the middle and at the horizon, by the height of the sun (-1 midnight, 0 horizon, 1 noon)
const SKIES = [
    [-1, "#070a2b", "#0e1440", "#232064"],
    [-0.42, "#0b1038", "#1d1d63", "#4a3590"],
    [-0.16, "#1b1f66", "#5a3f9a", "#d0637f"],
    [0, "#3f4a9c", "#b9649c", "#ffa56b"],
    [0.18, "#5b8fd6", "#a9c4ec", "#ffdcae"],
    [0.5, "#3f97e6", "#7cc0f7", "#d6efff"],
    [1, "#2f8be0", "#6bb8f7", "#c6e8ff"],
];
/** Hotel time ("2026-12-23" or "2026-12-23T18:10") read as UTC, so the visitor's own timezone never interferes. A date alone is UTC
 *  as it is; with a Z behind it not every browser reads it. */
export const ms = (iso) => Date.parse(iso.includes("T") ? iso + "Z" : iso);
const minutes = (clock, fallback) => (clock ? +clock.slice(0, 2) * 60 + +clock.slice(3) : fallback);

function make(tag, attributes = {}, parent = null) {
    const node = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attributes)) {
        node.setAttribute(name, value);
    }
    parent?.append(node);
    return node;
}

function mix(a, b, t) {
    const at = (hex, i) => parseInt(hex.slice(i, i + 2), 16);
    return `rgb(${[1, 3, 5].map((i) => Math.round(at(a, i) + (at(b, i) - at(a, i)) * t)).join(",")})`;
}

/** Height of the sun at `time`: -1 at midnight, 0 at sunrise and sunset, 1 at noon. */
export function sunHeight(story, time) {
    const day = story.days.find((d) => time < ms(d.date) + 24 * HOUR) || story.days.at(-1);
    const minute = (time - ms(day.date)) / 60e3;
    const rise = minutes(day.sunrise, 360), set = minutes(day.sunset, 1080);
    if (minute >= rise && minute <= set) {
        return Math.sin((Math.PI * (minute - rise)) / (set - rise));
    }
    const night = 1440 - set + rise;
    return -Math.sin((Math.PI * (minute > set ? minute - set : minute + 1440 - set)) / night);
}

/** [top, middle, horizon] colours of the sky at `time`; pages may use it to follow the hour of the stay. */
export function skyColours(story, time) {
    const height = sunHeight(story, time);
    const next = Math.max(SKIES.findIndex(([level]) => level >= height), 1);
    const [low, high] = [SKIES[next - 1], SKIES[next]];
    const t = (height - low[0]) / (high[0] - low[0]);
    return [1, 2, 3].map((i) => mix(low[i], high[i], t));
}

/** Outline of the lit part of the moon. */
export function moonPath(lit, waxing, r) {
    const bulge = Math.abs(1 - 2 * lit) * r;
    const side = waxing ? 1 : 0;
    return `M0 ${-r}A${r} ${r} 0 0 ${side} 0 ${r}A${bulge} ${r} 0 0 ${lit > 0.5 ? side : 1 - side} 0 ${-r}Z`;
}

/**
 * Draw `story` into `root` and keep it drawn when the width changes. Options: `height` (px), `compact` (no words, for lists
 * and headers), `dayWidth` (smallest width of a day; longer stays scroll sideways), `top` (px of plain sky above, for a header that
 * floats over it). A moment is shown with its date and time, or with its own words in `when`. Returns {update(story), destroy()} and
 * timeAt(x): the time of the stay under a place on the screen, for pages that follow the finger along the sky.
 */
export function skyRibbon(root, story, { height = 190, top = 0, compact = false, dayWidth = compact ? 24 : 130 } = {}) {
    const id = "sky" + Math.random().toString(36).slice(2, 8);
    const format = (options) => new Intl.DateTimeFormat(document.documentElement.lang || "en", { timeZone: "UTC", ...options });
    const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const date = format({ weekday: "short", day: "numeric", month: "short" });
    const dateOf = (time) => ["weekday", "day", "month"].map((type) => date.formatToParts(time).find((part) => part.type === type).value).join(" ");
    let width = 0, start, end;

    function draw() {
        start = ms(story.start) - 1.5 * HOUR;
        end = ms(story.end) + 1.5 * HOUR;
        const shown = root.clientWidth;
        width = Math.max(shown, ((end - start) / (24 * HOUR)) * dayWidth);
        const x = (time) => ((time - start) / (end - start)) * width;
        const horizon = height * (compact ? 0.82 : 0.74);
        const svg = make("svg", { viewBox: `0 ${-top} ${width} ${height + top}`, width, height: height + top, "aria-hidden": "true" });
        const defs = make("defs", {}, svg);
        // Three gradients along the time, melted into each other from the top of the sky to the horizon
        const stops = Math.min(Math.ceil((end - start) / HOUR), 700);
        [0, 1, 2].forEach((band) => {
            const gradient = make("linearGradient", { id: `${id}-${band}` }, defs);
            for (let i = 0; i <= stops; i++) {
                const colour = skyColours(story, start + ((end - start) * i) / stops)[band];
                make("stop", { offset: i / stops, "stop-color": colour }, gradient);
            }
        });
        const melt = (name, list) => {
            const gradient = make("linearGradient", { id: `${id}-${name}`, x2: 0, y2: 1 }, defs);
            list.forEach(([offset, opacity]) => make("stop", { offset, "stop-color": "#fff", "stop-opacity": opacity }, gradient));
            make("rect", { width, height: horizon, fill: `url(#${id}-${name})` }, make("mask", { id: `${id}-m${name}` }, defs));
        };
        melt("mid", [[0, 0], [0.55, 1], [1, 1]]);
        melt("low", [[0.45, 0], [1, 1]]);
        const glow = make("radialGradient", { id: `${id}-moon` }, defs);
        [[0, 0.9], [0.4, 0.35], [1, 0]].forEach(([offset, opacity]) => make("stop", { offset, "stop-color": "#fdf6dc", "stop-opacity": opacity }, glow));
        const sky = make("g", {}, svg);
        make("rect", { y: -top, width, height: horizon + top, fill: `url(#${id}-0)` }, sky);
        make("rect", { width, height: horizon, fill: `url(#${id}-1)`, mask: `url(#${id}-mmid)` }, sky);
        make("rect", { width, height: horizon, fill: `url(#${id}-2)`, mask: `url(#${id}-mlow)` }, sky);
        // Stars, always in the same places, only where it is dark
        for (let i = 0; i < (width * horizon) / (compact ? 700 : 900); i++) {
            const at = (i * 0.61803398875) % 1, up = (i * 0.75487766625) % 1;
            const dark = -sunHeight(story, start + (end - start) * at);
            if (dark > 0.3) {
                make("circle", { class: "o_sky_star", cx: at * width, cy: up * horizon * 0.8, r: 0.5 + (i % 4) * 0.22,
                    opacity: Math.min(dark, 0.9), style: `--i:${i % 7}` }, sky);
            }
        }
        // The path of the sun; above the horizon it is a line of light
        const amplitude = horizon * (compact ? 0.62 : 0.6);
        const points = Array.from({ length: stops * 2 + 1 }, (_, i) => {
            const time = start + ((end - start) * i) / (stops * 2);
            return [x(time), horizon - sunHeight(story, time) * amplitude];
        });
        make("rect", { width, height: horizon }, make("clipPath", { id: `${id}-c` }, defs));
        make("path", { class: "o_sky_path", d: "M" + points.map((p) => p.map((n) => n.toFixed(1)).join(" ")).join("L"),
            "clip-path": `url(#${id}-c)` }, svg);
        // The sea carries the light of the sky
        const sea = make("g", { class: "o_sky_sea" }, svg);
        make("rect", { y: horizon, width, height: height - horizon, fill: `url(#${id}-2)` }, sea);
        make("rect", { y: horizon, width, height: height - horizon, fill: "#0a2a6b", opacity: 0.42 }, sea);
        for (let i = 0; i < width / 26; i++) {
            const at = ((i * 0.61803398875) % 1) * width, down = horizon + 3 + ((i * 0.7548) % 1) * (height - horizon - 5);
            make("path", { class: "o_sky_wave", d: `M${at} ${down}h${6 + (i % 5) * 5}`, style: `--i:${i % 7}` }, sea);
        }
        make("path", { d: `M0 ${horizon}H${width}`, class: "o_sky_line" }, svg);
        // A moon for every night, in its real shape; the sun's times for every day
        for (const day of story.days) {
            const midnight = ms(day.date) + 24 * HOUR;
            const radius = compact ? 5 : 11;
            if (midnight > start + 3 * HOUR && midnight < end - 3 * HOUR) {
                const moon = make("g", { class: "o_sky_moon", transform: `translate(${x(midnight)} ${horizon * (compact ? 0.42 : 0.34)})` }, svg);
                make("circle", { r: radius * 3, fill: `url(#${id}-moon)`, opacity: 0.12 + day.moon * 0.5 }, moon);
                make("circle", { r: radius, class: "o_sky_moon_dark" }, moon);
                make("path", { d: moonPath(day.moon, day.waxing, radius), class: "o_sky_moon_lit" }, moon);
                if (!compact) {
                    make("text", { y: radius + 17 }, moon).textContent = day.moon_name;
                }
            }
            for (const [key, mark] of [["sunrise", "↑"], ["sunset", "↓"]]) {
                const time = day[key] && ms(`${day.date}T${day[key]}`);
                if (!compact && time > start && time < end) {
                    const sun = make("g", { class: "o_sky_sun", transform: `translate(${x(time)} ${horizon})` }, svg);
                    make("path", { d: "M-9 0A9 9 0 0 1 9 0Z" }, sun);
                    if (x(time) > 26 && x(time) < width - 26) {
                        make("text", { y: -15 }, sun).textContent = `${mark} ${day[key]}`;
                    }
                }
            }
        }
        const now = ms(story.now);
        if (now > ms(story.start) && now < ms(story.end)) {
            const mark = make("g", { class: "o_sky_now", transform: `translate(${x(now)} 0)` }, svg);
            make("path", { d: `M0 0V${height}` }, mark);
            make("circle", { cy: Math.min(horizon - sunHeight(story, now) * amplitude, height - 8), r: compact ? 4 : 6 }, mark);
        }
        const moments = document.createElement("ol");
        moments.className = "o_sky_moments";
        const edge = []; // where the last pin of each row ends
        for (const moment of story.moments) {
            const item = document.createElement("li");
            const at = x(Math.min(Math.max(ms(moment.at), ms(story.start)), ms(story.end))); // a taxi after check-out hangs at the end
            item.dataset.key = moment.key;
            item.innerHTML = `<i class="fa" aria-hidden="true"></i><span><b></b><small></small></span>`;
            item.querySelector("i").classList.add(...(moment.icon || "fa-circle").split(" "));
            item.querySelector("b").textContent = moment.label;
            const when = new Date(ms(moment.at));
            item.querySelector("small").textContent = [moment.when || `${dateOf(when)}, ${clock.format(when)}`, moment.detail].filter(Boolean).join("\n");
            item.style.setProperty("--x", `${at}px`);
            item.classList.toggle("is-end", at > width - 150);
            item.classList.toggle("is-past", ms(moment.at) < now);
            if (compact) {
                item.title = `${moment.label}, ${item.querySelector("small").textContent}`;
            } else {
                // Pins that would touch each other go to the next row
                const from = at > width - 150 ? at - 170 : at;
                let row = edge.findIndex((right) => right < from);
                if (row < 0) {
                    row = edge.length < 6 ? edge.length : edge.indexOf(Math.min(...edge));
                }
                edge[row] = from + 172;
                item.style.setProperty("--row", row);
            }
            moments.append(item);
        }
        const scroll = document.createElement("div");
        scroll.className = "o_sky_scroll";
        scroll.append(svg, moments);
        scroll.style.setProperty("--rows", edge.length || 1);
        if (width > shown) {
            scroll.tabIndex = 0;
        }
        const before = root.querySelector(".o_sky_scroll")?.scrollLeft;
        root.classList.add("o_sky");
        root.classList.toggle("o_sky--compact", compact);
        root.replaceChildren(scroll);
        scroll.scrollLeft = before ?? (now > start && now < end ? x(now) - shown / 2 : 0);
    }

    const observer = new ResizeObserver(() => root.clientWidth && Math.abs(root.clientWidth - (observer.width || 0)) > 1 && (observer.width = root.clientWidth, draw()));
    observer.observe(root);
    return {
        update(next) {
            story = next;
            draw();
        },
        timeAt: (x) => start + ((x - root.querySelector("svg").getBoundingClientRect().left) / width) * (end - start),
        destroy: () => observer.disconnect(),
    };
}
