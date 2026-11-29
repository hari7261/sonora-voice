"use client";

import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import { motion } from "motion/react";
import {
  AlertCircleIcon,
  CreditCardIcon,
  InfoIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
} from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Empty,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription,
} from "@/components/ui/empty";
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

type Package = {
  id: string;
  name: string;
  description: string;
  credits: string;
  price_paise: string;
  currency: string;
};

type Order = {
  id: string;
  package_id: string;
  credits: string;
  amount_paise: string;
  status: string;
  created_at: string;
  paid_at: string | null;
};

type Checkout = {
  order_id: string;
  key_id: string;
  local_order_id: string;
  amount: number;
  currency: string;
};

type RazorpayConstructor = new (opts: {
  key: string;
  order_id: string;
  amount: number;
  currency: string;
  name: string;
  description: string;
  handler: (result: { razorpay_payment_id: string }) => void;
  modal: { ondismiss: () => void };
}) => { open: () => void };

function loadCheckout(): Promise<RazorpayConstructor> {
  return new Promise((resolve, reject) => {
    const existing = (window as unknown as { Razorpay?: RazorpayConstructor })
      .Razorpay;
    if (existing) {
      resolve(existing);
      return;
    }
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.async = true;
    s.onload = () => {
      const ctor = (window as unknown as { Razorpay?: RazorpayConstructor })
        .Razorpay;
      ctor
        ? resolve(ctor)
        : reject(new Error("Payment checkout did not initialize"));
    };
    s.onerror = () =>
      reject(new Error("Unable to load secure payment checkout"));
    document.head.appendChild(s);
  });
}

export function BillingPanel() {
  const [packages, setPackages] = useState<Package[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [available, setAvailable] = useState(false);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [p, o] = await Promise.all([
        fetch("/api/billing/packages", { cache: "no-store" }),
        fetch("/api/billing/orders", { cache: "no-store" }),
      ]);
      const pd = await p.json();
      const od = await o.json();
      if (!p.ok || !o.ok)
        throw new Error(pd.error || od.error || "Unable to load billing data");
      setPackages(pd.packages || []);
      setAvailable(pd.checkout_available === true);
      setOrders(od.orders || []);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function buy(pkg: Package) {
    setWorking(pkg.id);
    setError("");
    setNotice("");
    try {
      if (!available) throw new Error("Secure payments are not configured yet");
      const CheckoutClass = await loadCheckout();
      const r = await fetch("/api/billing/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ package_id: pkg.id }),
      });
      const d = (await r.json()) as Checkout & { error?: string };
      if (!r.ok) throw new Error(d.error || "Unable to create payment order");
      const payment = new CheckoutClass({
        key: d.key_id,
        order_id: d.order_id,
        amount: d.amount,
        currency: d.currency,
        name: "Vāchaspati AI",
        description: pkg.name + " · " + pkg.credits + " credits",
        handler: () => {
          setNotice(
            "Payment submitted. Credits will appear only after the verified provider webhook is processed.",
          );
          void refresh();
        },
        modal: {
          ondismiss: () => {
            setNotice(
              "Checkout closed. Any captured payment will be reflected once verified.",
            );
            void refresh();
          },
        },
      });
      payment.open();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setWorking("");
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">
          Billing &amp; prepaid credits
        </h1>
        <p className="text-sm text-muted-foreground">
          Purchase additional credits securely. Prices, allowances, and
          purchases are stored in PostgreSQL.
        </p>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Billing error</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {notice && (
        <Alert>
          <InfoIcon />
          <AlertDescription>{notice}</AlertDescription>
        </Alert>
      )}

      {loading ? (
        <div className="grid gap-4 md:grid-cols-3">
          <Skeleton className="h-52 w-full" />
          <Skeleton className="h-52 w-full" />
          <Skeleton className="h-52 w-full" />
        </div>
      ) : (
        <>
          {packages.length === 0 ? (
            <Empty className="border py-10">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <CreditCardIcon />
                </EmptyMedia>
                <EmptyTitle>No credit packages published</EmptyTitle>
                <EmptyDescription>
                  No credit packages have been published by platform
                  administration yet.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <div className="grid gap-4 md:grid-cols-3">
              {packages.map((p, idx) => (
                <motion.div
                  key={p.id}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{
                    duration: 0.22,
                    delay: Math.min(idx * 0.03, 0.12),
                    ease: [0.16, 1, 0.3, 1],
                  }}
                >
                  <Card className="flex h-full flex-col">
                    <CardHeader>
                      <div className="flex items-center justify-between gap-2">
                        <CardTitle>{p.name}</CardTitle>
                        <Badge variant="secondary" className="tabular-nums">
                          {Number(p.credits).toLocaleString("en-IN")} credits
                        </Badge>
                      </div>
                      <CardDescription>{p.description}</CardDescription>
                    </CardHeader>
                    <CardContent className="flex-1">
                      <div className="font-mono text-2xl font-semibold tabular-nums">
                        ₹
                        {(Number(p.price_paise) / 100).toLocaleString("en-IN", {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </div>
                    </CardContent>
                    <CardFooter>
                      <Button
                        className="w-full"
                        disabled={!available || working === p.id}
                        onClick={() => void buy(p)}
                      >
                        {working === p.id && <Spinner data-icon="inline-start" />}
                        {working === p.id
                          ? "Preparing checkout…"
                          : available
                            ? "Buy credits"
                            : "Payment setup pending"}
                      </Button>
                    </CardFooter>
                  </Card>
                </motion.div>
              ))}
            </div>
          )}

          <Alert>
            <ShieldCheckIcon />
            <AlertDescription>
              Credits are granted by a signed provider webhook, not by browser
              JavaScript. Pricing is displayed in INR.
            </AlertDescription>
          </Alert>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle>Payment history</CardTitle>
                <CardDescription>
                  Recent prepaid credit orders for your workspace.
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void refresh()}
              >
                <RefreshCwIcon data-icon="inline-start" />
                Refresh
              </Button>
            </CardHeader>
            <CardContent>
              {orders.length === 0 ? (
                <Empty className="border py-8">
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <CreditCardIcon />
                    </EmptyMedia>
                    <EmptyTitle>No payment orders yet</EmptyTitle>
                    <EmptyDescription>
                      Completed and pending checkout orders will appear here.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Created</TableHead>
                      <TableHead>Credits</TableHead>
                      <TableHead>Amount</TableHead>
                      <TableHead>Status</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {orders.map((o) => (
                      <TableRow key={o.id}>
                        <TableCell>
                          {new Date(o.created_at).toLocaleString()}
                        </TableCell>
                        <TableCell className="font-mono">
                          {Number(o.credits).toLocaleString("en-IN")}
                        </TableCell>
                        <TableCell className="font-mono">
                          ₹{(Number(o.amount_paise) / 100).toFixed(2)}
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              o.status === "paid"
                                ? "default"
                                : o.status === "failed"
                                  ? "destructive"
                                  : "secondary"
                            }
                          >
                            {o.status}
                          </Badge>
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
