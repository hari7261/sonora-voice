export type NotificationSourceType = "announcement" | "incident";

export type NotificationRow = {
  id: string;
  key: string;
  source_type: NotificationSourceType;
  title: string;
  content: string;
  category: string;
  status: string;
  created_at: string;
  updated_at: string;
  read: boolean;
  read_at: string | null;
};

export type SessionUser = {
  id: string;
  email: string;
  display_name: string;
};

export type AdminRole = "superadmin" | "operations" | "support" | "finance" | "analyst";

export type AdminSessionUser = {
  user_id: string;
  role: AdminRole;
  email: string;
  display_name: string;
};
