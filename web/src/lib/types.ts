/** Answers of the server that more than one screen shows. */
export interface Account { id: string; bank: string; number: string; holder: string; currency: string; active: boolean }
export interface Payer { id: string; external_id: string; name: string; phone: string }
export interface BankRow { id: string; account_id: string; date: string; description: string; reference: string; credit: number; free: number }
/** One approved record in a list. */
export interface FoundRecord { document_id: string; number: number; batch: string; template: string | null; external_ref: string;
                               approved_at: string; values: { label: string; value: string }[];
                               /** Where the paper's own text has the word, when none of its values does. */
                               found?: { page: number; before: string; word: string; after: string } | null }
/** The file of one person. */
export interface Subject { id: string; name: string; documents: number; types: string[]; numbers: { label: string; value: string }[] }
export interface PaymentRow { id: string; number: number; amount: number; currency: string; paid_on: string; reference: string;
                              status: import("./db").Claim["status"] }
export interface Filing { state: "waiting" | "filed" | "none"; subject: { id: string; name: string } | null; name?: string;
                          found?: { id: string; name: string; by: string }[];
                          /** For a transfer receipt: its payment, or {} when none has its number. */
                          payment?: PaymentRow | Record<string, never> | null }
