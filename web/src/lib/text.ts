const plural = new Intl.PluralRules("ar");

/** "عنصر واحد"، "عنصران"، "5 عناصر"، "12 عنصراً" */
export function countItems(n: number): string {
  switch (plural.select(n)) {
    case "one": return "عنصر واحد";
    case "two": return "عنصران";
    case "few": return `${n} عناصر`;
    case "many": return `${n} عنصراً`;
    default: return `${n} عنصر`;
  }
}

const day = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { day: "numeric", month: "long", year: "numeric" });
const time = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { hour: "numeric", minute: "2-digit" });
/** "20 ديسمبر 2026، 9:41 ص" in the device's own zone. */
export const dateTime = (value: string | number) => `${day.format(new Date(value))}، ${time.format(new Date(value))}`;
