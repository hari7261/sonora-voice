import * as React from "react";
import { redirect } from "next/navigation";
import { currentUser } from "@/lib/server/credentials";
import { NotificationsPanel } from "@/components/notifications-panel";

export const dynamic = "force-dynamic";
export const metadata = { title: "Notifications" };

export default async function NotificationsPage() {
  const user = await currentUser();
  if (!user) redirect("/login");

  return (
    <React.Suspense fallback={null}>
      <NotificationsPanel />
    </React.Suspense>
  );
}
