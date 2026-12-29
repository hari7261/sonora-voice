import type { Metadata } from "next";
import { AdminSetup } from "@/components/admin-auth";

export const metadata: Metadata = { title: "Super Admin • MFA Enrollment" };

export default function AdminSetupPage() {
  return <AdminSetup />;
}
