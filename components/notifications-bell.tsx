"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { cn } from "cn";
import {
  AlertTriangleIcon,
  ArrowRightIcon,
  BellIcon,
  CheckCheckIcon,
  MegaphoneIcon,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  formatRelativeTime,
  formatUnreadBadge,
  notificationMeta,
  useNotifications,
  type NotificationItem,
} from "@/components/notifications-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";

export function NotificationsBell() {
  const router = useRouter();
  const [open, setOpen] = React.useState(false);
  const {
    notifications,
    unreadCount,
    loading,
    markingAll,
    refresh,
    markAsRead,
    markAllAsRead,
  } = useNotifications();

  const badgeLabel = formatUnreadBadge(unreadCount);
  const previewItems = React.useMemo(() => notifications.slice(0, 8), [notifications]);

  function handleOpenChange(nextOpen: boolean) {
    setOpen(nextOpen);
    if (nextOpen) {
      void refresh();
    }
  }

  function handleSelectNotification(item: NotificationItem) {
    if (!item.read) {
      void markAsRead(item.source_type, item.id);
    }
    setOpen(false);
    router.push(`/dashboard/notifications?focus=${encodeURIComponent(item.key)}`);
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="relative"
          aria-label={
            unreadCount > 0
              ? `Notifications (${unreadCount} unread)`
              : "Notifications"
          }
        >
          <BellIcon />
          <AnimatePresence initial={false}>
            {badgeLabel ? (
              <motion.span
                key={badgeLabel}
                initial={{ scale: 0.72, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.72, opacity: 0 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="pointer-events-none absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-semibold leading-none text-white tabular-nums ring-2 ring-background"
              >
                {badgeLabel}
              </motion.span>
            ) : null}
          </AnimatePresence>
        </Button>
      </PopoverTrigger>

      <PopoverContent
        align="end"
        sideOffset={8}
        className="w-[calc(100vw-1.5rem)] max-w-96 gap-0 overflow-hidden p-0"
      >
        <div className="flex items-center justify-between gap-2 px-3.5 py-2.5">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold tracking-tight">
              Notifications
            </span>
            {unreadCount > 0 ? (
              <Badge variant="secondary" className="tabular-nums">
                {badgeLabel} unread
              </Badge>
            ) : null}
          </div>
          {unreadCount > 0 ? (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={markingAll}
              onClick={() => void markAllAsRead()}
            >
              <CheckCheckIcon data-icon="inline-start" />
              Mark all read
            </Button>
          ) : null}
        </div>

        <Separator />

        <div className="max-h-[min(24rem,65vh)] overflow-y-auto">
          {loading ? (
            <div className="flex flex-col gap-3 p-3.5">
              {[0, 1, 2].map((i) => (
                <div key={i} className="flex items-start gap-3">
                  <Skeleton className="size-8 shrink-0 rounded-lg" />
                  <div className="flex flex-1 flex-col gap-1.5">
                    <Skeleton className="h-4 w-3/4" />
                    <Skeleton className="h-3 w-full" />
                  </div>
                </div>
              ))}
            </div>
          ) : previewItems.length === 0 ? (
            <Empty className="border-0 py-8">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <BellIcon />
                </EmptyMedia>
                <EmptyTitle>No notifications yet</EmptyTitle>
                <EmptyDescription>
                  Platform announcements and incident updates will appear here.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <div className="flex flex-col divide-y divide-border/70">
              {previewItems.map((item) => {
                const meta = notificationMeta(item);
                const isIncident = item.source_type === "incident";
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => handleSelectNotification(item)}
                    className={cn(
                      "group flex w-full items-start gap-3 px-3.5 py-3 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted focus-visible:outline-none",
                      !item.read && "bg-primary/[0.04]"
                    )}
                  >
                    <div
                      className={cn(
                        "mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg border",
                        isIncident
                          ? "border-destructive/25 bg-destructive/10 text-destructive"
                          : "border-border bg-muted/60 text-foreground"
                      )}
                    >
                      {isIncident ? (
                        <AlertTriangleIcon className="size-4" />
                      ) : (
                        <MegaphoneIcon className="size-4" />
                      )}
                    </div>

                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          {!item.read ? (
                            <span
                              className="size-2 shrink-0 rounded-full bg-primary"
                              aria-hidden="true"
                            />
                          ) : null}
                          <span
                            className={cn(
                              "truncate text-sm",
                              !item.read
                                ? "font-semibold text-foreground"
                                : "font-medium text-foreground/85"
                            )}
                          >
                            {item.title}
                          </span>
                        </div>
                        <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
                          {formatRelativeTime(item.created_at)}
                        </span>
                      </div>

                      <p className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
                        {item.content}
                      </p>

                      <div className="flex items-center gap-1.5 pt-0.5">
                        <Badge variant={meta.badgeVariant}>{meta.typeLabel}</Badge>
                        <Badge variant="outline">{meta.tagLabel}</Badge>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <Separator />

        <div className="flex items-center justify-between bg-muted/30 px-3 py-2">
          <span className="text-xs text-muted-foreground tabular-nums">
            {notifications.length > previewItems.length
              ? `Showing ${previewItems.length} of ${notifications.length}`
              : `${notifications.length} total`}
          </span>
          <Button
            asChild
            variant="ghost"
            size="xs"
            onClick={() => setOpen(false)}
          >
            <Link href="/dashboard/notifications">
              View all notifications
              <ArrowRightIcon data-icon="inline-end" />
            </Link>
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
