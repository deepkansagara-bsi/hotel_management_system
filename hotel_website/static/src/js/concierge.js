import { _t } from "@web/core/l10n/translation";

/**
 * "Ask the hotel" in the 3D tour (motion.js): what a visitor types or says becomes a walk, a look, a dish on the table or an
 * answer. Everything is matched with what is on the page and with the hotel's own answers (/your-stay): no outside service, and
 * nothing is ever made up. Names work in the language of the site, the words around them are English.
 */
const PLAIN = /[\u0300-\u036f]/g;
const FILLERS = new Set("a an the is are am was be do does did can could would will i im me my we us you your it its of to at on in for and or please show see want like need give have has there this that some any what which how when where who with take go let bring make tell about much many long one".split(" "));
const words = (text) => (text.normalize("NFD").replace(PLAIN, "").toLowerCase().match(/[\p{L}\d]+/gu) || []).map((word) => (word.length > 3 ? word.replace(/(?<=[^s])s$/, "") : word));
const meaning = (text) => words(text).filter((word) => !FILLERS.has(word));

/** The same word, also when it is cut short, misheard by a letter or mistyped. */
function same(a, b) {
    if (a === b || (Math.min(a.length, b.length) > 4 && (a.startsWith(b) || b.startsWith(a)))) {
        return true;
    }
    if (Math.min(a.length, b.length) < 5 || Math.abs(a.length - b.length) > 1) {
        return false;
    }
    let from = 0;
    while (a[from] === b[from]) {
        from++;
    }
    const [x, y] = [a.slice(from), b.slice(from)];
    return x.slice(1) === y || x === y.slice(1) || x.slice(1) === y.slice(1) || (x[0] === y[1] && x[1] === y[0] && x.slice(2) === y.slice(2));
}
const hits = (asked, name) => name.filter((word) => asked.some((other) => same(word, other))).length;
/** The things whose name was said, the fullest match first. */
function named(asked, things) {
    const found = things.map((thing) => ({ thing, hit: hits(asked, thing.words), of: thing.words.length })).filter(({ hit }) => hit);
    const most = Math.max(0, ...found.map(({ hit }) => hit));
    return found.filter(({ hit }) => hit === most).sort((a, b) => a.of - b.of).map(({ thing }) => thing);
}

/** What can be asked for, read from the tour's own page. */
export function readHotel(tour) {
    const cards = [...tour.querySelectorAll(".hw-stop")];
    const places = [...tour.querySelectorAll(".hw-tour__dock [role=group] button")].map(({ textContent: name }, stop) => ({ name, stop, words: meaning(name) }));
    const rooms = cards.flatMap((card, i) => {
        const price = card.querySelector(".hw-stop__price");
        const people = card.querySelector(".hw-facts li:last-child")?.textContent.match(/\d+/g) || [];
        // "room" and "suite" alone are no name
        return price ? [{ ...places[i + 1], words: places[i + 1].words.filter((word) => !["room", "suite"].includes(word)), price: [...price.childNodes].map(({ textContent: part }) => part.trim()).join(" ").trim(), size: Number(card.dataset.size), sleeps: people.reduce((sum, n) => sum + Number(n), 0), url: card.querySelector(".hw-go").href }] : [];
    });
    const dishes = [...tour.querySelectorAll("[data-dish]")].map((button) => ({ button, name: button.dataset.dish, price: button.querySelector("b").textContent, stop: Number(button.closest(".hw-menu").dataset.stop), words: meaning(button.dataset.dish) }));
    return { cards, places, rooms, dishes, answers: [], phone: document.querySelector("footer a[href^='tel:']") };
}
/** The questions and answers of the hotel, from the page that shows them. */
export async function readAnswers() {
    const page = new DOMParser().parseFromString(await (await fetch("/your-stay")).text(), "text/html");
    return [...page.querySelectorAll(".hw-answers details")].map((item) => {
        const link = item.querySelector("p a");
        const more = link && { url: link.getAttribute("href"), label: link.textContent };
        link?.remove();
        const [question, answer] = [item.querySelector("summary"), item.querySelector("p")].map((el) => el.textContent.trim().replace(/\s+/g, " "));
        return { question, answer, more, words: meaning(question), rest: meaning(answer) };
    });
}
const CALLED = { coke: "cola", coffee: "espresso", juice: "maid", soda: "fanta", spaghetti: "pasta", noodle: "pasta", mushroom: "funghi", sushi: "maki", vegan: "vegetarian", veggie: "vegetarian", veg: "vegetarian", fish: "salmon", hamburger: "burger", spritz: "aperol" };
const MEANT = { open: "restaurant bar", hour: "restaurant bar", breakfast: "restaurant", arrive: "check in", late: "check", early: "check", refund: "cancel", airport: "hotel direction", reach: "direction", address: "direction", smoke: "rule", pet: "rule", dog: "rule", lost: "left", forgot: "left", key: "check" };
function answer(asked, answers) {
    const all = asked.flatMap((word) => [word, ...(MEANT[word]?.split(" ") || [])]);
    const [best] = answers.map((item) => ({ item, score: asked.length && (hits(all, item.words) + hits(asked, item.rest) * 0.4) / Math.max(asked.length, 1.5) })).sort((a, b) => b.score - a.score);
    return best?.score >= 0.5 ? best.item : null;
}

const VIEWS = [ // the word somebody says, the closer look of the tour
    [/\b(balcon\w*|terrace|sea ?view|view)\b/, "balcony"], [/\b(bath\w*|shower|tub)\b/, "bath"], [/\bmirror\b/, "mirror"], [/\b(bed|beds|sleep)\b/, "bed"], [/\b(sofa|lounge|work)\b/, "lounge"],
    [/\bpiano\b/, "piano"], [/\bpool\b/, "pool"], [/\bwait\w*\b/, "waiting"], [/\b(front desk|desk)\b/, "desk"], [/\btable\b/, "table"],
];

/**
 * What to do about ``text``: { say, stop, view, dish, use, tool, sky, menu, close, more }. ``at``: the stop the visitor is at.
 * ``say`` is the answer in words, ``more`` a link { url, label }.
 */
export function understand(text, hotel, at) {
    const said = ` ${words(text).join(" ")} `;
    const has = (pattern) => pattern.test(said);
    const asked = meaning(text);
    const off = has(/\b(off|out|no|stop|mute|quiet|silence|without|dark)\b/);
    const price = has(/\b(price|cost|much|rate|expensive)\b/);
    const question = text.includes("?") || has(/^ (when|how|what|can|is|are|do|does|who|why|until)\b/);
    const room = named(asked, hotel.rooms)[0];
    const goTo = ({ stop, name }) => ({ stop, say: _t("%s. This way, please.", name) });
    const booking = (of) => ({ url: of?.url || "/book", label: of ? _t("Book the %s", of.name) : _t("Choose your dates") });
    const show = (of, say) => ({ stop: of.stop, say, more: booking(of) });

    if (has(/\b(leave|exit|quit|goodbye|bye|close)\b/) && !has(/\b(bar|restaurant|left)\b/)) {
        return { close: true };
    }
    if (has(/\bthank/)) {
        return { say: _t("With pleasure.") };
    }
    if (has(/^ (hi|hello|hey|namaste|good (morning|evening|afternoon))\b/) && asked.length < 3) {
        return { say: _t("Welcome. Ask me for a place, a room, or something from the menu.") };
    }
    if (!price && has(/\b(at|it|to|by|the|in) (night|day|daylight|sunset|dusk)\b|^ (night|day|daylight|sunset|sunrise)( time)? $/)) {
        const day = has(/\bday/);
        return { sky: day ? "day" : "night", say: day ? _t("Good morning. The sun is up over the bay.") : _t("The sun goes down, and the lanterns are lit.") };
    }
    if (has(/\b(guide|around|everything|tour)\b/)) {
        return { tool: "guide", say: _t("Follow me. Take over whenever you like.") };
    }
    if (has(/\bmap\b|\bwhere (am|are) (i|we)\b/)) {
        return { tool: "map", say: _t("You are here.") };
    }
    if (has(/\b(photo|picture|postcard|selfie)\b/)) {
        return { tool: "photo", say: _t("Smile. Your postcard is in your downloads.") };
    }
    if (has(/\b(play|lesson|learn|teach)\b/) || (has(/\bpiano\b/) && !off)) {
        const lesson = has(/\b(lesson|learn|teach|i)\b/);
        return { stop: 2, view: "piano", use: lesson ? "lesson" : "music", say: lesson ? _t("Sit down. Follow the light on the keys.") : _t("Something for you, on the lobby piano.") };
    }
    if (has(/\b(sound|music|noise|mute|silence|quiet)\b/)) {
        return { sound: !off, say: off ? _t("Quiet now.") : _t("Listen: the sea, the piano and your own steps.") };
    }
    if (has(/\blight\b/)) {
        return { stop: hotel.rooms.some(({ stop }) => stop === at) ? at : (room || hotel.rooms[0])?.stop, lights: !off, say: off ? _t("Lights out. Look at the window.") : _t("Lights on.") };
    }

    const ordered = asked.flatMap((word) => [word, CALLED[word] || word]); // everyday names of what is on the menu
    const dishes = named(ordered, hotel.dishes);
    const dish = dishes.find(({ stop }) => stop === at) || dishes[0];
    if (dish && !has(/\b(open|opens|hour)\b/) && (!room || hits(ordered, dish.words) > hits(asked, room.words))) {
        const alike = dishes.filter(({ name }, i) => dishes.findIndex((other) => other.name === name) === i && name !== dish.name);
        const say = alike.length && alike.length < 4
            ? _t("%(dish)s, %(price)s. We also have %(others)s.", { dish: dish.name, price: dish.price, others: alike.map(({ name, price: cost }) => `${name} (${cost})`).join(", ") })
            : _t("%(dish)s, %(price)s. Enjoy.", { dish: dish.name, price: dish.price });
        return { stop: dish.stop, dish, say };
    }

    // Which room? By price, size or people
    const rooms = [...hotel.rooms];
    const people = Number(said.match(/\b(\d+) (people|person|guest|adult|of us)/)?.[1] || said.match(/\bfor (\d)\b(?! night)/)?.[1] || (has(/\b(family|kid|child|children)\b/) && 4));
    if (rooms.length && !question && people > 1 && !room) {
        const fits = rooms.find(({ sleeps }) => sleeps >= people);
        return fits ? show(fits, _t("%(room)s has space for %(people)s: %(price)s.", { room: fits.name, people, price: fits.price })) : { say: _t("For %s people, take two rooms side by side.", people), more: booking() };
    }
    if (rooms.length && has(/\b(cheap\w*|lowest|budget|affordable)\b/)) {
        return show(rooms[0], _t("Our best price is the %(room)s: %(price)s.", { room: rooms[0].name, price: rooms[0].price })); // the cards are sorted by price
    }
    if (rooms.length && has(/\b(best|big\w*|larg\w*|luxur\w*|finest|expensive)\b/)) {
        const [most] = rooms.sort((a, b) => b.size - a.size);
        return show(most, _t("%(room)s, %(size)s m²: %(price)s.", { room: most.name, size: most.size, price: most.price }));
    }
    if (room && price) {
        return show(room, _t("%(room)s: %(price)s.", { room: room.name, price: room.price }));
    }
    if (price && has(/\broom|night|stay\b/) && rooms.length) {
        return { say: rooms.map(({ name, price: cost }) => `${name}: ${cost.replace(/ .*/, "")}`).join(". ") + ". " + _t("A night, plus tax."), more: booking() };
    }
    if (has(/\b(book|reserve|reservation|available|availability)\b/) && !has(/\b(cancel|change|table)\b/)) {
        return { ...(room && { stop: room.stop }), say: _t("Choose your dates. You see the full price before you pay."), more: booking(room) };
    }

    const known = answer(asked, hotel.answers);
    const place = named(asked, hotel.places.filter(({ stop }) => !hotel.rooms.some((other) => other.stop === stop)))[0];
    const answered = known && { say: known.answer, more: known.more };
    if (answered && question && !has(/^ (where|can i see)\b/)) {
        return answered;
    }
    const [, view] = VIEWS.find(([pattern]) => has(pattern)) || [];
    if (view) {
        const offers = (stop) => hotel.cards[stop - 1]?.querySelector(`[data-view="${view}"]`);
        const stop = room ? room.stop : offers(at) ? at : hotel.places.find((other) => offers(other.stop))?.stop;
        if (stop) {
            return { stop, view, say: `${hotel.places[stop].name}: ${offers(stop).textContent}.` };
        }
    }
    if (has(/\b(menu|hungry|eat|food|dinner|lunch)\b/) && hotel.dishes.length) {
        return { stop: 3, menu: true, say: _t("Pick what you like. I serve it here.") };
    }
    if (has(/\b(thirsty|drink|cocktail|beer|wine)\b/) && hotel.dishes.length) {
        return { stop: 4, menu: true, say: _t("What may I pour you?") };
    }
    if (room || place) {
        return room ? show(room, _t("%(room)s: %(price)s.", { room: room.name, price: room.price })) : goTo(place);
    }
    if (has(/\b(room|upstairs|suite)\b/) && rooms.length) {
        return show(rooms[0], _t("%(room)s: %(price)s.", { room: rooms[0].name, price: rooms[0].price }));
    }
    if (answered) {
        return answered;
    }
    const call = hotel.phone && { url: hotel.phone.href, label: _t("Call %s", hotel.phone.textContent.trim()) };
    return { say: has(/\b(phone|call|contact|email|talk|speak|human)\b/) ? _t("The front desk is there day and night.") : _t("That I do not know. The front desk does."), more: call };
}

/** Three things worth asking at this stop, under this sky. */
export function ideas(hotel, at, sky) {
    const [cheapest] = hotel.rooms;
    const dish = hotel.dishes.filter(({ stop }) => stop === at)[2];
    const other = sky === "day" ? _t("Make it night") : _t("Make it day");
    const here = at > 5 ? [_t("Show me the balcony"), _t("Lights off")]
        : dish ? [_t("Bring me a %s", dish.name), _t("When do you open?")]
        : at === 2 ? [_t("Play something on the piano"), other]
        : [_t("Bring me a pizza"), other];
    return [...here, cheapest && (at > 5 ? _t("How do I check in?") : _t("Your cheapest room"))].filter(Boolean);
}
