"use client";

import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "motion/react";
import {
  ActivityIcon,
  AlertCircleIcon,
  AlertTriangleIcon,
  AudioLinesIcon,
  BarChart3Icon,
  BoxIcon,
  ClipboardListIcon,
  CreditCardIcon,
  KeyRoundIcon,
  LayersIcon,
  LogOutIcon,
  PlusIcon,
  RefreshCwIcon,
  Settings2Icon,
  ShieldIcon,
  UsersIcon,
  WalletIcon,
  WorkflowIcon,
} from "lucide-react";
import { toast } from "sonner";
import { AdminTicketDetail } from "@/components/admin-ticket";
import { ThemeToggle } from "@/components/theme-toggle";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Empty,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription,
} from "@/components/ui/empty";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";

type Role = "superadmin" | "operations" | "support" | "finance" | "analyst";
type Section =
  | "overview"
  | "users"
  | "admins"
  | "accounts"
  | "agents"
  | "models"
  | "plans"
  | "rates"
  | "packages"
  | "payments"
  | "usage"
  | "api_keys"
  | "settings"
  | "incidents"
  | "tickets"
  | "announcements"
  | "health"
  | "audit"
  | "openrouter-fallbacks";

type AdminData = {
  data?: Array<Record<string, unknown>>;
  stats?: Record<string, unknown>;
  integrations?: Record<string, boolean>;
};

const icons: Record<Section, React.ElementType> = {
  overview: ActivityIcon,
  users: UsersIcon,
  admins: ShieldIcon,
  accounts: BoxIcon,
  agents: WorkflowIcon,
  models: LayersIcon,
  tickets: ClipboardListIcon,
  announcements: LayersIcon,
  health: ActivityIcon,
  "openrouter-fallbacks": WorkflowIcon,
  plans: WalletIcon,
  rates: BarChart3Icon,
  packages: CreditCardIcon,
  payments: CreditCardIcon,
  usage: ActivityIcon,
  api_keys: KeyRoundIcon,
  settings: Settings2Icon,
  incidents: AlertTriangleIcon,
  audit: ClipboardListIcon,
};

const names: Record<Section, string> = {
  overview: "Overview",
  users: "Users",
  admins: "Admin roles",
  accounts: "Workspaces",
  agents: "Agents",
  models: "Models",
  plans: "Plans",
  rates: "Credit rates",
  packages: "Credit packages",
  payments: "Payments",
  usage: "API usage",
  api_keys: "API keys",
  "openrouter-fallbacks": "Free AI fallbacks",
  settings: "Platform settings",
  incidents: "Incidents",
  tickets: "Support tickets",
  announcements: "Announcements",
  health: "Live service health",
  audit: "Audit trail",
};

const navGroups: Array<{ label: string; items: Section[] }> = [
  { label: "Monitoring", items: ["overview", "health", "incidents", "audit"] },
  {
    label: "Tenants & AI",
    items: [
      "users",
      "admins",
      "accounts",
      "agents",
      "models",
      "openrouter-fallbacks",
      "api_keys",
    ],
  },
  {
    label: "Billing & Usage",
    items: ["plans", "rates", "packages", "payments", "usage"],
  },
  { label: "Operations", items: ["tickets", "announcements", "settings"] },
];

const available: Record<Role, Section[]> = {
  superadmin: [
    "overview",
    "users",
    "admins",
    "accounts",
    "agents",
    "models",
    "openrouter-fallbacks",
    "plans",
    "rates",
    "packages",
    "payments",
    "usage",
    "api_keys",
    "settings",
    "incidents",
    "tickets",
    "announcements",
    "health",
    "audit",
  ],
  operations: [
    "overview",
    "users",
    "accounts",
    "agents",
    "models",
    "openrouter-fallbacks",
    "usage",
    "api_keys",
    "settings",
    "incidents",
    "tickets",
    "announcements",
    "health",
  ],
  support: [
    "overview",
    "users",
    "accounts",
    "agents",
    "api_keys",
    "incidents",
    "tickets",
  ],
  finance: [
    "overview",
    "accounts",
    "plans",
    "rates",
    "packages",
    "payments",
    "usage",
  ],
  analyst: [
    "overview",
    "users",
    "accounts",
    "agents",
    "models",
    "openrouter-fallbacks",
    "plans",
    "rates",
    "packages",
    "payments",
    "usage",
    "settings",
    "incidents",
    "tickets",
    "announcements",
    "health",
    "audit",
  ],
};

async function request<T>(
  url: string,
  method = "GET",
  body?: Record<string, unknown>,
): Promise<T> {
  const r = await fetch(url, {
    method,
    cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = (await r.json()) as T & { error?: string };
  if (!r.ok) throw new Error(d.error || "Request failed");
  return d;
}

function short(value: unknown) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value).slice(0, 95);
  if (typeof value === "boolean") return value ? "Enabled" : "Disabled";
  const t = String(value);
  return t.length > 96 ? t.slice(0, 93) + "…" : t;
}

function badgeStatus(k: string, val: unknown) {
  return (k === "status" || k === "active" || k === "enabled") && val !== null;
}

function EditAction({
  label,
  onCommit,
  fields,
}: {
  label: string;
  onCommit: (data: Record<string, unknown>) => Promise<void>;
  fields: {
    name: string;
    label: string;
    type?: "text" | "number" | "select" | "textarea";
    options?: string[];
    defaultValue?: string | number;
    required?: boolean;
  }[];
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const payload: Record<string, unknown> = {};
      for (const f of fields) {
        const raw = values[f.name] ?? String(f.defaultValue ?? "");
        payload[f.name] =
          f.type === "number"
            ? Number(raw)
            : raw === "true" && f.type === "select"
              ? true
              : raw === "false" && f.type === "select"
                ? false
                : raw;
      }
      await onCommit(payload);
      setOpen(false);
      setValues({});
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="xs">
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{label}</DialogTitle>
          <DialogDescription>
            Update record values. Changes are recorded in the audit trail.
          </DialogDescription>
        </DialogHeader>
        <form
          id={`edit-${label}`}
          onSubmit={save}
          className="flex flex-col gap-4"
        >
          <FieldGroup>
            {fields.map((f) => (
              <Field key={f.name}>
                <FieldLabel className="capitalize">{f.label}</FieldLabel>
                {f.type === "select" ? (
                  <Select
                    value={values[f.name] ?? String(f.defaultValue ?? "")}
                    onValueChange={(v) =>
                      setValues((p) => ({ ...p, [f.name]: v }))
                    }
                  >
                    <SelectTrigger className="w-full">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent position="popper">
                      <SelectGroup>
                        {(f.options || []).map((o) => (
                          <SelectItem key={o} value={o}>
                            {o}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                ) : f.type === "textarea" ? (
                  <Textarea
                    required={f.required}
                    value={values[f.name] ?? String(f.defaultValue ?? "")}
                    onChange={(e) =>
                      setValues((p) => ({ ...p, [f.name]: e.target.value }))
                    }
                  />
                ) : (
                  <Input
                    type={f.type === "number" ? "number" : "text"}
                    required={f.required !== false}
                    value={values[f.name] ?? String(f.defaultValue ?? "")}
                    onChange={(e) =>
                      setValues((p) => ({ ...p, [f.name]: e.target.value }))
                    }
                  />
                )}
              </Field>
            ))}
          </FieldGroup>
          {error && (
            <Alert variant="destructive">
              <AlertCircleIcon />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
        </form>
        <DialogFooter>
          <Button type="submit" form={`edit-${label}`} disabled={busy}>
            {busy && <Spinner data-icon="inline-start" />}
            {busy ? "Saving…" : "Confirm change"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const inputConfigs: Partial<
  Record<
    Section,
    {
      field: string;
      label: string;
      type?: "text" | "number" | "select" | "textarea";
      options?: string[];
    }[]
  >
> = {
  models: [
    { field: "id", label: "Model identifier" },
    { field: "name", label: "Model name" },
    {
      field: "capability",
      label: "Capability",
      type: "select",
      options: ["stt", "tts", "agent", "v2v", "multilingual"],
    },
    { field: "description", label: "Description", type: "textarea" },
  ],
  plans: [
    { field: "code", label: "Plan code" },
    { field: "name", label: "Name" },
    { field: "monthly_credits", label: "Monthly credits", type: "number" },
    { field: "daily_limit", label: "Daily limit", type: "number" },
    { field: "weekly_limit", label: "Weekly limit", type: "number" },
    { field: "monthly_limit", label: "Monthly limit", type: "number" },
    { field: "concurrency_limit", label: "Concurrent requests", type: "number" },
  ],
  packages: [
    { field: "name", label: "Package name" },
    { field: "description", label: "Description" },
    { field: "credits", label: "Credits", type: "number" },
    { field: "price_paise", label: "Price in INR paise", type: "number" },
  ],
  incidents: [
    { field: "name", label: "Incident title" },
    {
      field: "severity",
      label: "Severity",
      type: "select",
      options: ["low", "medium", "high", "critical"],
    },
    { field: "details", label: "Details", type: "textarea" },
  ],
  announcements: [
    { field: "name", label: "Title" },
    { field: "content", label: "Announcement text", type: "textarea" },
    {
      field: "audience",
      label: "Audience",
      type: "select",
      options: ["all", "developers", "billing"],
    },
  ],
  admins: [
    { field: "user_id", label: "Existing user UUID" },
    {
      field: "role",
      label: "Admin role",
      type: "select",
      options: ["superadmin", "operations", "support", "finance", "analyst"],
    },
  ],
};

function CreateRecord({
  section,
  save,
}: {
  section: Section;
  save: (d: Record<string, unknown>) => Promise<void>;
}) {
  const fields = inputConfigs[section] || [];
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState<Record<string, string>>({});
  if (fields.length === 0) return null;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of fields) {
        const v = form[f.field] ?? f.options?.[0] ?? "";
        payload[f.field] = f.type === "number" ? Number(v) : v;
      }
      await save(payload);
      setOpen(false);
      setForm({});
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const triggerLabel =
    section === "admins"
      ? "Grant admin access"
      : section === "incidents"
        ? "Open incident"
        : "Create " + names[section].toLowerCase();

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm">
          <PlusIcon data-icon="inline-start" />
          {triggerLabel}
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {section === "admins"
              ? "Grant an existing user a role"
              : "New " + names[section]}
          </DialogTitle>
          <DialogDescription>
            Creates a new persisted record in PostgreSQL.
          </DialogDescription>
        </DialogHeader>
        <form
          id="create-admin-record"
          onSubmit={submit}
          className="flex flex-col gap-4"
        >
          <FieldGroup className="grid gap-4 sm:grid-cols-2">
            {fields.map((f) => (
              <Field
                key={f.field}
                className={f.type === "textarea" ? "sm:col-span-2" : undefined}
              >
                <FieldLabel>{f.label}</FieldLabel>
                {f.type === "select" ? (
                  <Select
                    value={form[f.field] ?? f.options?.[0]}
                    onValueChange={(val) =>
                      setForm((v) => ({ ...v, [f.field]: val }))
                    }
                  >
                    <SelectTrigger className="w-full">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent position="popper">
                      <SelectGroup>
                        {f.options?.map((o) => (
                          <SelectItem key={o} value={o}>
                            {o}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                ) : f.type === "textarea" ? (
                  <Textarea
                    required
                    value={form[f.field] ?? ""}
                    onChange={(e) =>
                      setForm((v) => ({ ...v, [f.field]: e.target.value }))
                    }
                  />
                ) : (
                  <Input
                    type={f.type === "number" ? "number" : "text"}
                    required
                    min={f.type === "number" ? 0 : undefined}
                    value={form[f.field] ?? ""}
                    onChange={(e) =>
                      setForm((v) => ({ ...v, [f.field]: e.target.value }))
                    }
                  />
                )}
              </Field>
            ))}
          </FieldGroup>
          {error && (
            <Alert variant="destructive">
              <AlertCircleIcon />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
        </form>
        <DialogFooter>
          <Button
            type="submit"
            form="create-admin-record"
            disabled={busy}
          >
            {busy && <Spinner data-icon="inline-start" />}
            {busy ? "Saving…" : "Save record"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function AdminConsole({
  role,
  email,
}: {
  role: Role;
  email: string;
}) {
  const router = useRouter();
  const [section, setSection] = useState<Section>("overview");
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [stats, setStats] = useState<Record<string, unknown>>({});
  const [integrations, setIntegrations] = useState<Record<string, boolean>>(
    {},
  );
  const [loading, setLoading] = useState(true);
  const [ticketId, setTicketId] = useState("");
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);

  const allowedSections = available[role] || [];

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await request<AdminData>(
        "/api/admin/" + section + "?limit=50&offset=" + offset,
      );
      setRows(data.data || []);
      setStats(data.stats || {});
      setIntegrations(data.integrations || {});
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [section, offset]);

  useEffect(() => {
    void load();
  }, [load]);

  function tab(value: Section) {
    setSection(value);
    setOffset(0);
    setTicketId("");
  }

  async function change(
    targetSection: Section,
    id: string,
    payload: Record<string, unknown>,
  ) {
    if (targetSection === "openrouter-fallbacks") {
      await request("/api/admin/openrouter-fallbacks", "PATCH", {
        modelId: id,
        ...payload,
      });
    } else {
      await request(
        "/api/admin/" + targetSection + "/" + encodeURIComponent(id),
        "PATCH",
        payload,
      );
    }
    toast.success("Change recorded in the administrative audit log.");
    await load();
  }

  async function create(payload: Record<string, unknown>) {
    await request("/api/admin/" + section, "POST", payload);
    toast.success("Record created.");
    await load();
  }

  async function syncFallbacks() {
    setError("");
    try {
      const result = await request<{ models: number; nowUnavailable: number }>(
        "/api/admin/openrouter-fallbacks",
        "POST",
        { action: "sync" },
      );
      toast.success(
        `Verified ${result.models} free models; ${result.nowUnavailable} older entries unavailable.`,
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function signOut() {
    await request("/api/admin/auth/logout", "POST");
    router.replace("/superadmin/login");
    router.refresh();
  }

  function controls(row: Record<string, unknown>) {
    const id = String(
      row.id || row.user_id || row.key || row.capability || row.model_id || "",
    );
    const choices: React.ReactNode[] = [];
    const control = (title: string, data: Record<string, unknown>) => (
      <AlertDialog>
        <AlertDialogTrigger asChild>
          <Button type="button" variant="outline" size="xs">
            {title}
          </Button>
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{title}?</AlertDialogTitle>
            <AlertDialogDescription>
              This action updates record {id} and is logged in the admin audit
              trail.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                try {
                  await change(section, id, data);
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Confirm
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    );

    if (section === "users" && ["superadmin", "support"].includes(role)) {
      choices.push(
        control(row.disabled_at ? "Reactivate" : "Suspend account", {
          disabled: !row.disabled_at,
        }),
      );
    }
    if (section === "admins" && role === "superadmin") {
      choices.push(
        <EditAction
          label="Edit access"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "active",
              label: "Active",
              type: "select",
              options: ["true", "false"],
              defaultValue: String(row.active),
            },
            {
              name: "role",
              label: "Role",
              type: "select",
              options: [
                "superadmin",
                "operations",
                "support",
                "finance",
                "analyst",
              ],
              defaultValue: String(row.role),
            },
          ]}
        />,
      );
    }
    if (section === "agents" && ["superadmin", "operations"].includes(role)) {
      choices.push(
        <EditAction
          label="Change status"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "status",
              label: "Status",
              type: "select",
              options: ["draft", "active", "paused"],
              defaultValue: String(row.status),
            },
          ]}
        />,
      );
    }
    if (section === "models" && ["superadmin", "operations"].includes(role)) {
      choices.push(
        control(row.enabled ? "Disable model" : "Enable model", {
          enabled: !row.enabled,
        }),
      );
    }
    if (
      section === "openrouter-fallbacks" &&
      ["superadmin", "operations"].includes(role)
    ) {
      choices.push(
        control(row.enabled ? "Disable fallback" : "Enable fallback", {
          enabled: !row.enabled,
        }),
      );
      choices.push(
        <EditAction
          label="Set priority"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "priority",
              label: "Priority (lower = first)",
              type: "number",
              defaultValue: Number(row.priority),
            },
          ]}
        />,
      );
    }
    if (section === "packages" && ["superadmin", "finance"].includes(role)) {
      choices.push(
        control(row.enabled ? "Unpublish" : "Publish", {
          enabled: !row.enabled,
        }),
      );
    }
    if (section === "plans" && ["superadmin", "finance"].includes(role)) {
      choices.push(
        control(row.enabled ? "Disable" : "Enable", { enabled: !row.enabled }),
      );
      choices.push(
        <EditAction
          label="Change allowances"
          onCommit={(d) => change(section, id, d)}
          fields={[
            "monthly_credits",
            "daily_limit",
            "weekly_limit",
            "monthly_limit",
            "concurrency_limit",
          ].map((k) => ({
            name: k,
            label: k.replaceAll("_", " "),
            type: "number" as const,
            defaultValue: Number(row[k] || 0),
          }))}
        />,
      );
    }
    if (section === "rates" && ["superadmin", "finance"].includes(role)) {
      choices.push(
        <EditAction
          label="Change rates"
          onCommit={(d) => change(section, String(row.capability), d)}
          fields={[
            {
              name: "unit_size",
              label: "Units per charge",
              type: "number",
              defaultValue: Number(row.unit_size),
            },
            {
              name: "credits_per_unit",
              label: "Credits per unit",
              type: "number",
              defaultValue: Number(row.credits_per_unit),
            },
            {
              name: "enabled",
              label: "Enabled",
              type: "select",
              options: ["true", "false"],
              defaultValue: String(row.enabled),
            },
          ]}
        />,
      );
    }
    if (section === "accounts" && ["superadmin", "finance"].includes(role)) {
      choices.push(
        <EditAction
          label="Adjust wallet"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "wallet_adjustment",
              label: "Signed credit adjustment (+/-)",
              type: "number",
              defaultValue: 0,
            },
            { name: "reason", label: "Auditable reason (10+ chars)" },
          ]}
        />,
      );
      choices.push(
        <EditAction
          label="Assign plan"
          onCommit={(d) => change(section, id, d)}
          fields={[{ name: "plan_id", label: "Plan UUID" }]}
        />,
      );
    }
    if (
      section === "api_keys" &&
      ["superadmin", "operations"].includes(role) &&
      !row.revoked_at
    ) {
      choices.push(control("Revoke API key", { revoke: true }));
    }
    if (section === "settings" && ["superadmin", "operations"].includes(role)) {
      choices.push(control("Toggle setting", { value: !row.value }));
    }
    if (
      section === "announcements" &&
      ["superadmin", "operations"].includes(role)
    ) {
      choices.push(
        control(row.published ? "Unpublish" : "Publish", {
          published: !row.published,
        }),
      );
    }
    if (
      section === "tickets" &&
      ["superadmin", "operations", "support"].includes(role)
    ) {
      choices.push(
        <Button
          type="button"
          variant="outline"
          size="xs"
          onClick={() => setTicketId(id)}
        >
          Open thread
        </Button>,
      );
      choices.push(
        <EditAction
          label="Update status"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "status",
              label: "Status",
              type: "select",
              options: [
                "open",
                "in_progress",
                "waiting_customer",
                "resolved",
                "closed",
              ],
              defaultValue: String(row.status),
            },
          ]}
        />,
      );
    }
    if (
      section === "incidents" &&
      ["superadmin", "operations", "support"].includes(role)
    ) {
      choices.push(
        <EditAction
          label="Update incident"
          onCommit={(d) => change(section, id, d)}
          fields={[
            {
              name: "status",
              label: "Status",
              type: "select",
              options: ["investigating", "identified", "monitoring", "resolved"],
              defaultValue: String(row.status),
            },
          ]}
        />,
      );
    }

    return choices.length ? (
      <div className="flex flex-wrap items-center gap-1.5">
        {choices.map((c, i) => (
          <span key={i}>{c}</span>
        ))}
      </div>
    ) : null;
  }

  const columns = rows.length
    ? Object.keys(rows[0])
        .filter((k) => !["config", "details"].includes(k))
        .slice(0, 8)
    : [];

  return (
    <SidebarProvider>
      <Sidebar collapsible="icon">
        <SidebarHeader>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton size="lg" onClick={() => tab("overview")}>
                <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                  <AudioLinesIcon className="size-4" />
                </div>
                <div className="grid flex-1 text-left text-sm leading-tight">
                  <span className="truncate font-semibold">Vāchaspati</span>
                  <span className="truncate text-xs text-muted-foreground">
                    Control Plane
                  </span>
                </div>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>

        <SidebarContent>
          {navGroups.map((group) => {
            const visible = group.items.filter((item) =>
              allowedSections.includes(item),
            );
            if (!visible.length) return null;
            return (
              <SidebarGroup key={group.label}>
                <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
                <SidebarGroupContent>
                  <SidebarMenu>
                    {visible.map((t) => {
                      const Icon = icons[t];
                      return (
                        <SidebarMenuItem key={t}>
                          <SidebarMenuButton
                            isActive={section === t}
                            tooltip={names[t]}
                            onClick={() => tab(t)}
                          >
                            <Icon />
                            <span>{names[t]}</span>
                          </SidebarMenuButton>
                        </SidebarMenuItem>
                      );
                    })}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            );
          })}
        </SidebarContent>

        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                tooltip="Sign out"
                onClick={() => void signOut()}
              >
                <LogOutIcon />
                <span>Admin sign out</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>

      <SidebarInset>
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b px-4">
          <div className="flex items-center gap-2">
            <SidebarTrigger className="-ml-1" />
            <Separator orientation="vertical" className="mr-2 h-4" />
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem className="hidden md:block">
                  <BreadcrumbPage>Control Plane</BreadcrumbPage>
                </BreadcrumbItem>
                <BreadcrumbSeparator className="hidden md:block" />
                <BreadcrumbItem>
                  <BreadcrumbPage>{names[section]}</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="hidden sm:inline-flex">
              <ShieldIcon data-icon="inline-start" />
              {role} · MFA
            </Badge>
            <span className="hidden text-xs text-muted-foreground lg:inline">
              {email}
            </span>
            <ThemeToggle />
          </div>
        </header>

        <div className="flex flex-1 flex-col gap-6 p-4 md:p-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex flex-col gap-1">
              <h1 className="text-2xl font-semibold tracking-tight">
                {names[section]}
              </h1>
              <p className="text-sm text-muted-foreground">
                Live PostgreSQL records scoped to your administrator role and
                logged to the audit trail.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {section === "openrouter-fallbacks" &&
                ["superadmin", "operations"].includes(role) && (
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => void syncFallbacks()}
                  >
                    Verify live free catalog
                  </Button>
                )}
              {["superadmin", "operations", "finance", "support"].includes(
                role,
              ) &&
                section !== "overview" && (
                  <CreateRecord section={section} save={create} />
                )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void load()}
              >
                <RefreshCwIcon data-icon="inline-start" />
                Refresh
              </Button>
            </div>
          </div>

          {error && (
            <Alert variant="destructive">
              <AlertCircleIcon />
              <AlertTitle>Administrative request failed</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {loading ? (
            <div className="grid gap-4 md:grid-cols-3">
              <Skeleton className="h-28 w-full" />
              <Skeleton className="h-28 w-full" />
              <Skeleton className="h-28 w-full" />
            </div>
          ) : (
            <AnimatePresence mode="wait">
              {section === "overview" ? (
                <motion.div
                  key="admin-overview"
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                  className="flex flex-col gap-6"
                >
                  <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    {Object.entries(stats).map(([k, v], idx) => (
                      <motion.div
                        key={k}
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{
                          duration: 0.2,
                          delay: Math.min(idx * 0.025, 0.15),
                          ease: [0.16, 1, 0.3, 1],
                        }}
                      >
                        <Card>
                          <CardHeader>
                            <CardDescription className="uppercase tracking-wider text-xs">
                              {k.replaceAll("_", " ")}
                            </CardDescription>
                            <CardTitle className="font-mono text-2xl tabular-nums">
                              {typeof v === "number"
                                ? v.toLocaleString("en-IN")
                                : String(v)}
                            </CardTitle>
                          </CardHeader>
                        </Card>
                      </motion.div>
                    ))}
                  </div>

                  <Card>
                    <CardHeader>
                      <CardTitle>Service configuration</CardTitle>
                      <CardDescription>
                        Presence of environment variables on the application
                        server (does not probe remote connectivity).
                      </CardDescription>
                    </CardHeader>
                    <CardContent className="grid gap-3 sm:grid-cols-2">
                      {Object.entries(integrations).map(([k, v]) => (
                        <div
                          key={k}
                          className="flex items-center justify-between rounded-lg border p-3"
                        >
                          <span className="text-sm font-medium capitalize">
                            {k}
                          </span>
                          <Badge variant={v ? "default" : "secondary"}>
                            {v ? "Configured" : "Not configured"}
                          </Badge>
                        </div>
                      ))}
                    </CardContent>
                  </Card>
                </motion.div>
              ) : (
                <motion.div
                  key={`admin-${section}`}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                >
                  <Card>
                    <CardContent className="pt-6">
                      {section === "openrouter-fallbacks" && (
                        <Alert className="mb-4">
                          <AlertDescription>
                            Only live-verified zero-priced text models are
                            routed. Lower priority runs earlier.
                          </AlertDescription>
                        </Alert>
                      )}

                      {rows.length === 0 ? (
                        <Empty className="border py-12">
                          <EmptyHeader>
                            <EmptyMedia variant="icon">
                              <ClipboardListIcon />
                            </EmptyMedia>
                            <EmptyTitle>No records found</EmptyTitle>
                            <EmptyDescription>
                              There are no entries in{" "}
                              {names[section].toLowerCase()} yet.
                            </EmptyDescription>
                          </EmptyHeader>
                        </Empty>
                      ) : (
                        <Table>
                          <TableHeader>
                            <TableRow>
                              {columns.map((c) => (
                                <TableHead
                                  key={c}
                                  className="uppercase text-xs"
                                >
                                  {c.replaceAll("_", " ")}
                                </TableHead>
                              ))}
                              <TableHead className="uppercase text-xs">
                                Operations
                              </TableHead>
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {rows.map((row, i) => (
                              <TableRow
                                key={String(
                                  row.id ||
                                    row.user_id ||
                                    row.key ||
                                    row.capability ||
                                    row.model_id ||
                                    i,
                                )}
                              >
                                {columns.map((c) => (
                                  <TableCell
                                    key={c}
                                    className="max-w-56 truncate"
                                  >
                                    {badgeStatus(c, row[c]) ? (
                                      <Badge variant="secondary">
                                        {short(row[c])}
                                      </Badge>
                                    ) : (
                                      <span title={String(row[c] ?? "")}>
                                        {short(row[c])}
                                      </span>
                                    )}
                                  </TableCell>
                                ))}
                                <TableCell>{controls(row)}</TableCell>
                              </TableRow>
                            ))}
                          </TableBody>
                        </Table>
                      )}

                      <div className="mt-4 flex items-center justify-between gap-4 border-t pt-4">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={offset === 0}
                          onClick={() => setOffset((x) => Math.max(0, x - 50))}
                        >
                          Previous 50
                        </Button>
                        <span className="font-mono text-xs text-muted-foreground tabular-nums">
                          {rows.length > 0
                            ? `${offset + 1}–${offset + rows.length}`
                            : "0"}
                        </span>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={rows.length < 50}
                          onClick={() => setOffset((x) => x + 50)}
                        >
                          Next 50
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                </motion.div>
              )}
            </AnimatePresence>
          )}

          {section === "tickets" && ticketId && (
            <AdminTicketDetail
              id={ticketId}
              onClose={() => setTicketId("")}
              onSaved={() => void load()}
            />
          )}
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}
