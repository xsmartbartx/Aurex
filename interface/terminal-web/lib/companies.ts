import type { CompanyFigure, CompanyRow } from "./types";

const PLAIN_UNITS = new Set(["percent", "ratio", "USD", "USD/shares"]);

/** The rows with amounts in another currency blanked out, for sorting and shading: 1 CNY is not 1 USD. */
export function comparable(rows: CompanyRow[]): CompanyRow[] {
  return rows.map((row) => ({
    ...row,
    values: Object.fromEntries(
      Object.entries(row.values).map(([key, figure]) => [key, figure && PLAIN_UNITS.has(figure.unit) ? figure : null])),
  }));
}

/** Demonstration companies are invented, so they never mix with real ones unless the reader asks for them. */
export function visibleCompanies(rows: CompanyRow[], demonstration: boolean): CompanyRow[] {
  const real = rows.filter((row) => !row.demonstration);
  return demonstration || real.length === 0 ? rows : real;
}

/** The four largest by revenue, until the reader chooses. */
export function defaultCompanies(rows: CompanyRow[]): string[] {
  const revenue = (row: CompanyRow) => row.values.revenue?.value ?? 0;
  return [...rows].sort((a, b) => revenue(b) - revenue(a)).slice(0, 4).map((row) => row.id);
}

/** Unit of a figure's change: points for a percentage, the multiple itself for a ratio, growth for an amount. */
export function changeSuffix(unit: CompanyFigure["unit"]): string {
  return unit === "percent" ? " pp" : unit === "ratio" ? "x" : "%";
}
