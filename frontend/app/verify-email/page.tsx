import type { Metadata } from "next";
import { EmailVerification } from "@/components/email-verification";

export const metadata: Metadata = { title: "Verify email address" };

export default async function VerifyEmailPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const p = await searchParams;
  return <EmailVerification token={p.token} />;
}
