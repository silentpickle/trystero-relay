// Draws /samples.json. The line chart is graph_sommelier's "line" template, with a zero baseline and gaps.

/** @typedef {{at: number, connections: number, events: number, refused: number, cpu: number, memory: number}} Row */
/** @typedef {Exclude<keyof Row, "at">} Measure */
/** @typedef {{events: number, refused: number}} Totals */
/** @typedef {{now: number, latest: Row[], totals: [Totals], merged: Row[]}} Answer */

const SIZE = { width: 520, height: 220 };
const MARGIN = { top: 12, right: 16, bottom: 28, left: 48 };
const LINE_WIDTH = 2;
const PX_PER_DATE = 100;
const VALUE_TICKS = 4;
const REFRESH_MS = 60_000;
const MS_PER_S = 1000;
/** Readings come once a minute. After three without one, the last is not "now". */
const STALE_S = 180;
const UNKNOWN = "—";
/** A hole this many times wider than usual is time the relay was not being watched. */
const GAP_FACTOR = 2.5;
const MIDDLE = 0.5;

/** @type {{measure: Measure, title: string, note: string}[]} */
const CHARTS = [
  {
    measure: "connections",
    title: "Connected",
    note: "about one per open app or browser tab; visits shorter than a minute can slip by",
  },
  { measure: "events", title: "Handshake messages per minute", note: "what the relay is for" },
  { measure: "refused", title: "Refused per minute", note: "posts that are not Trystero's" },
  { measure: "cpu", title: "CPU", note: "percent of one core; the relay may use 130" },
];

const whole = d3.format(",.0f");
const tenths = d3.format(",.1f");

/** Rows with an empty value wherever the relay was not being watched, so the line breaks there.
 * @param {Row[]} rows @param {Measure} measure */
function withGaps(rows, measure) {
  const usual = d3.quantile(d3.pairs(rows, (a, b) => b.at - a.at).sort(d3.ascending), MIDDLE) ?? 0;
  return rows.flatMap((row, index) => {
    const point = {
      t: new Date(row.at * MS_PER_S),
      v: /** @type {number | null} */ (row[measure]),
    };
    const before = rows[index - 1];
    return before && row.at - before.at > usual * GAP_FACTOR
      ? [{ t: point.t, v: null }, point]
      : [point];
  });
}

/** @param {Row[]} rows @param {Measure} measure @param {string} title */
function lineChart(rows, measure, title) {
  const points = withGaps(rows, measure);
  const [start, end] = d3.extent(points, (point) => point.t);
  const x = d3
    .scaleTime()
    .domain([start ?? new Date(), end ?? new Date()])
    .range([MARGIN.left, SIZE.width - MARGIN.right]);
  const y = d3
    .scaleLinear()
    .domain([0, Math.max(1, d3.max(points, (point) => point.v ?? 0) ?? 0)])
    .nice(VALUE_TICKS)
    .range([SIZE.height - MARGIN.bottom, MARGIN.top]);
  const line = d3
    .line(
      /** @param {{t: Date, v: number | null}} point */ (point) => x(point.t),
      (point) => y(point.v ?? 0),
    )
    .defined((point) => point.v !== null);

  const svg = d3
    .create("svg")
    .attr("viewBox", [0, 0, SIZE.width, SIZE.height].join(" "))
    .attr("role", "img")
    .attr("aria-label", title);
  svg
    .append("path")
    .attr("fill", "none")
    .attr("stroke", "var(--line)")
    .attr("stroke-width", LINE_WIDTH)
    .attr("stroke-linecap", "round") // a reading with none beside it is a dot, not nothing
    .attr("d", line(points));
  svg
    .append("g")
    .attr("class", "axis")
    .attr("transform", `translate(0,${String(SIZE.height - MARGIN.bottom)})`)
    .call(d3.axisBottom(x).ticks(SIZE.width / PX_PER_DATE));
  svg
    .append("g")
    .attr("class", "axis")
    .attr("transform", `translate(${String(MARGIN.left)},0)`)
    .call(d3.axisLeft(y).ticks(VALUE_TICKS));
  return svg.node() ?? "";
}

/** @param {Row} last @param {Answer} answer @returns {boolean} */
const isStale = (last, answer) => answer.now - last.at > STALE_S;

/** @param {Row} last @param {Answer} answer @returns {[string, string][]} */
function tiles(last, answer) {
  const { merged: rows, totals } = answer;
  const [total] = totals;
  /** @param {string} value */
  const ifFresh = (value) => (isStale(last, answer) ? UNKNOWN : value);
  return [
    ["Connected now", ifFresh(whole(last.connections))],
    ["Most at once", whole(d3.max(rows, (row) => row.connections) ?? 0)],
    ["Handshake messages", whole(total.events)],
    ["Refused", whole(total.refused)],
    ["CPU now", ifFresh(`${tenths(last.cpu)}%`)],
    ["Memory now", ifFresh(`${whole(last.memory)} MB`)],
  ];
}

/** @template {keyof HTMLElementTagNameMap} T @param {T} tag @param {(string | Node)[]} children */
function element(tag, ...children) {
  const made = document.createElement(tag);
  made.append(...children);
  return made;
}

/** @param {string} id */
function byId(id) {
  const found = document.getElementById(id);
  if (found === null) throw new Error(`page.html has no #${id}`);
  return found;
}

/** @param {string} text */
const say = (text) => {
  byId("status").textContent = text;
};

async function refresh() {
  const hours = /** @type {HTMLSelectElement} */ (byId("hours")).value;
  const response = await fetch(`samples.json?hours=${hours}`);
  /** @type {unknown} */
  const body = await response.json();
  const answer = /** @type {Answer} */ (body);
  const last = answer.latest[0];
  if (last === undefined) {
    say("Nothing recorded yet. The first reading comes a minute after a start.");
    return;
  }
  const when = new Date(last.at * MS_PER_S).toLocaleString();
  say(isStale(last, answer) ? `No readings since ${when}` : `Last reading ${when}`);
  byId("tiles").replaceChildren(
    ...tiles(last, answer).map(([name, value]) =>
      element("div", element("dt", name), element("dd", value)),
    ),
  );
  byId("charts").replaceChildren(
    ...CHARTS.map(({ measure, title, note }) =>
      element(
        "section",
        element("h2", title),
        element("p", note),
        lineChart(answer.merged, measure, title),
      ),
    ),
  );
}

const refreshAndReport = () => {
  refresh().catch((/** @type {unknown} */ error) => {
    say(`Could not read the relay's numbers: ${String(error)}`);
  });
};

byId("hours").addEventListener("change", refreshAndReport);
setInterval(() => {
  if (!document.hidden) refreshAndReport();
}, REFRESH_MS);
refreshAndReport();
