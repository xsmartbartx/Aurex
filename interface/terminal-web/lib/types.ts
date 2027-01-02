// Shapes returned by the API. Kept close to the wire format; optional fields are optional there too.

export type Provenance = {
  dataset: string;
  dataset_name: string;
  provider: string;
  license_class: string;
  attribution: string;
  terms_url: string;
  freshness_class: string;
  delay_minutes: number;
  status: string;
  last_success_at: string | null;
  latest_ref_time: string | null;
  export_allowed: boolean;
};

export type Instrument = {
  id: string;
  symbol: string;
  name: string;
  type: string;
  currency: string | null;
  venue: string | null;
  status: string;
  entity_id: string | null;
  dataset: string;
  license_class: string;
  has_prices: boolean;
};

export type Quote = {
  instrument_id: string;
  series_id: string;
  series_code: string;
  unit: string;
  currency: string | null;
  last: number | null;
  previous: number | null;
  change: number | null;
  change_pct: number | null;
  ref_time: string | null;
  freshness_class: string;
  status: string;
  license_class: string;
};

export type Series = {
  id: string;
  code: string;
  name: string;
  kind: string;
  unit: string;
  currency: string | null;
  frequency: string;
  has_ohlc: boolean;
  instrument_id: string | null;
  latest_ref_time: string | null;
  latest_value: number | null;
};

export type Point = {
  t: string;
  v: number;
  o: number | null;
  h: number | null;
  l: number | null;
  vol: number | null;
  q: string;
  known_at: string | null;
  version: number;
};

export type Indicator = { kind: string; window: number; lines: Record<string, (number | null)[]> };

export type ChartData = {
  series: Series;
  provenance: Provenance;
  as_of: string | null;
  interval: string;
  range: string;
  points: Point[];
  indicators: Indicator[];
  summary: {
    observations?: number;
    start?: string | null;
    end?: string | null;
    first?: number | null;
    last?: number | null;
    total_return?: number | null;
    cagr?: number | null;
    volatility?: number | null;
    sharpe?: number | null;
    max_drawdown?: number | null;
    high?: number | null;
    low?: number | null;
    engine_version: string;
  };
  quality: { suspect: number; demonstration: number };
};

export type Entity = {
  id: string;
  key: string;
  kind: string;
  name: string;
  ticker: string | null;
  cik: string | null;
  country: string | null;
  sector: string | null;
  industry: string | null;
  tracked: boolean;
  facts_synced_at: string | null;
};

export type InstrumentDetail = {
  instrument: Instrument;
  series: Series[];
  quote: Quote | null;
  entity: Entity | null;
  price_data: "available" | "not_licensed";
  price_data_note: string | null;
};

export type SearchHit = { instrument: Instrument; quote: Quote | null };

export type WatchlistItem = {
  id: string;
  instrument: Instrument;
  quote: Quote | null;
  pinned: boolean;
  position: number;
  note: string;
};

export type Watchlist = { id: string; name: string; shared: boolean; owner: boolean; items: WatchlistItem[] };

export type Me = {
  user: { id: string; email: string; display_name: string; platform_admin: boolean; mfa_enabled: boolean };
  tenant: { id: string; name: string; slug: string; plan: string; plan_name: string; status: string };
  role: string;
  entitlements: string[];
  limits: Record<string, number>;
  usage_today: Record<string, number>;
  memberships: { tenant_id: string; name: string; role: string }[];
  deployment: { mode: string; billing_enabled: boolean; ai_engine: string; ai_model: string };
};

export type License = {
  code: string;
  provider: string;
  data_class: string;
  terms_url: string;
  attribution: string;
  allow_display: boolean;
  allow_export: boolean;
  allow_api: boolean;
  allow_derived: boolean;
  allow_model_external: boolean;
  allow_model_local: boolean;
  required_delay_minutes: number;
  territories: string;
  expires_at: string | null;
  notes: string;
};

export type Dataset = {
  id: string;
  code: string;
  name: string;
  description: string;
  provider: string;
  connector: string;
  freshness_class: string;
  interval_minutes: number;
  enabled: boolean;
  status: string;
  status_detail: string;
  last_run_at: string | null;
  last_success_at: string | null;
  latest_ref_time: string | null;
  private: boolean;
  accessible: boolean;
  license: License;
  counts: Record<string, number>;
};

export type Run = {
  id: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  trigger: string;
  received: Record<string, number>;
  stored: Record<string, number>;
  quality: Record<string, number>;
  error_code: string;
  error_detail: string;
};

export type DocumentItem = {
  id: string;
  doc_type: string;
  title: string;
  url: string | null;
  published_at: string;
  entity_id: string | null;
  entity_name: string | null;
  passage_count: number;
  screening: string;
  private: boolean;
  dataset: string;
  license_class: string;
  attribution: string;
};

export type Notification = {
  id: string;
  kind: string;
  title: string;
  body: string;
  link: string;
  created_at: string;
  read: boolean;
};

export type CalendarItem = {
  id: string; kind: "policy" | "release" | "auction" | "filing" | "earnings"; title: string; scheduled_at: string;
  entity_id: string | null; dataset: string; topic: string | null;
  meta: {
    region?: "US" | "EA"; major?: boolean; period?: string; note?: string; url?: string; reopening?: boolean;
    offering?: number | null; usual_time?: boolean; security?: string;
    result?: { rate: number; rate_kind: string; bid_to_cover: number } | null;
  };
  latest: { name: string; value: number; date: string; frequency: string } | null;
};
/** What a reminder follows: one release, the auctions of one security, or every major event (without a kind). */
export type Topic = {
  key: string; name: string; kind: "policy" | "release" | "auction" | null; region: "US" | "EA" | null; major: boolean;
  next: string | null;
};
export type EventAlert = {
  id: string; kind: "event"; topic: Pick<Topic, "key" | "name" | "next">; threshold: number; active: boolean;
  last_triggered_at: string | null;
};
export type Agenda = {
  as_of: string; items: CalendarItem[]; truncated: boolean; sources: { provenance: Provenance; until: string | null }[];
};
export type Auction = {
  id: string; at: string; security: string; name: string; group: string; cusip: string; term: string; reopening: boolean;
  offering: number | null; matures: string | null; rate_kind: string; rate: number; investment_rate: number | null;
  bid_to_cover: number; bid_to_cover_usual: number | null;
  indirect: number | null; indirect_usual: number | null; direct: number | null; dealers: number | null;
};
export type AuctionResults = {
  as_of: string; engine_version: string; compared_with: number; results: Auction[];
  securities: { key: string; name: string; group: string }[]; sources: Provenance[];
};
export type AuctionPoint = {
  t: string; rate: number; bid_to_cover: number; indirect: number | null; offering: number | null; reopening: boolean;
};
export type AuctionHistory = {
  security: string; name: string; rate_kind: string; engine_version: string; points: AuctionPoint[]; sources: Provenance[];
};

export type Workspace = {
  id: string;
  name: string;
  layout: { preset: string; panels: { type: string; config: Record<string, unknown> }[] };
  is_default: boolean;
};

export type CurvePoint = { tenor: string; years: number; series: string; values: (number | null)[] };
export type Curve = {
  key: string;
  name: string;
  currency: string;
  available: boolean;
  dates: { label: string; target: string; date: string | null }[];
  points: CurvePoint[];
  spread: {
    label: string; symbol: string; unit: string; engine_version: string; latest: number | null;
    points: { t: string; v: number }[];
  };
  provenance: Provenance | null;
};
export type Curves = { date: string; as_of: string | null; curves: Curve[] };

// Small traders are empty in a report whose two sides do not add up
export type PositionPoint = { t: string; speculators: number; hedgers: number; small: number | null; open_interest: number };
export type Market = {
  key: string; name: string; group: string; size: string; symbol: string; available: boolean;
  // Empty when no report about the market was published by the chosen day
  date?: string; published?: string; net?: number; share?: number | null; long?: number; short?: number;
  open_interest?: number; change_week?: number | null; change_month?: number | null;
  range_low?: number | null; range_high?: number | null; level?: number | null; range_since?: string | null;
  suspect?: boolean; nets?: { speculators: number; hedgers: number; small: number | null };
};
export type Positioning = {
  date: string; as_of: string | null; engine_version: string; groups: { key: string; name: string }[];
  markets: Market[]; sources: Provenance[];
};
export type PositionHistory = {
  key: string; name: string; size: string; symbol: string; date: string; as_of: string | null;
  points: PositionPoint[]; sources: Provenance[];
};

export type MacroValue = {
  date: string; value: number; change: number | null; change_1y: number | null; quality: string; series: string; symbol: string;
};
export type MacroIndicator = { key: string; name: string; unit: string; frequency: string; definition: string };
export type MacroArea = { key: string; name: string; values: Record<string, MacroValue | null> };
export type Macro = {
  date: string; as_of: string | null; engine_version: string;
  indicators: MacroIndicator[]; areas: MacroArea[]; sources: Provenance[];
};
export type CompanyFigure = { value: number; unit: string; change: number | null; definition?: string };
export type CompanyMetric = { key: string; name: string; group: string; definition: string };
export type CompanyRow = {
  id: string; name: string; ticker: string | null; industry: string | null; demonstration: boolean;
  period_end: string; fiscal_year: number | null; filed_at: string; values: Record<string, CompanyFigure | null>;
};
export type CompanyComparison = {
  date: string; basis: "latest" | "annual"; engine_version: string; groups: { key: string; name: string }[];
  metrics: CompanyMetric[]; companies: CompanyRow[]; sources: Provenance[];
};
export type CompanyHistory = {
  metric: string; name: string; definition: string; date: string;
  series: { id: string; name: string; ticker: string | null; unit: string;
    points: { t: string; v: number; fiscal_year: number }[] }[];
  missing: { id: string; name: string }[]; sources: Provenance[];
};
export type MacroHistory = {
  indicator: string; name: string; unit: string; date: string; as_of: string | null;
  series: { area: string; name: string; series: string; points: { t: string; v: number }[] }[];
  missing: { area: string; name: string }[]; sources: Provenance[];
};
export type InsiderSide = {
  trades: number; people: number; value: number | null; unpriced: number; planned_share: number | null;
};
export type InsiderSummary = {
  purchases: InsiderSide; sales: InsiderSide; net_value: number | null; other: Record<string, number>; amendments: number;
};
export type InsiderCompany = {
  id: string; name: string; ticker: string | null; industry: string | null; demonstration: boolean;
  covered_since: string | null; covered: boolean;
};
export type InsiderTrade = {
  accession: string; form: string; filed_on: string; filed_at: string; url: string | null; owner_key: string;
  owner_name: string; joint_owners: number; role: string; planned: boolean | null; traded_on: string; code: string;
  kind: string; security: string; direct: boolean; acquired: boolean; lines: number; shares: number; price: number | null;
  value: number | null; shares_after: number | null; amendment: boolean; amended_later: boolean; repeated: boolean;
  company?: Pick<InsiderCompany, "id" | "name" | "ticker" | "demonstration">;
};
export type InsiderRow = InsiderCompany & InsiderSummary & { last_filed: string | null };
export type InsiderOverview = {
  date: string; since: string; days: number; engine_version: string; companies: InsiderRow[]; latest: InsiderTrade[];
  sources: Provenance[];
};
export type InsiderMonth = { month: string; loaded: boolean; purchases: number | null; sales: number | null };
export type InsiderPerson = {
  owner_key: string; name: string; role: string; last_trade: string; purchases: InsiderSide; sales: InsiderSide;
};
export type FilingCompany = InsiderCompany;
export type Filing = {
  accession: string; form: string; items: string[]; filed_on: string; filed_at: string; report_date: string | null;
  url: string | null; holder: string; percent: number | null; topics: string[]; what: string;
  company?: Pick<FilingCompany, "id" | "name" | "ticker" | "demonstration">;
};
export type FilingTopic = { key: string; name: string };
export type FilingRow = FilingCompany & {
  filings: number; topics: Record<string, number>; last_filed: string | null;
  results: { last: string | null; a_year_ago: string | null };
};
export type FilingOverview = {
  date: string; since: string; days: number; topics: FilingTopic[]; companies: FilingRow[]; filings: Filing[];
  filings_total: number; sources: Provenance[];
};
export type Owner = {
  holder: string; share_class: string; joint_holders: number; percent: number; shares: number | null;
  previous_percent: number | null; held_on: string | null; filed_on: string; form: string; url: string | null;
  accession: string; below: boolean; classes: number; stakes: number;
};
export type FilingDetail = {
  company: FilingCompany; date: string; since: string; days: number; topics: FilingTopic[]; counts: Record<string, number>;
  filings: Filing[]; filings_total: number; owners: Owner[];
  results: { last: string | null; a_year_ago: string | null; days: string[] }; sources: Provenance[];
};
export type FilingAlert = {
  id: string; kind: "filing"; topic: FilingTopic; company: { id: string; name: string; ticker: string | null } | null;
  active: boolean; last_triggered_at: string | null;
};
export type InsiderAlert = {
  id: string; kind: "insider"; condition: "insider_purchase" | "insider_sale"; threshold: number; planned: boolean;
  company: { id: string; name: string; ticker: string | null } | null; active: boolean; last_triggered_at: string | null;
};
export type InsiderDetail = {
  company: InsiderCompany; date: string; since: string; days: number; engine_version: string; summary: InsiderSummary;
  months: InsiderMonth[]; people: InsiderPerson[]; trades: InsiderTrade[]; trades_total: number; sources: Provenance[];
};
