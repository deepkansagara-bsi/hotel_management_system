// The room's page around its requests and its menu: the sky over the hotel at this hour, the ribbon of the stay, two tabs.
import { skyColours, skyRibbon } from "@hotel_base/stay/sky_ribbon";

const requests = document.querySelector(".o_hgr");
if (requests) {
    const page = JSON.parse(requests.dataset.page);
    const paintSky = ({ story }) => {
        const [top, middle, horizon] = skyColours(story, Date.parse(story.now + "Z"));
        document.querySelector(".o_hrs_sky").style.background = `linear-gradient(${top}, ${middle} 62%, ${horizon})`;
    };
    paintSky(page);
    const ribbon = skyRibbon(document.querySelector(".o_hrs_ribbon"), page.story, { height: 130 });
    requests.addEventListener("hotel-requests", ({ detail }) => {
        paintSky(detail);
        ribbon.update(detail.story);
    });

    const tabs = [...document.querySelectorAll(".o_hrs_tab")];
    const show = (tab) => {
        for (const other of tabs) {
            other.setAttribute("aria-selected", other === tab);
            other.tabIndex = other === tab ? 0 : -1;
            document.getElementById(other.getAttribute("aria-controls")).hidden = other !== tab;
        }
    };
    tabs.forEach((tab, index) => {
        tab.addEventListener("click", () => show(tab));
        tab.addEventListener("keydown", (ev) => {
            if (["ArrowLeft", "ArrowRight"].includes(ev.key)) {
                tabs[1 - index].focus();
                show(tabs[1 - index]);
            }
        });
    });
    if (tabs.length) {
        show(tabs[location.hash === "#food" ? 1 : 0]);
    }
}
