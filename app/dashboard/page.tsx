import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";
import { Console } from "@/components/console";

export const dynamic = "force-dynamic";
export const metadata = { title: "Voice Agents" };

export default async function DashboardPage() {
  const user = await currentUser();
  if (!user) redirect("/login");

  return <Console />;
}
