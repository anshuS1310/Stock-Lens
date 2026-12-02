"use client";

import { create } from "zustand";
import type { Filters } from "./types";

export type View = "overview" | "health" | "demand" | "anomalies" | "forecast" |
  "drivers" | "lifecycle" | "stockouts" | "procurement";

type State = {
  view: View;
  filters: Filters;
  setView: (view: View) => void;
  setFilter: (key: keyof Filters, value: string) => void;
  reset: () => void;
};

const empty: Filters = { family: "", sku: "", region: "", channel: "", customer: "" };

export const useDashboard = create<State>((set) => ({
  view: "overview",
  filters: empty,
  setView: (view) => set({ view }),
  setFilter: (key, value) => set((state) => ({
    filters: {
      ...state.filters,
      [key]: value,
      ...(key === "family" ? { sku: "" } : {}),
      ...(key === "region" ? { customer: "" } : {}),
    },
  })),
  reset: () => set({ filters: empty }),
}));
