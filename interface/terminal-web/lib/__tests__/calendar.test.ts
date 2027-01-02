import { describe, expect, it } from "vitest";
import {
  auctionLine, auctionsIn, byDay, dayIn, dayTitle, describeReminder, distance, fmtOffering, isFollowed, periodOf, timeIn,
} from "../calendar";
import type { Auction, AuctionPoint, CalendarItem } from "../types";

const at = (scheduled_at: string) => ({ id: scheduled_at, scheduled_at }) as CalendarItem;

describe("calendar", () => {
  it("puts an event on the reader's own day and time", () => {
    const decision = "2027-01-27T19:00:00+00:00"; // 2 p.m. in Washington
    expect(dayIn(decision, "America/New_York")).toBe("2027-01-27");
    expect(timeIn(decision, "America/New_York")).toBe("14:00");
    expect(timeIn(decision, "Europe/Warsaw")).toBe("20:00");
    expect(dayIn(decision, "Asia/Tokyo")).toBe("2027-01-28");
    expect(timeIn("2027-01-27T00:00:00Z", "UTC")).toBe("00:00");
  });

  it("groups events by day in their order", () => {
    const days = byDay([at("2027-01-13T13:30:00Z"), at("2027-01-13T23:30:00Z"), at("2027-01-15T13:30:00Z")], "Europe/Warsaw");
    expect(days.map((d) => [d.day, d.items.length])).toEqual([["2027-01-13", 1], ["2027-01-14", 1], ["2027-01-15", 1]]);
  });

  it("names days", () => {
    expect(dayTitle("2027-01-13", "2027-01-02")).toBe("Wednesday 13 January");
    expect(dayTitle("2028-02-03", "2027-01-02")).toBe("Thursday 3 February 2028");
    expect(["2027-01-02", "2027-01-03", "2027-01-13", "2027-01-01", "2026-12-30"].map((d) => distance(d, "2027-01-02")))
      .toEqual(["today", "tomorrow", "in 11 days", "yesterday", "3 days ago"]);
  });

  it("names the period of a stored value", () => {
    expect(periodOf("2026-11-01", "M")).toBe("Nov 2026");
    expect(periodOf("2026-07-01", "Q")).toBe("Q3 2026");
    expect(periodOf("2026-12-31", "D")).toBe("31 Dec 2026");
  });

  it("formats sizes and filters results", () => {
    expect([fmtOffering(42e9), fmtOffering(24.5e9), fmtOffering(null)]).toEqual(["$42B", "$24.5B", "—"]);
    const results = [{ group: "note" }, { group: "bill" }, { group: "tips" }, { group: "cmb" }] as Auction[];
    expect(auctionsIn(results, "bills").map((r) => r.group)).toEqual(["bill", "cmb"]);
    expect(auctionsIn(results, "all")).toHaveLength(4);
  });

  it("draws one value a day and leaves out unknown ones", () => {
    const point = (t: string, indirect: number | null) => ({ t, indirect, rate: 4, bid_to_cover: 2.5 }) as AuctionPoint;
    const points = [point("2026-10-01", 60), point("2026-11-01", null), point("2026-12-01", 62), point("2026-12-01", 64)];
    expect(auctionLine(points, "indirect")).toEqual([{ t: "2026-10-01", v: 60 }, { t: "2026-12-01", v: 64 }]);
  });

  it("describes a reminder", () => {
    const topic = { key: "us-cpi", name: "U.S. consumer prices (CPI)", next: null };
    expect([15, 60, 1440, 90, 120, 2880].map((threshold) => describeReminder({ topic, threshold }).split(", ").at(-1)))
      .toEqual(["15 minutes before", "1 hour before", "1 day before", "90 minutes before", "2 hours before", "2 days before"]);
  });

  it("knows which events a reminder covers", () => {
    const event = (topic: string, major: boolean, region: "US" | "EA") => ({ topic, meta: { major, region } });
    const rule = (key: string, active = true) => ({ active, topic: { key, name: key, next: null } });
    const cpi = event("us-cpi", true, "US");
    expect(isFollowed(cpi, [rule("us-cpi")])).toBe(true);
    expect(isFollowed(cpi, [rule("us-cpi", false)])).toBe(false);
    expect(isFollowed(cpi, [rule("major:US")])).toBe(true);
    expect(isFollowed(cpi, [rule("major:EA"), rule("fomc")])).toBe(false);
    expect(isFollowed(event("us-ppi", false, "US"), [rule("major")])).toBe(false);
  });
});
