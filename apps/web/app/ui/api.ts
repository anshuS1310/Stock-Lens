import type { Filters } from "./types";

const base = process.env.NEXT_PUBLIC_STOCKLENS_API_URL || "http://127.0.0.1:8000";

export function exportUrl(filters: Partial<Filters> = {}) {
  const suffix = query(filters);
  return `${base}/api/export/forecast${suffix ? `?${suffix}` : ""}`;
}

export function query(filters: Partial<Filters> = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  return params.toString();
}

export async function getApi<T>(path: string, filters: Partial<Filters> = {}): Promise<T> {
  const suffix = query(filters);
  const response = await fetch(`${base}/api/${path}${suffix ? `?${suffix}` : ""}`, { cache: "no-store" });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try { detail = (await response.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return (await response.json()) as T;
}
