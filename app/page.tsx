import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const user = await currentUser();
  if (user) {
    redirect("/dashboard");
  }
  redirect("/login");
}
