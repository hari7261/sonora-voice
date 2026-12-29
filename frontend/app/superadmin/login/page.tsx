import type { Metadata } from "next";
import { AdminLogin } from "@/components/admin-auth";

export const metadata: Metadata = { title: "Super Admin • Secure Access" };

export default function AdminLoginPage() {
  return <AdminLogin />;
}
