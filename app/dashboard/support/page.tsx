import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";
import { SupportPanel } from "@/components/support";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const metadata = { title: "Support Center" };

export default async function SupportPage() {
  if (!(await currentUser())) redirect("/login");
  return <SupportPanel />;
}
