import { redirect } from "next/navigation";
import { cookies } from "next/headers";
import { adminFromSession } from "@/lib/server/admin";
import { AdminConsole } from "@/components/admin-console";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const metadata = { title: "Super Admin • Vāchaspati Control" };

export default async function SuperAdminPage() {
  const c = await cookies();
  const req = {
    cookies: { get: (name: string) => c.get(name) },
  } as Parameters<typeof adminFromSession>[0];
  const admin = await adminFromSession(req);
  if (!admin) redirect("/superadmin/login");

  return <AdminConsole role={admin.role} email={admin.email} />;
}
