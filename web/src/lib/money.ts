const DIGITS = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹";
export const latinDigits = (text: string) => text.replace(/[٠-٩۰-۹]/g, (d) => String(DIGITS.indexOf(d) % 10));

const NAMES: Record<string, string> = { SDG: "ج.س", USD: "دولار", SAR: "ر.س", AED: "د.إ", EGP: "ج.م" };
export const currencyName = (code: string) => NAMES[code] ?? code;

/** Smallest unit to "77,000.50". Whole numbers in, no rounding anywhere (I7). */
export function money(minor: number): string {
  const sign = minor < 0 ? "-" : "";
  const [whole, part] = [Math.trunc(Math.abs(minor) / 100), Math.abs(minor) % 100];
  return `${sign}${whole.toLocaleString("en-US")}.${String(part).padStart(2, "0")}`;
}

/** What a person types to the smallest unit. null when it is not an amount. */
export function parseMoney(text: string): number | null {
  const plain = latinDigits(text).replace(/[\s,٬،]/g, "").replace("٫", ".");
  const found = /^(\d{1,13})(?:\.(\d{1,2}))?$/.exec(plain);
  if (!found) return null;
  const minor = Number(found[1]) * 100 + Number((found[2] ?? "").padEnd(2, "0"));
  return minor > 0 && Number.isSafeInteger(minor) ? minor : null;
}

/** Today in the device's own zone, as the server writes dates. */
export function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}
