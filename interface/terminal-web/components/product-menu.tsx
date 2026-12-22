import { LayoutGrid } from "lucide-react";
import { NEXORA_LINKS, NEXORA_PRODUCTS } from "@/lib/nexora";
import { cx } from "./ui";

const ITEM = "block rounded px-2.5 py-1.5 hover:bg-hover";

/**
 * Moving between NEXORA products from the terminal header. A native popover: the browser closes it
 * on Escape or a click outside, returns focus to the button and reports its state to screen readers.
 */
export function ProductMenu() {
  return (
    <>
      <button
        type="button"
        popoverTarget="nexora-products"
        title="NEXORA products"
        aria-label="NEXORA products"
        className="grid h-7 w-7 place-items-center rounded text-dim hover:bg-hover hover:text-fg"
      >
        <LayoutGrid size={15} />
      </button>
      <nav
        id="nexora-products"
        popover="auto"
        aria-label="NEXORA products"
        className={cx(
          "fixed inset-auto top-11 right-2 m-0 max-h-[calc(100dvh-52px)] w-72 max-w-[calc(100vw-16px)] overflow-auto",
          "rounded-md border border-line-strong bg-panel p-1.5 text-fg shadow-xl shadow-black/50",
        )}
      >
        <ul>
          {NEXORA_PRODUCTS.map((product) => {
            const current = product.name === "AUREX";
            return (
              <li key={product.name}>
                <a href={product.href} aria-current={current ? "true" : undefined} className={cx(ITEM, current && "bg-raised")}>
                  <span className={cx("block text-[12.5px] font-medium", current && "text-gold")}>{product.name}</span>
                  <span className="block text-[11px] text-dim">{product.about}</span>
                </a>
              </li>
            );
          })}
        </ul>
        <ul className="mt-1.5 border-t border-line pt-1.5">
          {NEXORA_LINKS.map((link) => (
            <li key={link.name}>
              <a href={link.href} className={cx(ITEM, "text-[12.5px] text-dim hover:text-fg")}>{link.name}</a>
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}
