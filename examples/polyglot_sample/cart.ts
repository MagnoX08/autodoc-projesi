import { InvoiceItem } from "./types";

/**
 * `BillingSummary` (interface) tanımı.
 */
export interface BillingSummary {
  total: number;
  currency: string;
}

/**
 * Asenkron `summarizeCart` işlevi (summarize cart).
 * @param items `InvoiceItem[]` tipinde items değeri.
 * @param taxRate `number` tipinde tax rate değeri.
 * @returns `Promise<BillingSummary>` dönüş değeri.
 */
export async function summarizeCart(items: InvoiceItem[], taxRate: number): Promise<BillingSummary> {
  const subtotal = items.reduce((acc, item) => acc + item.price, 0);
  return { total: subtotal * (1 + taxRate), currency: "USD" };
}
