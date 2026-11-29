"use client";

import * as React from "react";
import { usePathname } from "next/navigation";
import type { NotificationRow, NotificationSourceType } from "@/app/api/console/notifications/route";

export type NotificationItem = NotificationRow;

export function formatUnreadBadge(count: number): string | null {
  if (count <= 0) return null;
  if (count > 9) return "9+";
  return String(count);
}

export function formatRelativeTime(iso: string): string {
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 45) return "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return new Date(ts).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export function notificationMeta(item: NotificationItem): {
  typeLabel: string;
  tagLabel: string;
  badgeVariant: "default" | "secondary" | "destructive" | "outline";
} {
  if (item.source_type === "incident") {
    const severity = item.category.charAt(0).toUpperCase() + item.category.slice(1);
    const badgeVariant =
      item.category === "critical" || item.category === "high"
        ? "destructive"
        : item.status === "resolved"
          ? "secondary"
          : "outline";
    return {
      typeLabel: "Service incident",
      tagLabel: severity,
      badgeVariant,
    };
  }
  const audienceMap: Record<string, string> = {
    all: "Everyone",
    developers: "Developers",
    billing: "Billing",
  };
  return {
    typeLabel: "Announcement",
    tagLabel: audienceMap[item.category] ?? item.category,
    badgeVariant: "secondary",
  };
}

type NotificationsContextValue = {
  notifications: NotificationItem[];
  unreadCount: number;
  loading: boolean;
  markingAll: boolean;
  refresh: () => Promise<void>;
  markAsRead: (sourceType: NotificationSourceType, id: string) => Promise<void>;
  markAllAsRead: () => Promise<void>;
};

const NotificationsContext = React.createContext<NotificationsContextValue | null>(null);

export function NotificationsProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [notifications, setNotifications] = React.useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [markingAll, setMarkingAll] = React.useState(false);

  const refresh = React.useCallback(async () => {
    try {
      const res = await fetch("/api/console/notifications", { cache: "no-store" });
      if (!res.ok) return;
      const data = (await res.json()) as {
        notifications?: NotificationItem[];
        unread_count?: number;
      };
      if (Array.isArray(data.notifications)) {
        setNotifications(data.notifications);
      }
      if (typeof data.unread_count === "number") {
        setUnreadCount(data.unread_count);
      }
    } catch {
      // Keep last known notifications on transient network failures.
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void refresh();
  }, [refresh, pathname]);

  React.useEffect(() => {
    const onFocus = () => {
      void refresh();
    };
    window.addEventListener("focus", onFocus);
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void refresh();
      }
    }, 30000);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.clearInterval(interval);
    };
  }, [refresh]);

  const markAsRead = React.useCallback(
    async (sourceType: NotificationSourceType, id: string) => {
      const key = `${sourceType}:${id}`;
      let decremented = false;
      setNotifications((prev) =>
        prev.map((item) => {
          if (item.key !== key || item.read) return item;
          decremented = true;
          return { ...item, read: true, read_at: new Date().toISOString() };
        })
      );
      if (decremented) {
        setUnreadCount((prev) => Math.max(0, prev - 1));
      }

      try {
        const res = await fetch("/api/console/notifications", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sourceType, id }),
        });
        if (res.ok) {
          const data = (await res.json()) as { unread_count?: number };
          if (typeof data.unread_count === "number") {
            setUnreadCount(data.unread_count);
          }
        }
      } catch {
        void refresh();
      }
    },
    [refresh]
  );

  const markAllAsRead = React.useCallback(async () => {
    setMarkingAll(true);
    const now = new Date().toISOString();
    setNotifications((prev) =>
      prev.map((item) => (item.read ? item : { ...item, read: true, read_at: now }))
    );
    setUnreadCount(0);

    try {
      const res = await fetch("/api/console/notifications", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ markAll: true }),
      });
      if (res.ok) {
        const data = (await res.json()) as { unread_count?: number };
        if (typeof data.unread_count === "number") {
          setUnreadCount(data.unread_count);
        }
      } else {
        await refresh();
      }
    } catch {
      await refresh();
    } finally {
      setMarkingAll(false);
    }
  }, [refresh]);

  const value = React.useMemo<NotificationsContextValue>(
    () => ({
      notifications,
      unreadCount,
      loading,
      markingAll,
      refresh,
      markAsRead,
      markAllAsRead,
    }),
    [notifications, unreadCount, loading, markingAll, refresh, markAsRead, markAllAsRead]
  );

  return (
    <NotificationsContext.Provider value={value}>
      {children}
    </NotificationsContext.Provider>
  );
}

export function useNotifications() {
  const ctx = React.useContext(NotificationsContext);
  if (!ctx) {
    throw new Error("useNotifications must be used inside NotificationsProvider");
  }
  return ctx;
}
