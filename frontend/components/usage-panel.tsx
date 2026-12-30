"use client";

import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import { motion } from "motion/react";
import { ActivityIcon, AlertCircleIcon, RefreshCwIcon } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

type UsageData = {
  balance: null | {
    remaining: string;
    monthly_credits: string;
    used_today: string;
    used_week: string;
    used_month: string;
    plan_name: string;
  };
  usage: Array<{
    request_id: string;
    credits: number;
    status_code: number;
    created_at: string;
  }>;
};

export function UsagePanel() {
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch("/api/console/usage", { cache: "no-store" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Unable to load usage");
      setUsage(d);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">
            Usage &amp; Credits
          </h1>
          <p className="text-sm text-muted-foreground">
            Real-time workspace credit allowances and recent metered requests.
          </p>
        </div>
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

      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Usage error</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : !usage?.balance ? (
        <Alert>
          <AlertCircleIcon />
          <AlertTitle>No active subscription plan</AlertTitle>
          <AlertDescription>
            No subscription plan is configured for this workspace yet.
          </AlertDescription>
        </Alert>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {(
              [
                ["Plan", usage.balance.plan_name],
                ["Remaining credits", usage.balance.remaining],
                ["Used today", usage.balance.used_today],
                ["Used this week", usage.balance.used_week],
                ["Used this month", usage.balance.used_month],
                ["Monthly allowance", usage.balance.monthly_credits],
              ] as const
            ).map(([k, v], idx) => (
              <motion.div
                key={k}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{
                  duration: 0.2,
                  delay: Math.min(idx * 0.025, 0.12),
                  ease: [0.16, 1, 0.3, 1],
                }}
              >
                <Card>
                  <CardHeader>
                    <CardDescription>{k}</CardDescription>
                    <CardTitle className="font-mono text-2xl tabular-nums">
                      {v}
                    </CardTitle>
                  </CardHeader>
                </Card>
              </motion.div>
            ))}
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Recent metered requests</CardTitle>
              <CardDescription>
                Latest 50 billable API and voice agent requests for this
                workspace.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {usage.usage.length === 0 ? (
                <Empty className="border py-8">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <ActivityIcon />
                    </EmptyMedia>
                    <EmptyTitle>No billable requests yet</EmptyTitle>
                    <EmptyDescription>
                      Usage entries appear here once agent or API requests run.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Timestamp</TableHead>
                      <TableHead>Request ID</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Credits</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {usage.usage.map((u) => (
                      <TableRow key={u.request_id}>
                        <TableCell>
                          {new Date(u.created_at).toLocaleString()}
                        </TableCell>
                        <TableCell className="font-mono text-xs">
                          {u.request_id}
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              u.status_code >= 400 ? "destructive" : "secondary"
                            }
                          >
                            HTTP {u.status_code}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-right font-mono tabular-nums">
                          {u.credits}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
