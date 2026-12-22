import { Component, onWillStart, onWillUnmount, useEffect, useRef, xml } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { browser } from "@web/core/browser/browser";

export function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(`--hms-${name}`).trim();
}

/** Writes each bar's value at its tip; enable with `options.plugins.tipValues = { format }`. */
const tipValues = {
    id: "tipValues",
    afterDatasetsDraw(chart, args, { format }) {
        if (!format) {
            return;
        }
        const { ctx, data } = chart;
        ctx.save();
        ctx.fillStyle = token("ink");
        ctx.font = `600 12px ${chart.options.font.family}`;
        ctx.textBaseline = "middle";
        chart.getDatasetMeta(0).data.forEach((bar, index) =>
            ctx.fillText(format(data.datasets[0].data[index]), bar.x + 8, bar.y));
        ctx.restore();
    },
};

/** A Chart.js chart in the hotel's look that keeps its canvas between refreshes, with its numbers as a table. */
export class HotelChart extends Component {
    static template = xml`
        <div class="o_hms_chart" t-attf-style="height: {{props.height}}px">
            <canvas t-ref="canvas" role="img" t-att-aria-label="props.label"/>
        </div>
        <details class="o_hms_chart_table">
            <summary>Show as table</summary>
            <table class="table table-sm">
                <thead><tr><th t-foreach="props.table.head" t-as="cell" t-key="cell_index" t-esc="cell"/></tr></thead>
                <tbody><tr t-foreach="props.table.rows" t-as="row" t-key="row_index"><td t-foreach="row" t-as="cell" t-key="cell_index" t-esc="cell"/></tr></tbody>
            </table>
        </details>`;
    static props = {
        label: String,
        height: Number,
        type: String,
        data: Object,
        options: Object,
        table: Object, // { head: [], rows: [[]] }
        onPick: Function, // (index, datasetIndex) of the clicked mark
    };

    setup() {
        this.canvas = useRef("canvas");
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useEffect(() => this.draw(), () => [this.props.data]);
        onWillUnmount(() => this.chart?.destroy());
    }

    draw() {
        const { type, data } = this.props;
        const options = this.options;
        if (this.chart) {
            Object.assign(this.chart, { data, options });
            return this.chart.update();
        }
        this.chart = new Chart(this.canvas.el, { type, data, options, plugins: [tipValues] });
    }

    get options() {
        const { options } = this.props;
        const scale = {
            border: { display: false },
            grid: { color: token("border") },
            ticks: { color: token("text-muted"), maxRotation: 0, autoSkipPadding: 14 },
        };
        const merge = (axis) => ({ ...scale, ...axis, ticks: { ...scale.ticks, ...axis.ticks }, grid: { ...scale.grid, ...axis.grid } });
        return {
            maintainAspectRatio: false,
            font: { family: getComputedStyle(this.canvas.el).fontFamily },
            animation: browser.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 500 },
            interaction: { mode: "index", intersect: false },
            ...options,
            onClick: (ev, [mark]) => mark && this.props.onPick(mark.index, mark.datasetIndex),
            onHover: (ev, marks) => (ev.native.target.style.cursor = marks.length ? "pointer" : ""),
            plugins: {
                legend: { display: false },
                ...options.plugins,
                tooltip: {
                    backgroundColor: token("night"), titleColor: token("on-night"), bodyColor: token("on-night"),
                    padding: 12, cornerRadius: 10, boxPadding: 6, usePointStyle: true, ...options.plugins?.tooltip,
                },
            },
            scales: { x: merge(options.scales.x), y: merge(options.scales.y) },
        };
    }
}
