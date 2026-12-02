"use client";

import dynamic from "next/dynamic";
import type { EChartsOption } from "echarts";

const EChart = dynamic(() => import("echarts-for-react"), { ssr: false });

export default function Chart({ option, height = 300 }: { option: EChartsOption; height?: number }) {
  return <EChart option={option} style={{ height, width: "100%" }} opts={{ renderer: "canvas" }} notMerge lazyUpdate />;
}
