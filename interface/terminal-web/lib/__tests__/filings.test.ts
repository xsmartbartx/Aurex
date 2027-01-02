import { describe, expect, it } from "vitest";
import { countOf, describeFilingAlert, filingText, stakeChange, stakeText } from "../filings";

describe("filings", () => {
  const rows: { filings: number; topics: Record<string, number> }[] = [{ filings: 5, topics: { results: 2, warnings: 1 } }, { filings: 3, topics: { results: 1 } }];

  it("counts all filings or those about one topic", () => {
    expect(countOf(rows, null)).toBe(8);
    expect(countOf(rows, "results")).toBe(3);
    expect(countOf(rows, "warnings")).toBe(1);
    expect(countOf(rows, "deals")).toBe(0);
  });

  it("names the owner only when the form states one", () => {
    expect(filingText({ what: "Stake above 5%", holder: "Harbor", percent: 7.4801 })).toBe("Harbor: 7.48% of the shares");
    expect(filingText({ what: "Stake above 5%", holder: "", percent: null })).toBe("Stake above 5%");
  });

  it("writes stakes and their change without noise", () => {
    expect(stakeText(5)).toBe("5%");
    expect(stakeText(19.9)).toBe("19.9%");
    expect(stakeChange({ percent: 7.62, previous_percent: 7.51 })).toBe(0.11);
    expect(stakeChange({ percent: 7.62, previous_percent: null })).toBeNull();
  });

  it("describes an alert", () => {
    const topic = { key: "warnings", name: "Warning signs" };
    expect(describeFilingAlert({ company: null, topic })).toBe("Any company: warning signs");
    expect(describeFilingAlert({ company: { id: "1", name: "Tesla, Inc.", ticker: "TSLA" }, topic })).toBe("TSLA: warning signs");
  });
});
