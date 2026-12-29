"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { cn } from "cn";
import {
  AlertTriangleIcon,
  BellIcon,
  CheckCheckIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  MegaphoneIcon,
  RefreshCwIcon,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  formatRelativeTime,
  notificationMeta,
  useNotifications,
  type NotificationItem,
} from "@/components/notifications-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

function formatFullTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function statusLabel(status: string): string {
  return status.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function NotificationsPanel() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusParam = searchParams.get("focus");

  const {
    notifications,
    unreadCount,
    loading,
    markingAll,
    refresh,
    markAsRead,
    markAllAsRead,
  } = useNotifications();

  const [filter, setFilter] = React.useState<"all" | "unread">("all");
  const [expandedKey, setExpandedKey] = React.useState<string | null>(focusParam);
  const [refreshing, setRefreshing] = React.useState(false);

  const visibleItems = React.useMemo(() => {
    if (filter === "unread") {
      return notifications.filter((item) => !item.read);
    }
    return notifications;
  }, [notifications, filter]);

  React.useEffect(() => {
    if (!focusParam) return;
    const target = notifications.find((item) => item.key === focusParam);
    if (!target) return;
    setExpandedKey(target.key);
    if (filter === "unread" && target.read) {
      setFilter("all");
    }
    if (!target.read) {
      void markAsRead(target.source_type, target.id);
    }
  }, [focusParam, notifications, filter, markAsRead]);

  React.useEffect(() => {
    if (!focusParam && !expandedKey && visibleItems.length > 0) {
      setExpandedKey(visibleItems[0].key);
    }
  }, [focusParam, expandedKey, visibleItems]);

  async function handleRefresh() {
    setRefreshing(true);
    await refresh();
    setRefreshing(false);
  }

  function handleToggleRow(item: NotificationItem) {
    const nextKey = expandedKey === item.key ? null : item.key;
    setExpandedKey(nextKey);

    if (!item.read) {
      void markAsRead(item.source_type, item.id);
    }

    if (nextKey) {
      router.replace(
        `/dashboard/notifications?focus=${encodeURIComponent(item.key)}`,
        { scroll: false }
      );
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">Notifications</h1>
          <p className="text-sm text-muted-foreground">
            Platform announcements, updates, and service notices from administrators.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Tabs
            value={filter}
            onValueChange={(value) => {
              if (value === "all" || value === "unread") {
                setFilter(value);
              }
            }}
          >
            <TabsList>
              <TabsTrigger value="all" className="tabular-nums">
                All
                <span className="text-muted-foreground">{notifications.length}</span>
              </TabsTrigger>
              <TabsTrigger value="unread" className="tabular-nums">
                Unread
                {unreadCount > 0 ? (
                  <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
                    {unreadCount}
                  </Badge>
                ) : (
                  <span className="text-muted-foreground">0</span>
                )}
              </TabsTrigger>
            </TabsList>
          </Tabs>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={refreshing}
            onClick={() => void handleRefresh()}
          >
            <RefreshCwIcon
              data-icon="inline-start"
              className={refreshing ? "animate-spin" : undefined}
            />
            Refresh
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={unreadCount === 0 || markingAll}
            onClick={() => void markAllAsRead()}
          >
            <CheckCheckIcon data-icon="inline-start" />
            Mark all read
          </Button>
        </div>
      </div>

      <Card className="gap-0 overflow-hidden py-0">
        <div className="flex items-center justify-between gap-3 border-b bg-muted/25 px-5 py-2.5 text-xs text-muted-foreground">
          <span className="tabular-nums">
            {loading
              ? "Loading notifications…"
              : `${visibleItems.length} ${visibleItems.length === 1 ? "notification" : "notifications"}`}
          </span>
          <span className="hidden sm:inline">
            {unreadCount > 0
              ? `${unreadCount} unread — click any item to open and mark read`
              : "All caught up"}
          </span>
        </div>

        {loading ? (
          <div className="flex flex-col divide-y divide-border">
            {[0, 1, 2, 3].map((idx) => (
              <div key={idx} className="flex items-start gap-3.5 px-5 py-4">
                <div className="w-2.5 shrink-0" />
                <Skeleton className="size-9 shrink-0 rounded-lg" />
                <div className="flex flex-1 flex-col gap-2">
                  <div className="flex items-center justify-between gap-4">
                    <Skeleton className="h-4 w-56" />
                    <Skeleton className="h-3.5 w-16" />
                  </div>
                  <Skeleton className="h-3.5 w-full max-w-xl" />
                </div>
              </div>
            ))}
          </div>
        ) : visibleItems.length === 0 ? (
          <Empty className="border-0 py-16">
            <EmptyHeader>
              <EmptyMedia variant="icon">
                {filter === "unread" ? <CheckCircle2Icon /> : <BellIcon />}
              </EmptyMedia>
              <EmptyTitle>
                {filter === "unread" ? "You’re all caught up" : "No notifications yet"}
              </EmptyTitle>
              <EmptyDescription>
                {filter === "unread"
                  ? "Every announcement and service notice has already been read."
                  : "When platform administrators publish announcements or service alerts, they will appear here."}
              </EmptyDescription>
            </EmptyHeader>
            {filter === "unread" && notifications.length > 0 ? (
              <EmptyContent>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setFilter("all")}
                >
                  View all notifications
                </Button>
              </EmptyContent>
            ) : null}
          </Empty>
        ) : (
          <div className="flex flex-col divide-y divide-border">
            {visibleItems.map((item) => {
              const isExpanded = expandedKey === item.key;
              const isFocused = focusParam === item.key;
              const isIncident = item.source_type === "incident";
              const meta = notificationMeta(item);

              return (
                <div
                  key={item.key}
                  className={cn(
                    "transition-colors",
                    !item.read && "bg-primary/[0.025]",
                    (isExpanded || isFocused) && "bg-muted/35"
                  )}
                >
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={() => handleToggleRow(item)}
                    className="flex w-full items-start gap-3.5 px-5 py-4 text-left transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
                  >
                    <div className="flex w-2.5 shrink-0 items-center justify-center pt-3">
                      <span
                        className={cn(
                          "size-2 rounded-full transition-opacity",
                          !item.read ? "bg-primary opacity-100" : "opacity-0"
                        )}
                        aria-hidden="true"
                      />
                    </div>

                    <div
                      className={cn(
                        "flex size-9 shrink-0 items-center justify-center rounded-lg border",
                        isIncident
                          ? "border-destructive/25 bg-destructive/10 text-destructive"
                          : "border-border bg-background text-muted-foreground"
                      )}
                    >
                      {isIncident ? (
                        <AlertTriangleIcon className="size-4" />
                      ) : (
                        <MegaphoneIcon className="size-4" />
                      )}
                    </div>

                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          <span
                            className={cn(
                              "text-sm leading-snug",
                              !item.read
                                ? "font-semibold text-foreground"
                                : "font-medium text-foreground/90"
                            )}
                          >
                            {item.title}
                          </span>
                          <Badge variant={meta.badgeVariant}>
                            {isIncident
                              ? `${meta.typeLabel} · ${meta.tagLabel}`
                              : meta.typeLabel}
                          </Badge>
                        </div>

                        <div className="flex shrink-0 items-center gap-2 pt-0.5 text-xs text-muted-foreground">
                          <span
                            className="tabular-nums"
                            title={formatFullTimestamp(item.created_at)}
                          >
                            {formatRelativeTime(item.created_at)}
                          </span>
                          <ChevronDownIcon
                            className={cn(
                              "size-4 transition-transform duration-150",
                              isExpanded && "rotate-180"
                            )}
                          />
                        </div>
                      </div>

                      {!isExpanded ? (
                        <p className="line-clamp-2 text-sm leading-relaxed text-muted-foreground">
                          {item.content}
                        </p>
                      ) : null}
                    </div>
                  </button>

                  <AnimatePresence initial={false}>
                    {isExpanded ? (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                        className="overflow-hidden"
                      >
                        <div className="flex flex-col gap-3 pr-5 pb-5 pl-[4.625rem]">
                          <div className="whitespace-pre-wrap text-sm leading-relaxed text-foreground/90">
                            {item.content}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground tabular-nums">
                            <span>
                              {isIncident ? "Severity" : "Audience"}: {meta.tagLabel}
                            </span>
                            <span>Status: {statusLabel(item.status)}</span>
                            <span>
                              Published {formatFullTimestamp(item.created_at)}
                            </span>
                            {item.read_at ? (
                              <span>Read {formatRelativeTime(item.read_at)}</span>
                            ) : null}
                          </div>
                        </div>
                      </motion.div>
                    ) : null}
                  </AnimatePresence>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
