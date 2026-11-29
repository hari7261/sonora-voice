import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";
import { UsagePanel } from "@/components/usage-panel";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const metadata = { title: "Usage & Credits" };

export default async function UsagePage() {
  const user = await currentUser();
  if (!user) redirect("/login");
  return <UsagePanel />;
}
