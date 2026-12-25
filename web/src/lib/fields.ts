/** The same checks as server/documents/fields.py, for work without a network. The server's answer is the one that counts. */
import type { DocField } from "./db";
import { latinDigits } from "./money";

export interface Rules { required?: boolean; min?: string; max?: string; digits?: number; options?: string[]; sum_of?: string }
export interface TemplateField { key: string; label: string; words: string[]; type: DocField["type"]; rules: Rules }
export interface Item { name: string; qty: string; price: string; total: string }

const plain = (text: string) => latinDigits(text).replace(/٫/g, ".").replace(/[٬, ]/g, "");
const isNumber = (text: string) => /^-?\d{1,14}(\.\d{1,6})?$/.test(plain(text));

/** Exact decimals: 0.1 + 0.2 must equal 0.3 in an invoice. */
const PLACES = 6;
function exact(text: string): bigint | null {
  if (!isNumber(text)) return null;
  const [whole, part = ""] = plain(text).replace("-", "").split(".");
  const value = BigInt(whole! + part.padEnd(PLACES, "0"));
  return plain(text).startsWith("-") ? -value : value;
}

export function itemsOf(value: string): Item[] | null {
  if (!value) return [];
  try {
    const rows = JSON.parse(value) as Item[];
    return Array.isArray(rows) ? rows : null;
  } catch {
    return null;
  }
}

const lineBroken = (r: Item) => {
  const [qty, price, total] = [exact(r.qty), exact(r.price), exact(r.total)];
  return !r.name.trim() || total === null || (qty !== null && price !== null && qty * price !== total * 10n ** BigInt(PLACES));
};

function realDate(text: string): boolean {
  const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(latinDigits(text).trim());
  if (!found) return false;
  const day = new Date(`${found[0]}T00:00:00Z`);
  return !Number.isNaN(day.getTime()) && day.toISOString().slice(0, 10) === found[0];
}

export function broken(type: DocField["type"], rules: Rules, value: string): boolean {
  if (!value) return Boolean(rules.required);
  if (type === "number") {
    const found = exact(value);
    if (found === null || (rules.min !== undefined && found < exact(rules.min)!)
        || (rules.max !== undefined && found > exact(rules.max)!)) return true;
  }
  if (type === "date" && !realDate(value)) return true;
  if (type === "choice" && !rules.options?.includes(value)) return true;
  if (type === "items") return itemsOf(value)?.some(lineBroken) ?? true;
  return rules.digits !== undefined && !new RegExp(`^\\d{${rules.digits}}$`).test(latinDigits(value));
}

/** What the rules say about each value. */
export function flagsFor(fields: TemplateField[], values: Record<string, string>): Record<string, "rule" | "sum"> {
  const found: Record<string, "rule" | "sum"> = {};
  for (const f of fields) {
    if (broken(f.type, f.rules, values[f.key] ?? "")) found[f.key] = "rule";
    else if (f.rules.sum_of) {
      const totals = (itemsOf(values[f.rules.sum_of] ?? "") ?? []).map((r) => exact(r.total));
      if (!totals.length || totals.includes(null)
          || totals.reduce<bigint>((sum, t) => sum + t!, 0n) !== exact(values[f.key] ?? "")) found[f.key] = "sum";
    }
  }
  return found;
}
