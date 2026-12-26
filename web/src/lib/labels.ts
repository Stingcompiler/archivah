import type { Tone } from "@/components/ui";
import type { Claim, Doc, DocField, OutboxItem } from "./db";

export const roles: Record<string, string> = {
  admin: "مدير المؤسسة", finance: "موظف المالية", entry: "موظف الإدخال", reviewer: "مراجع",
};

export const claimStatus: Record<Claim["status"], [Tone, string]> = {
  submitted: ["neutral", "لم تصل بعد"],
  awaiting_statement: ["neutral", "بانتظار الكشف"],
  matched: ["ok", "مطابق للكشف"],
  needs_review: ["warn", "للمراجعة"],
  confirmed: ["ok", "معتمد"],
  rejected: ["danger", "مرفوض"],
  reversed: ["neutral", "ملغى"],
};

/** Why a claim needs a person, short for the lists and full for its own screen. */
export const reasons: Record<string, [string, string]> = {
  amount_differs: ["المبلغ مختلف", "رقم العملية موجود في الكشف بمبلغ مختلف."],
  duplicate: ["رقم مكرر", "رقم العملية نفسه في مطالبة أخرى."],
  suggestion: ["تطابق مقترح", "رقم العملية غير موجود في الكشف، لكن فيه حركة بالمبلغ نفسه وتاريخ قريب."],
  not_found: ["غير موجود", "الكشف يغطي هذا التاريخ، ولا توجد فيه حركة بهذا الرقم ولا بهذا المبلغ."],
  several_rows: ["في أكثر من حركة", "رقم العملية موجود في أكثر من حركة في الكشف."],
  already_used: ["الحركة مستعملة", "حركة هذا الرقم مخصصة لمطالبة أخرى."],
};

export const claimEvents: Record<string, string> = {
  "claim.submitted": "أُدخلت المطالبة",
  "claim.awaiting_statement": "بانتظار الكشف",
  "claim.matched": "وُجدت حركة مطابقة",
  "claim.needs_review": "تحتاج مراجعة",
  "claim.confirmed": "اعتُمدت",
  "claim.rejected": "رُفضت",
  "claim.reversed": "أُلغي اعتمادها",
};

export const statementStatus: Record<string, [Tone, string]> = {
  uploaded: ["warn", "قيد القراءة"],
  needs_columns: ["warn", "ينتظر اختيارك"],
  imported: ["ok", "مقبول"],
  voided: ["neutral", "مُبطل"],
  rejected: ["danger", "مرفوض"],
};

export const docStatus: Record<Doc["status"], [Tone, string]> = {
  local: ["neutral", "على الجهاز"],
  reading: ["neutral", "قيد القراءة"],
  needs_review: ["warn", "للمراجعة"],
  approved: ["ok", "معتمد"],
  rejected: ["danger", "مرفوض"],
};

export const flags: Record<DocField["flag"], [Tone, string]> = {
  "": ["ok", "مقروء"],
  not_read: ["neutral", "لم يُقرأ"],
  rule: ["warn", "يخالف القاعدة"],
  engines_differ: ["warn", "قراءتان مختلفتان"],
  low_score: ["warn", "قراءة ضعيفة"],
  sum: ["warn", "لا يساوي مجموع الأصناف"],
  mixed: ["warn", "طابق ترتيبه مع الورقة"],
  guess: ["warn", "مقترح، تأكد منه"],
};

/** What to say of a value with nothing against it. Where nothing was read, a person typed it or left it empty. */
export const settled = (value: string, read: string): [Tone, string] =>
  read ? flags[""] : value ? ["ok", "أُدخل يدوياً"] : ["neutral", "فارغ"];

export const fieldTypes: Record<DocField["type"], string> = {
  text: "نص", number: "رقم", date: "تاريخ", choice: "اختيار من قائمة", items: "أصناف فاتورة",
};

export const operations: Record<OutboxItem["type"], string> = {
  "note.create": "ملاحظة جديدة",
  "note.update": "تعديل ملاحظة",
  "conflict.resolve": "حل تعارض",
  "claim.create": "مطالبة جديدة",
  "document.create": "مستند جديد",
  "document.review": "مراجعة مستند",
};
