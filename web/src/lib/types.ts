/** Answers of the server that more than one screen shows. */
export interface Account { id: string; bank: string; number: string; holder: string; currency: string; active: boolean }
export interface Payer { id: string; external_id: string; name: string; phone: string }
export interface BankRow { id: string; account_id: string; date: string; description: string; reference: string; credit: number; free: number }
