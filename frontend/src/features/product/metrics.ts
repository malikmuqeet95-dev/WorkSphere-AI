type Measurement = Record<string, string | number | null>;

export function cacheSaving(rows: Measurement[]) {
  const median = (key: string) => rows.find((row) => row.cache === key)?.p50_ms;
  const miss = median("miss"),
    hit = median("hit");
  if (typeof miss !== "number" || typeof hit !== "number" || miss <= 0 || hit < 0)
    return "Unavailable";
  return ((1 - hit / miss) * 100).toFixed(1) + "%";
}
