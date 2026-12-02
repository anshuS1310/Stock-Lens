export type Filters = {
  family: string;
  sku: string;
  region: string;
  channel: string;
  customer: string;
};

export type TimePoint = {
  Date: string;
  demand_units?: number | null;
  shipped_units?: number | null;
  revenue_usd?: number | null;
  submission_units?: number | null;
  expected_units?: number | null;
  p10?: number | null;
  p50?: number | null;
  p90?: number | null;
  cumulative_p90?: number | null;
};

export type Headline = {
  submission_units: number;
  expected_units: number;
  forecast_revenue_usd: number;
  previous_19_month_units: number;
  change_pct: number | null;
  forecast_rows: number;
};

export type Overview = {
  headline: Headline;
  history_measure: string;
  history: TimePoint[];
  forecast: TimePoint[];
  mix: Record<string, Record<string, string | number>[]>;
  message: string | null;
};

export type FilterOptions = {
  families: string[];
  skus: { SKU_ID: string; SKU_Description: string; Product_Family: string }[];
  regions: string[];
  channels: string[];
  customers: string[];
};
