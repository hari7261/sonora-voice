import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";
import { KeysPanel } from "@/components/keys-panel";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const metadata = { title: "API Keys" };

export default async function KeysPage() {
  const user = await currentUser();
  if (!user) redirect("/login");
  return <KeysPanel />;
}
