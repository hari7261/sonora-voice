import { redirect } from "next/navigation";
import { currentAdmin } from "@/lib/server-session";
import { AdminConsole } from "@/components/admin-console";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const metadata = { title: "Super Admin • Vāchaspati Control" };

export default async function SuperAdminPage() {
  const admin = await currentAdmin();
  if (!admin) redirect("/superadmin/login");

  return <AdminConsole role={admin.role} email={admin.email} />;
}
