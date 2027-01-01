// The page of the guest app without internet: what the phone saved at the last visit (see static/src/js/app.js).
document.documentElement.dataset.sky = /(^|; )hotel_sky=day/.test(document.cookie) ? "day" : "night";
const saved = JSON.parse(localStorage.getItem("hotel_app_saved") || "null");
if (saved) {
    const list = document.querySelector("dl");
    for (const [label, value] of saved.facts) {
        const row = list.appendChild(document.createElement("div"));
        row.appendChild(document.createElement("dt")).textContent = label;
        row.appendChild(document.createElement("dd")).textContent = value;
    }
    const at = new Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: "medium", timeStyle: "short" });
    document.querySelector("[data-saved-at]").textContent = at.format(saved.at);
    document.querySelector("section").hidden = false;
    const call = document.querySelector("a");
    if (saved.phone) {
        call.href = `tel:${saved.phone}`;
        call.querySelector("span").textContent = saved.phone;
        call.hidden = false;
    }
}
document.querySelector("button").addEventListener("click", () => location.reload());
