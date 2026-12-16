import type { HTMLAttributes } from "react";

/*
 * The NEXORA top bar and footer, shared with onenexora.com: public/nexora-chrome/ is a copy of
 * the vendored chrome that the NEXORA repository builds (npm run vendor -w @nexora/chrome; see
 * its README). Do not edit those files; copy a new build over them.
 *
 * The elements render their own content in the browser, so React owns only the empty element:
 * `dangerouslySetInnerHTML` keeps React from hydrating (and removing) what the element renders.
 */

type ChromeElementProps = HTMLAttributes<HTMLElement> &
  Record<`${string}-${string}` | "product" | "sections" | "theme", string | undefined>;

declare module "react" {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace JSX {
    interface IntrinsicElements {
      "nexora-bar": Partial<ChromeElementProps>;
      "nexora-footer": Partial<ChromeElementProps>;
    }
  }
}

const EMPTY = { __html: "" };

// AUREX is dark only (for now): theme="dark" keeps the chrome dark whatever theme a visitor chose
// on another NEXORA site and hides its theme switch; no theme script runs.
const FALLBACK = "dark";

/** In <head>: the chrome's CSS and elements. */
export function NexoraHead() {
  return (
    <>
      <link rel="stylesheet" href="/nexora-chrome/nexora-chrome.css" />
      <script src="/nexora-chrome/nexora-chrome.js" defer />
    </>
  );
}

const SECTIONS = JSON.stringify([
  { label: "Modules", href: "/#modules" },
  { label: "Evidence-first AI", href: "/#evidence" },
  { label: "Deployment", href: "/#deploy" },
  { label: "Pricing", href: "/pricing" },
  { label: "API", href: "/api/v1/docs" },
]);

/** The NEXORA bar with AUREX's own nav under it: the marketing pages. */
export function ProductBar() {
  return (
    <nexora-bar
      product="AUREX"
      product-href="/"
      sections={SECTIONS}
      open-label="Open AUREX"
      open-href="/app"
      theme-fallback={FALLBACK}
      theme="dark"
      dangerouslySetInnerHTML={EMPTY}
      suppressHydrationWarning
    />
  );
}

export function NexoraFooter() {
  return <nexora-footer theme-fallback={FALLBACK} theme="dark" dangerouslySetInnerHTML={EMPTY} suppressHydrationWarning />;
}
