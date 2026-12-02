"use client";

import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  Activity, ArrowDownRight, BarChart3, Boxes, CalendarDays,
  ChevronRight, CircleHelp, Database, Download, Gauge, Layers3, LayoutDashboard,
  PackageCheck, Radar, RotateCcw, Search, ShieldCheck, Sparkles, Truck,
} from "lucide-react";
import Chart from "./chart";
import { exportUrl, getApi } from "./api";
import { useDashboard, type View } from "./store";
import type { FilterOptions, Filters, Overview, TimePoint } from "./types";

const nav: { id: View; label: string; icon: typeof LayoutDashboard; group: string }[] = [
  { id: "overview", label: "Executive overview", icon: LayoutDashboard, group: "COMMAND CENTER" },
  { id: "health", label: "Data health", icon: ShieldCheck, group: "TRAINING DATA" },
  { id: "demand", label: "Demand explorer", icon: Activity, group: "TRAINING DATA" },
  { id: "anomalies", label: "Anomaly monitor", icon: Radar, group: "TRAINING DATA" },
  { id: "forecast", label: "Forecast & accuracy", icon: BarChart3, group: "PREDICTION" },
  { id: "drivers", label: "Driver relationships", icon: Gauge, group: "PLANNING TOOLS" },
  { id: "lifecycle", label: "Lifecycle", icon: Layers3, group: "PLANNING TOOLS" },
  { id: "stockouts", label: "Stockouts & lost sales", icon: Truck, group: "PLANNING TOOLS" },
  { id: "procurement", label: "Procurement worksheet", icon: PackageCheck, group: "PLANNING TOOLS" },
];

const format = (n: number | null | undefined) => n == null ? "—" : new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(n);
const money = (n: number | null | undefined) => n == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: n >= 1_000_000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(n);

function useApi<T>(path: string, filters: Partial<Filters> = {}, enabled = true) {
  const key = JSON.stringify(filters);
  const requestKey = `${path}?${key}`;
  const [result, setResult] = useState<{ key: string; data: T | null; error: string | null }>({
    key: "", data: null, error: null,
  });
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    getApi<T>(path, JSON.parse(key) as Partial<Filters>)
      .then((value) => { if (active) setResult({ key: requestKey, data: value, error: null }); })
      .catch((reason) => { if (active) setResult({ key: requestKey, data: null, error: String(reason.message || reason) }); });
    return () => { active = false; };
  }, [path, key, requestKey, enabled]);
  return {
    data: result.key === requestKey ? result.data : null,
    error: result.key === requestKey ? result.error : null,
    loading: enabled && result.key !== requestKey,
  };
}

function Status({ loading, error, children }: { loading: boolean; error: string | null; children: React.ReactNode }) {
  if (loading) return <div className="state-card"><div className="loading-orbit" /><strong>Loading the latest planning run</strong><span>Preparing source-backed figures…</span></div>;
  if (error) return <div className="state-card error"><CircleHelp size={26} /><strong>Data is not available yet</strong><span>{error}</span><small>Run the pipeline, start the API, then refresh this page.</small></div>;
  return <>{children}</>;
}

function Pill({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "lime" | "blue" | "orange" }) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

function timelineOption(history: TimePoint[], forecast: TimePoint[], dark = false, showShipped = false): EChartsOption {
  const dates = [...history.map((item) => item.Date), ...forecast.map((item) => item.Date)];
  const length = history.length;
  const line = dark ? "#f5f9f7" : "#172f2b";
  const secondary = dark ? "#89d7f0" : "#1167c8";
  const axis = dark ? "#aabcb6" : "#7e9089";
  const base = new Array(length).fill(null);
  return {
    animationDuration: 350,
    grid: { top: 22, right: 22, bottom: 40, left: 54 },
    tooltip: { trigger: "axis", backgroundColor: "#112622", borderColor: "#315046", textStyle: { color: "#fff" } },
    xAxis: { type: "category", data: dates, boundaryGap: false, axisLabel: { color: axis, interval: Math.max(0, Math.ceil(dates.length / 9) - 1) }, axisLine: { lineStyle: { color: dark ? "#3d504a" : "#dce5df" } }, axisTick: { show: false } },
    yAxis: { type: "value", axisLabel: { color: axis, formatter: (value: number) => value >= 1_000_000 ? `${(value / 1_000_000).toFixed(1)}m` : value >= 1_000 ? `${(value / 1_000).toFixed(0)}k` : String(value) }, splitLine: { lineStyle: { color: dark ? "#2d403a" : "#e9eeea", type: "dashed" } } },
    series: [
      { name: "History", type: "line", symbol: "none", lineStyle: { color: line, width: 2.5 }, data: [...history.map((item) => item.demand_units ?? null), ...base.slice(0, forecast.length)] },
      ...(showShipped && history.some((item) => item.shipped_units != null && item.demand_units !== item.shipped_units) ? [{ name: "Shipped units", type: "line" as const, symbol: "none", lineStyle: { color: "#ec8b56", width: 1.7, type: "dashed" as const }, data: [...history.map((item) => item.shipped_units ?? null), ...base.slice(0, forecast.length)] }] : []),
      { name: "P10 base", type: "line", stack: "band", symbol: "none", lineStyle: { opacity: 0 }, itemStyle: { opacity: 0 }, data: [...base, ...forecast.map((item) => item.p10 ?? null)] },
      { name: "P10–P90", type: "line", stack: "band", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: dark ? "rgba(170,235,109,.20)" : "rgba(35,125,223,.14)" }, data: [...base, ...forecast.map((item) => (item.p90 ?? 0) - (item.p10 ?? 0))] },
      { name: "Forecast", type: "line", symbol: "none", smooth: 0.22, lineStyle: { color: secondary, width: 3 }, itemStyle: { color: secondary }, data: [...base, ...forecast.map((item) => item.submission_units ?? null)], markLine: forecast.length ? { symbol: "none", label: { formatter: "FORECAST", color: axis, position: "insideEndTop" }, lineStyle: { color: dark ? "#9fdc81" : "#2d78c8", type: "dashed" }, data: [{ xAxis: forecast[0].Date }] } : undefined },
    ],
  } as EChartsOption;
}

function barOption(items: Record<string, string | number>[], label: string, horizontal = true): EChartsOption {
  const top = items.slice(0, 7);
  const labels = top.map((item) => String(item[label]));
  const values = top.map((item) => Number(item.submission_units ?? item.affected_rows ?? 0));
  return {
    animationDuration: 350,
    grid: { left: horizontal ? 125 : 36, top: 12, right: 22, bottom: horizontal ? 12 : 65, containLabel: false },
    tooltip: { trigger: "axis" },
    xAxis: horizontal ? { type: "value", axisLabel: { color: "#83938c", formatter: (n: number) => n >= 1000 ? `${Math.round(n / 1000)}k` : String(n) }, splitLine: { lineStyle: { color: "#eef2ee" } } } : { type: "category", data: labels, axisLabel: { color: "#7a8c84", rotate: 28 }, axisLine: { show: false } },
    yAxis: horizontal ? { type: "category", inverse: true, data: labels, axisLabel: { color: "#45584e", fontSize: 11 }, axisLine: { show: false }, axisTick: { show: false } } : { type: "value", splitLine: { lineStyle: { color: "#eef2ee" } }, axisLabel: { color: "#83938c" } },
    series: [{ type: "bar", data: values, barWidth: 12, itemStyle: { color: "#1371d6", borderRadius: 7 } }],
  } as EChartsOption;
}

function OverviewView({ filters }: { filters: Filters }) {
  const manifest = useApi<{ status: string }>("manifest");
  const pricing = useApi<{ policy: string; future_january_changes?: { month: string; assumed_change_pct: number }[] }>("pricing");
  const { data, error, loading } = useApi<Overview>("overview", filters);
  return <Status loading={loading} error={error}>{data && <>
    <div className="hero-grid">
      <section className="hero-card">
        <div className="hero-top"><div><div className="hero-kicker"><span className="live-dot" /> CONTROL TOWER · 19-MONTH HORIZON</div><h2>Demand, in focus.</h2><p>From observed orders to a clear view of what comes next.</p></div><Pill tone="lime">NOV 2026 — MAY 2028</Pill></div>
        <div className="hero-metrics"><div><span>Submitted forecast</span><strong>{format(data.headline.submission_units)}</strong><small>units across {format(data.headline.forecast_rows)} forecast keys</small></div><div><span>Estimated revenue</span><strong>{money(data.headline.forecast_revenue_usd)}</strong><small>based on documented price assumptions</small></div><div><span>Versus prior 19 months</span><strong className="hero-change">{data.headline.change_pct == null ? "—" : `${data.headline.change_pct > 0 ? "+" : ""}${data.headline.change_pct}%`}</strong><small>unconstrained demand comparison</small></div></div>
        <div className="hero-chart"><Chart option={timelineOption(data.history, data.forecast, true)} height={310} /></div>
        <div className="chart-legend"><span><i className="legend-history" /> Historical {data.history_measure.includes("shipments") ? "shipments" : "demand"}</span><span><i className="legend-forecast" /> Submitted forecast</span><span><i className="legend-band" /> {manifest.data?.status === "complete" ? "P10–P90 portfolio scenario" : "Provisional P10–P90 band"}</span></div>
      </section>
      <aside className="pulse-card"><div className="pulse-header"><div className="eyebrow">PLANNING PULSE</div><Sparkles size={19} /></div><h3>The next chapter<br /><em>of demand.</em></h3><p>Explore how product families and regions shape the outlook. Every figure is generated from the latest validated run.</p><div className="pulse-stat"><span>Expected demand</span><strong>{format(data.headline.expected_units)} <small>units</small></strong></div><div className="pulse-foot"><span className="pulse-orb" /><span>History → Forecast<br /><small>One connected timeline</small></span><ChevronRight size={18} /></div></aside>
    </div>
    {data.message && <div className="notice">{data.message}</div>}
    {pricing.data && <div className="notice"><Gauge size={16} /> Revenue assumption: {pricing.data.policy}</div>}
    <section className="panel"><div className="panel-top"><div><div className="eyebrow">USD THROUGH TIME</div><h3>Revenue from history into the outlook</h3></div><Pill tone="blue">Historical → forecast</Pill></div><Chart option={timelineOption(data.history.map((row) => ({ ...row, demand_units: row.revenue_usd })), data.forecast.map((row) => ({ ...row, submission_units: row.revenue_usd, p10: null, p90: null })))} height={230} /><div className="chart-note">Forecast revenue uses submitted units multiplied by the documented SKU price path. The historical line uses cleaned transaction revenue.</div></section>
    <div className="cards-3">
      {([ ["Product families", "family"], ["Global regions", "region"], ["Sales channels", "channel"] ] as const).map(([title, key]) => <section className="panel" key={key}><div className="panel-top"><div><div className="eyebrow">FORECAST MIX</div><h3>{title}</h3></div><span className="tiny-icon"><Boxes size={17} /></span></div><Chart option={barOption(data.mix[key] || [], key === "family" ? "Product_Family" : key === "region" ? "Region" : "Sales_Channel")} height={220} /></section>)}
    </div>
  </>}</Status>;
}

type Health = { scope: string; issues: { source_file: string; issue_type: string; action: string; affected_rows: number }[]; raw_rows: Record<string, number>; clean_transaction_rows: number; clean_history_rows: number; unresolved_revenue_mismatches: number; issue_count: number };
function HealthView() {
  const { data, error, loading } = useApi<Health>("data-health");
  const top = useMemo(() => data?.issues?.slice().sort((a, b) => b.affected_rows - a.affected_rows) || [], [data]);
  return <Status loading={loading} error={error}>{data && <><div className="notice"><Database size={17} /> Source quality is a global audit. Family, SKU, region, channel and customer filters do not change these file-level counts.</div><div className="stat-grid"><Metric label="Issues recorded" value={format(data.issue_count)} detail="auditable source-row decisions" icon={ShieldCheck} /><Metric label="Clean transactions" value={format(data.clean_transaction_rows)} detail="after duplicate and key checks" icon={Database} /><Metric label="Monthly history rows" value={format(data.clean_history_rows)} detail="including missing and lifecycle states" icon={CalendarDays} /><Metric label="Price/revenue review" value={format(data.unresolved_revenue_mismatches)} detail="unresolved reconciliation cases" icon={Search} /></div><div className="content-grid"><section className="panel"><div className="panel-top"><div><div className="eyebrow">QUALITY SIGNALS</div><h3>Most frequent fixes</h3></div></div><Chart option={barOption(top.slice(0, 7).map((r) => ({ ...r, label: r.issue_type.replaceAll("_", " ") })), "label")} height={320} /></section><section className="panel"><div className="panel-top"><div><div className="eyebrow">SOURCE INVENTORY</div><h3>Rows by input file</h3></div></div><div className="source-list">{Object.entries(data.raw_rows).map(([name, count]) => <div key={name}><span>{name}</span><strong>{format(count)}</strong></div>)}</div></section></div><section className="panel"><div className="panel-top"><div><div className="eyebrow">AUDIT TRAIL</div><h3>Issue register summary</h3></div><Pill>{format(data.issues.length)} issue types</Pill></div><div className="table-wrap"><table><thead><tr><th>Source file</th><th>Issue</th><th>Action</th><th className="num">Rows</th></tr></thead><tbody>{top.slice(0, 40).map((row, index) => <tr key={`${row.source_file}-${row.issue_type}-${index}`}><td>{row.source_file}</td><td>{row.issue_type.replaceAll("_", " ")}</td><td><Pill tone={row.action === "exclude" ? "orange" : "blue"}>{row.action.replaceAll("_", " ")}</Pill></td><td className="num">{format(row.affected_rows)}</td></tr>)}</tbody></table></div></section></>}</Status>;
}

function Metric({ label, value, detail, icon: Icon }: { label: string; value: string; detail: string; icon: typeof LayoutDashboard }) { return <div className="metric"><div className="metric-top"><span>{label}</span><Icon size={18} /></div><strong>{value}</strong><small>{detail}</small></div>; }

type Demand = { series: TimePoint[]; measure: string; zero_months: number; seasonality: { calendar_month: string; demand_units: number }[]; message: string | null; limited_history?: boolean };
function DemandView({ filters }: { filters: Filters }) {
  const { data, error, loading } = useApi<Demand>("demand", filters);
  return <Status loading={loading} error={error}>{data && <>{data.message && <div className="notice">{data.message}</div>}<div className="stat-grid three"><Metric label="Months shown" value={format(data.series.length)} detail={data.limited_history ? "Limited history: interpret seasonality carefully" : "available historical months"} icon={CalendarDays} /><Metric label="Zero-demand months" value={format(data.zero_months)} detail="recorded or inferred within active history" icon={Activity} /><Metric label="Current measure" value={data.measure.includes("shipment") ? "Shipped" : "Demand"} detail={data.measure.includes("shipment") ? "Customer/channel history is shipment-scoped" : "stockout-adjusted where supported"} icon={Gauge} /></div><section className="panel"><div className="panel-top"><div><div className="eyebrow">2019 — OCT 2026</div><h3>Historical demand pattern</h3></div><Pill tone="blue">{data.measure.replaceAll("_", " ")}</Pill></div><Chart option={timelineOption(data.series, [], false, true)} height={340} /></section><div className="content-grid"><section className="panel"><div className="panel-top"><div><div className="eyebrow">MONTHLY RHYTHM</div><h3>Typical seasonality</h3></div></div><Chart option={{ grid: { left: 45, right: 20, top: 15, bottom: 30 }, tooltip: { trigger: "axis" }, xAxis: { type: "category", data: data.seasonality.map((r) => r.calendar_month) }, yAxis: { type: "value", splitLine: { lineStyle: { color: "#eef2ee" } } }, series: [{ type: "bar", data: data.seasonality.map((r) => r.demand_units), barWidth: 18, itemStyle: { color: "#1371d6", borderRadius: 6 } }] }} height={230} /></section><section className="panel explainer"><div className="eyebrow">HOW TO READ THIS</div><h3>Shipped ≠ requested</h3><p>When supply was constrained, the forecast learns from requested demand where the stockout ledger supports it. Customer and channel history is shown as shipments because stockout corrections are available at SKU-region level.</p><div className="inline-rule"><span className="blue-dot" /> Recorded zero stays zero</div><div className="inline-rule"><span className="lime-dot" /> Missing rows remain explicitly classified</div></section></div></>}</Status>;
}

type AnomalyData = { total: number; rows: Record<string, string | number | null>[] };
function AnomalyView({ filters }: { filters: Filters }) {
  const { data, error, loading } = useApi<AnomalyData>("anomalies", filters);
  return <Status loading={loading} error={error}>{data && <><div className="stat-grid three"><Metric label="Flags in selection" value={format(data.total)} detail="candidate points requiring interpretation" icon={Radar} /><Metric label="Action" value="Audited" detail="original observations remain visible" icon={ShieldCheck} /><Metric label="Method" value="Robust" detail="series level plus event evidence" icon={Activity} /></div><section className="panel"><div className="panel-top"><div><div className="eyebrow">EXCEPTION REGISTER</div><h3>Unusual demand points</h3></div><Pill>{format(data.rows.length)} shown</Pill></div><div className="table-wrap"><table><thead><tr><th>Month</th><th>SKU</th><th>Region</th><th className="num">Observed</th><th className="num">Reference</th><th className="num">Model input</th><th>Classification</th><th>Action</th><th>Evidence</th></tr></thead><tbody>{data.rows.map((row, index) => <tr key={index}><td>{row.Date}</td><td className="mono">{row.SKU_ID}</td><td>{row.Region}</td><td className="num">{format(Number(row.observed_units))}</td><td className="num">{format(Number(row.expected_units))}</td><td className="num">{format(Number(row.adjusted_units))}</td><td><Pill tone="orange">{String(row.anomaly_type).replaceAll("_", " ")}</Pill></td><td>{String(row.action).replaceAll("_", " ")}</td><td>{String(row.evidence || "—")}</td></tr>)}</tbody></table></div>{data.total === 0 && <div className="empty-note">No anomaly candidates match these filters.</div>}</section></>}</Status>;
}

type ForecastData = { monthly: TimePoint[]; rows: Record<string, string | number | null>[]; total: number; row_count: number; message: string | null; range_method?: string };
type AccuracyDetail = { label: string | number; rows: number; wape: number; bias: number };
type Accuracy = { status: string; message?: string; summary: { origin: string; method: string; rows: number; wape: number; bias: number }[]; scored_rows?: number; total_rows?: number; selected_method?: string; breakdowns?: Record<string, AccuracyDetail[]>; caveat?: string; range_diagnostics?: { nominal_coverage: number; folds: { origin: string; calibration_rows: number; validation_rows: number; p10_p90_coverage: number; average_width_units: number }[]; caveat: string } | null };
function ForecastView({ filters }: { filters: Filters }) {
  const manifest = useApi<{ status: string }>("manifest");
  const forecast = useApi<ForecastData>("forecast", filters);
  const history = useApi<Overview>("overview", filters);
  const accuracy = useApi<Accuracy>("accuracy", filters);
  return <Status loading={forecast.loading || history.loading} error={forecast.error || history.error}>{forecast.data && history.data && <><div className="stat-grid three"><Metric label="Submitted forecast" value={format(forecast.data.total)} detail="Nov 2026–May 2028 units" icon={BarChart3} /><Metric label="Test keys covered" value={format(forecast.data.row_count)} detail="exact filtered submission rows" icon={Boxes} /><Metric label="Range" value="P10–P90" detail={manifest.data?.status === "complete" ? "calibrated row bands; portfolio scenario interval" : "provisional baseline band"} icon={Gauge} /></div>{forecast.data.message && <div className="notice">{forecast.data.message}</div>}<section className="panel"><div className="panel-top"><div><div className="eyebrow">CONTINUOUS OUTLOOK</div><h3>History flows into forecast</h3></div><Pill tone="blue">Forecast begins Nov 2026</Pill></div><Chart option={timelineOption(history.data.history, forecast.data.monthly)} height={360} /><div className="chart-note">{manifest.data?.status === "complete" ? forecast.data.range_method : "The current range is a provisional baseline band. Rolling-origin calibration is pending."}</div></section><section className="panel"><div className="panel-top"><div><div className="eyebrow">FORECAST TRUST</div><h3>Rolling-origin accuracy</h3></div>{accuracy.data?.status === "ready" && <Pill tone="lime">{format(accuracy.data.scored_rows)} scored rows</Pill>}</div>{accuracy.data?.status === "ready" ? <div className="table-wrap"><table><thead><tr><th>Origin</th><th>Model</th><th className="num">Scored rows</th><th className="num">WAPE</th><th className="num">Bias</th></tr></thead><tbody>{accuracy.data.summary.map((r, index) => <tr key={index}><td>{r.origin}</td><td>{r.method}</td><td className="num">{format(r.rows)}</td><td className="num">{(r.wape * 100).toFixed(1)}%</td><td className="num">{(r.bias * 100).toFixed(1)}%</td></tr>)}</tbody></table></div> : <div className="empty-note">{accuracy.data?.message || "Backtest results will appear when the model run completes."}</div>}</section></>}</Status>;
}

type DriverRow = { family: string; indicator: string; best_lag_months: number; spearman_r: number; early_r: number | null; recent_r: number | null; stable: boolean; observations: number };
function AnomalyTrend({ filters }: { filters: Filters }) {
  const demand = useApi<Demand>("demand", filters, Boolean(filters.sku && filters.region));
  const anomalies = useApi<AnomalyData>("anomalies", filters, Boolean(filters.sku && filters.region));
  if (!filters.sku || !filters.region) return <div className="notice"><Radar size={16} /> Choose one SKU and region to inspect flags against its demand history.</div>;
  const series = demand.data?.series || [];
  const flagged = anomalies.data?.rows || [];
  const option: EChartsOption = {
    grid: { left: 50, right: 28, top: 30, bottom: 42 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: series.map((row) => row.Date), axisLabel: { color: "#82938a", interval: 11 } },
    yAxis: { type: "value", name: "Units", splitLine: { lineStyle: { color: "#edf1ed" } } },
    series: [
      { name: "Demand", type: "line", data: series.map((row) => row.demand_units ?? null), symbol: "none", lineStyle: { color: "#1472d8", width: 2 } },
      { name: "Flagged point", type: "scatter", data: series.map((row) => { const value = flagged.find((flag) => flag.Date === row.Date)?.observed_units; return value == null ? null : Number(value); }), symbolSize: 10, itemStyle: { color: "#f07b40" } },
    ],
  };
  return <Status loading={demand.loading || anomalies.loading} error={demand.error || anomalies.error}><section className="panel"><div className="panel-top"><div><div className="eyebrow">SERIES CONTEXT</div><h3>Flags alongside observed history</h3></div><Pill tone="orange">{format(flagged.length)} flags</Pill></div><Chart option={option} height={300} /><div className="chart-note">The line shows published demand; orange dots mark original observations retained in the anomaly register. Read the action column above for model treatment.</div></section></Status>;
}
function ForecastExport({ filters }: { filters: Filters }) {
  return <div className="export-strip"><div><strong>Take the forecast into your planning workflow</strong><span>Download the rows matching the current filters, including submitted units, ranges and revenue assumptions.</span></div><a href={exportUrl(filters)}><Download size={16} /> Export filtered CSV</a></div>;
}
type StockoutInferredData = { inferred_count: number; inferred_units_added: number; inferred_rows: { Date: string; SKU_ID: string; Region: string; shipped_units: number; demand_units: number; prior_six_median: number }[]; global_detection?: { recorded_case_recall: number; known_recorded_cases_testable: number; unlabeled_candidates: number; interpretation: string } };
function StockoutInferred({ filters }: { filters: Filters }) {
  const { data, error, loading } = useApi<StockoutInferredData>("stockouts", filters);
  return <Status loading={loading} error={error}>{data && <><div className="stat-grid three"><Metric label="Inferred stockout months" value={format(data.inferred_count)} detail="in this selection; independent event-backed evidence" icon={Radar} /><Metric label="Demand units recovered" value={format(data.inferred_units_added)} detail="conservative estimate above shipped units" icon={ArrowDownRight} /><Metric label="Detector recall" value={data.global_detection ? `${(data.global_detection.recorded_case_recall * 100).toFixed(1)}%` : "—"} detail="global recorded-case diagnostic" icon={Gauge} /></div><section className="panel"><div className="panel-top"><div><div className="eyebrow">UNRECORDED SHORTFALL CANDIDATES</div><h3>Inferred demand corrections</h3></div><Pill>{format(data.inferred_rows.length)} shown</Pill></div><div className="table-wrap"><table><thead><tr><th>Month</th><th>SKU</th><th>Region</th><th className="num">Shipped</th><th className="num">Adjusted demand</th><th className="num">Prior median</th></tr></thead><tbody>{data.inferred_rows.map((row, index) => <tr key={index}><td>{row.Date}</td><td className="mono">{row.SKU_ID}</td><td>{row.Region}</td><td className="num">{format(row.shipped_units)}</td><td className="num">{format(row.demand_units)}</td><td className="num">{format(row.prior_six_median)}</td></tr>)}</tbody></table></div><div className="chart-note">{data.global_detection?.interpretation}</div></section></>}</Status>;
}
function AccuracyBreakdowns({ filters }: { filters: Filters }) {
  const { data } = useApi<Accuracy>("accuracy", filters);
  if (data?.status !== "ready" || !data.breakdowns) return null;
  return <section className="panel"><div className="panel-top"><div><div className="eyebrow">WHERE TO TRUST THE FORECAST</div><h3>Accuracy by family, region and horizon</h3></div><Pill tone="blue">{data.selected_method?.replaceAll("_", " ")}</Pill></div>
    <div className="accuracy-grids">{([ ["Product family", "family"], ["Region", "region"], ["Forecast month", "horizon"] ] as const).map(([title, key]) => <div className="accuracy-card" key={key}><strong>{title}</strong><div className="table-wrap"><table><thead><tr><th>{title}</th><th className="num">WAPE</th><th className="num">Bias</th></tr></thead><tbody>{(data.breakdowns?.[key] || []).map((row) => <tr key={row.label}><td>{key === "horizon" ? `Month ${row.label}` : row.label}</td><td className="num">{(row.wape * 100).toFixed(1)}%</td><td className="num">{(row.bias * 100).toFixed(1)}%</td></tr>)}</tbody></table></div></div>)}</div>
    <div className="chart-note">{data.caveat}</div>
  </section>;
}
function RangeCoverage({ filters }: { filters: Filters }) {
  const { data } = useApi<Accuracy>("accuracy", filters);
  const report = data?.range_diagnostics;
  if (!report?.folds.length) return null;
  return <section className="panel"><div className="panel-top"><div><div className="eyebrow">GLOBAL INTERVAL VALIDATION</div><h3>Did row-level P10–P90 contain demand?</h3></div><Pill tone="blue">80% nominal</Pill></div><div className="table-wrap"><table><thead><tr><th>Backtest origin</th><th className="num">Calibration rows</th><th className="num">Validation rows</th><th className="num">Measured coverage</th><th className="num">Average width</th></tr></thead><tbody>{report.folds.map((fold) => <tr key={fold.origin}><td>{fold.origin}</td><td className="num">{format(fold.calibration_rows)}</td><td className="num">{format(fold.validation_rows)}</td><td className="num">{(fold.p10_p90_coverage * 100).toFixed(1)}%</td><td className="num">{format(fold.average_width_units)} units</td></tr>)}</tbody></table></div><div className="chart-note">This global row-level diagnostic does not change with the selection above; portfolio coverage is not independently validated. {report.caveat}</div></section>;
}
type PowertrainRow = { application: string; recent_units: number; prior_units: number; growth_pct: number | null; recent_share_pct: number | null };
type DriverData = { status: string; message?: string; scope?: string; method?: string; lag_rows?: DriverRow[]; powertrain?: PowertrainRow[]; ev_adoption_index?: { recent_mean: number | null; prior_mean: number | null }; caveat?: string };
function DriversView({ filters }: { filters: Filters }) {
  const { data, error, loading } = useApi<DriverData>("drivers", filters);
  const rows = data?.lag_rows?.slice(0, 24) || [];
  return <Status loading={loading} error={error}>{data && <>
    {data.status !== "ready" ? <div className="notice">{data.message || "Driver analysis is unavailable for this selection."}</div> : <>
      <div className="stat-grid three"><Metric label="Relationships tested" value={format(data.lag_rows?.length)} detail="family × economic indicator combinations" icon={Gauge} /><Metric label="Stable signals" value={format(data.lag_rows?.filter((row) => row.stable).length)} detail="same direction across early and recent windows" icon={Activity} /><Metric label="EV adoption index" value={data.ev_adoption_index?.recent_mean?.toFixed(1) || "—"} detail="latest twelve-month average" icon={Sparkles} /></div>
      {data.scope && <div className="notice">{data.scope}. These are historical associations and do not imply causation.</div>}
      <section className="panel"><div className="panel-top"><div><div className="eyebrow">LEADING INDICATORS</div><h3>Macro signals by product family</h3></div><Pill tone="blue">0–6 month lag</Pill></div><div className="table-wrap"><table><thead><tr><th>Family</th><th>Indicator</th><th className="num">Lag</th><th className="num">Association</th><th className="num">Early</th><th className="num">Recent</th><th>Stability</th></tr></thead><tbody>{rows.map((row) => <tr key={`${row.family}-${row.indicator}`}><td>{row.family}</td><td>{row.indicator.replaceAll("_", " ")}</td><td className="num">{row.best_lag_months} mo</td><td className="num">{row.spearman_r.toFixed(2)}</td><td className="num">{row.early_r?.toFixed(2) ?? "—"}</td><td className="num">{row.recent_r?.toFixed(2) ?? "—"}</td><td><Pill tone={row.stable ? "lime" : "orange"}>{row.stable ? "Stable" : "Changed"}</Pill></td></tr>)}</tbody></table></div><div className="chart-note">{data.method}. {data.caveat}</div></section>
      <section className="panel"><div className="panel-top"><div><div className="eyebrow">POWERTRAIN TRANSITION</div><h3>ICE, EV and universal demand</h3></div><Pill>Latest 12 months</Pill></div><div className="table-wrap"><table><thead><tr><th>Application</th><th className="num">Prior year units</th><th className="num">Recent units</th><th className="num">Growth</th><th className="num">Recent mix</th></tr></thead><tbody>{(data.powertrain || []).map((row) => <tr key={row.application}><td>{row.application}</td><td className="num">{format(row.prior_units)}</td><td className="num">{format(row.recent_units)}</td><td className="num">{row.growth_pct == null ? "—" : `${row.growth_pct > 0 ? "+" : ""}${row.growth_pct}%`}</td><td className="num">{row.recent_share_pct == null ? "—" : `${row.recent_share_pct}%`}</td></tr>)}</tbody></table></div></section>
    </>}
  </>}</Status>;
}

function AuxiliaryView({ view, filters }: { view: View; filters: Filters }) {
  const manifest = useApi<{ status: string }>("manifest");
  const path = view === "drivers" ? "drivers" : view === "lifecycle" ? "lifecycle" : "stockouts";
  const { data, error, loading } = useApi<Record<string, unknown>>(path, filters, view !== "procurement");
  const forecast = useApi<ForecastData>("forecast", filters, view === "procurement");
  const [onHand, setOnHand] = useState("");
  const [inbound, setInbound] = useState("");
  const [lead, setLead] = useState("3");
  if (view === "procurement") {
    const monthly = forecast.data?.monthly || [];
    const leadMonths = Math.max(1, Math.min(19, Number(lead) || 1));
    const highCase = monthly[leadMonths - 1]?.cumulative_p90 || 0;
    const ready = onHand !== "" && inbound !== "" && Number(onHand) >= 0 && Number(inbound) >= 0 && Number.isFinite(Number(onHand)) && Number.isFinite(Number(inbound)) && !!monthly.length;
    const suggestion = ready ? Math.max(0, Math.ceil(highCase - Number(onHand) - Number(inbound))) : null;
    return <Status loading={forecast.loading} error={forecast.error}>{forecast.data?.message && <div className="notice">{forecast.data.message}</div>}<div className="content-grid"><section className="panel worksheet"><div className="eyebrow">P90 PLANNING WORKSHEET</div><h3>Make demand actionable.</h3><p>{manifest.data?.status === "complete" ? "The cumulative P90 uses a correlated portfolio scenario. Enter your inventory position and inbound supply to estimate coverage over the selected lead time." : "Enter your inventory position to compare against provisional high-case demand over the selected lead time."}</p><label>On-hand units<input type="number" min="0" value={onHand} onChange={(event) => setOnHand(event.target.value)} placeholder="Enter current stock" /></label><label>Confirmed inbound units<input type="number" min="0" value={inbound} onChange={(event) => setInbound(event.target.value)} placeholder="Enter inbound supply" /></label><label>Lead time in months<input type="number" min="1" max="19" value={lead} onChange={(event) => setLead(event.target.value)} /></label></section><section className="panel worksheet-result"><div className="eyebrow">PLANNING EXPOSURE</div><span>{manifest.data?.status === "complete" ? "Cumulative P90 demand" : "Provisional high-case demand"}</span><strong>{format(highCase)}</strong><small>units over the next {leadMonths} month{leadMonths === 1 ? "" : "s"}</small><div className="result-divider" /><span>Indicative quantity to cover</span><strong>{suggestion == null ? "—" : format(suggestion)}</strong><small>{ready ? "High-case demand less on-hand and confirmed inbound units" : "Enter inventory inputs to calculate"}</small></section></div></Status>;
  }
  return <Status loading={loading} error={error}>{data && (view === "drivers" ? <section className="panel"><div className="eyebrow">SIGNAL LAB</div><h3>Driver relationships</h3><p className="muted">{String(data.message || "Lag stability and the ICE / EV transition analysis are available from the model run.")}</p></section> : view === "lifecycle" ? <section className="panel"><div className="panel-top"><div><div className="eyebrow">PRODUCT JOURNEYS</div><h3>Upcoming launches and exits</h3></div><Pill>{format((data.rows as unknown[] | undefined)?.length)} shown</Pill></div><div className="table-wrap"><table><thead><tr><th>SKU</th><th>Family</th><th>Status</th><th>Launch</th><th>EOL</th><th>Replaces</th></tr></thead><tbody>{((data.rows as Record<string, string | null>[] | undefined) || []).map((r, index) => <tr key={index}><td className="mono">{r.SKU_ID}</td><td>{r.Product_Family}</td><td><Pill tone="blue">{r.Lifecycle_Status}</Pill></td><td>{r.Launch_Date || "—"}</td><td>{r.EOL_Date || "—"}</td><td className="mono">{r.Replaces_SKU || "—"}</td></tr>)}</tbody></table></div></section> : <><div className="stat-grid three"><Metric label="Recorded stockout rows" value={format(Number(data.count))} detail="known supply-constrained months" icon={Truck} /><Metric label="Requested units" value={format(Number(data.requested_units))} detail="customer demand in recorded rows" icon={Boxes} /><Metric label="Lost units" value={format(Number(data.lost_units))} detail="from the supply ledger" icon={ArrowDownRight} /></div><section className="panel"><div className="panel-top"><div><div className="eyebrow">SUPPLY CONSTRAINTS</div><h3>Recorded stockout ledger</h3></div></div><div className="table-wrap"><table><thead><tr><th>Month</th><th>SKU</th><th>Region</th><th className="num">Requested</th><th className="num">Shipped</th><th className="num">Lost</th><th>Reason</th></tr></thead><tbody>{((data.rows as Record<string, string | number>[] | undefined) || []).map((r, index) => <tr key={index}><td>{r.Date}</td><td className="mono">{r.SKU_ID}</td><td>{r.Region}</td><td className="num">{format(Number(r.Requested_Units))}</td><td className="num">{format(Number(r.Shipped_Units))}</td><td className="num">{format(Number(r.Lost_Units))}</td><td>{r.Reason}</td></tr>)}</tbody></table></div></section></>)}</Status>;
}

export default function Dashboard() {
  const { view, setView, filters, setFilter, reset } = useDashboard();
  const options = useApi<FilterOptions>("filters", { family: filters.family, region: filters.region });
  const manifest = useApi<{ run_id: string; status: string; history_through: string; validation: { rows: number } }>("manifest");
  const current = nav.find((item) => item.id === view)!;
  const selectedCount = Object.values(filters).filter(Boolean).length;
  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><div className="brand-mark"><span /><span /><span /></div><div><strong>StockLens</strong><small>PLANNING CONTROL TOWER</small></div></div><div className="workspace-label">WORKSPACE <ChevronRight size={13} /></div><nav aria-label="Main navigation">{nav.map((item, index) => { const Icon = item.icon; const showGroup = index === 0 || nav[index - 1].group !== item.group; return <div key={item.id}>{showGroup && <div className="nav-group">{item.group}</div>}<button aria-label={item.label} className={`nav-item ${view === item.id ? "active" : ""}`} onClick={() => setView(item.id)}><Icon size={18} strokeWidth={1.9} /><span>{item.label}</span>{view === item.id && <span className="nav-active-dot" />}</button></div>; })}</nav><div className="sidebar-bottom"><div className="system-card"><div className="system-icon"><Activity size={18} /></div><strong>Source-linked decisions</strong><p>Every chart traces back to a validated pipeline run.</p><div className="system-status"><i /> {manifest.data?.status === "complete" ? "FULL RUN READY" : "BASELINE RUN READY"}</div></div><div className="sidebar-foot"><CircleHelp size={16} /> StockLens v0.1</div></div></aside>
    <main className="main"><header className="topbar"><div className="crumb">Workspace <ChevronRight size={14} /> <strong>{current.label}</strong></div><div className="top-actions"><div className="run-chip"><span className="live-dot" /> {manifest.data ? `Run ${manifest.data.run_id.slice(0, 8)}` : "Connecting"}</div><div className="avatar">SL</div></div></header><div className="page-content"><div className="page-intro"><div><div className="eyebrow">STOCKLENS / {current.group}</div><h1>{current.label}</h1><p>{view === "overview" ? "A clear, connected view of demand from history into the planning horizon." : view === "health" ? "See what changed in the source data and where uncertainty remains." : view === "demand" ? "Explore patterns and customer rhythms behind the numbers." : view === "anomalies" ? "Investigate unusual points and the decisions attached to them." : view === "forecast" ? "Plan with a forecast, an uncertainty range, and visible accuracy." : "Focused tools for the next planning decision."}</p></div><div className="period-chip"><CalendarDays size={16} /> HISTORY → MAY 2028</div></div>
      <div className="filter-panel"><div className="filter-head"><div><SlidersIcon /> <strong>Focus your view</strong><span>{selectedCount ? `${selectedCount} active filters` : "All products and regions"}</span></div><button className="reset-button" onClick={reset}><RotateCcw size={14} /> Reset</button></div><div className="filter-grid"><FilterSelect label="Product family" value={filters.family} options={options.data?.families || []} onChange={(value) => setFilter("family", value)} /><FilterSelect label="SKU" value={filters.sku} options={(options.data?.skus || []).map((item) => item.SKU_ID)} onChange={(value) => setFilter("sku", value)} /><FilterSelect label="Region" value={filters.region} options={options.data?.regions || []} onChange={(value) => setFilter("region", value)} /><FilterSelect label="Channel" value={filters.channel} options={options.data?.channels || []} onChange={(value) => setFilter("channel", value)} /><FilterSelect label="Customer" value={filters.customer} options={options.data?.customers || []} onChange={(value) => setFilter("customer", value)} /></div></div>
      {view === "overview" ? <OverviewView filters={filters} /> : view === "health" ? <HealthView /> : view === "demand" ? <DemandView filters={filters} /> : view === "anomalies" ? <AnomalyView filters={filters} /> : view === "forecast" ? <ForecastView filters={filters} /> : view === "drivers" ? <DriversView filters={filters} /> : <AuxiliaryView view={view} filters={filters} />}
      {view === "forecast" && <AccuracyBreakdowns filters={filters} />}
      {view === "forecast" && <RangeCoverage filters={filters} />}
      {view === "forecast" && <ForecastExport filters={filters} />}
      {view === "stockouts" && <StockoutInferred filters={filters} />}
      {view === "anomalies" && <AnomalyTrend filters={filters} />}
      <footer className="page-footer"><span>StockLens · Demand forecasting & planning</span><span>Data through {manifest.data?.history_through || "2026-10"} · Forecast Nov 2026–May 2028</span></footer>
    </div></main>
  </div>;
}

function SlidersIcon() { return <span className="filter-icon"><Search size={15} /></span>; }
function FilterSelect({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) {
  const allLabel = label === "SKU" ? "All SKUs" : label === "Product family" ? "All product families" : `All ${label.toLowerCase()}s`;
  return <label className="filter-select"><span>{label}</span><div><select aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}><option value="">{allLabel}</option>{options.map((option) => <option value={option} key={option}>{option}</option>)}</select><ChevronRight size={14} /></div></label>;
}
