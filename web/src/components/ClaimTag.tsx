import type { Claim } from "@/lib/db";
import { claimStatus, reasons } from "@/lib/labels";
import { StatusTag } from "./ui";

export function ClaimTag({ claim }: { claim: Claim }) {
  const [tone, text] = claimStatus[claim.status];
  return <StatusTag tone={tone}>{claim.status === "needs_review" ? reasons[claim.reason]?.[0] ?? text : text}</StatusTag>;
}
