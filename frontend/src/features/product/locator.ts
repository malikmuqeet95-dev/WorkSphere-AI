type Position = {
  page?: number;
  sheet?: string;
  row?: number;
  line?: number;
  paragraph?: number;
  table?: number;
  confidence?: number;
  ocr?: boolean;
};

export function locationLabel(locator: { start?: Position; end?: Position }) {
  const start = locator.start ?? {};
  const end = locator.end ?? start;
  const range = (name: string, a?: number, b?: number) =>
    a == null ? "" : b != null && b !== a ? name + "s " + a + "–" + b : name + " " + a;
  const scan = [start, end].find((p) => p.ocr);
  const confidence = scan?.confidence;
  const labels = [
    start.sheet && end.sheet && start.sheet !== end.sheet
      ? start.sheet + " row " + start.row + " to " + end.sheet + " row " + end.row
      : [start.sheet, range("Row", start.row, end.row)].filter(Boolean).join(" · "),
    range("Page", start.page, end.page),
    range("Line", start.line, end.line),
    range("Paragraph", start.paragraph, end.paragraph),
    range("Table", start.table, end.table),
    scan &&
      (typeof confidence === "number"
        ? "OCR " + (confidence * 100).toFixed(1) + "%"
        : "OCR"),
  ];
  return labels.filter(Boolean).join(" · ") || "Indexed passage";
}
