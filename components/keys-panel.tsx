"use client";

import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertCircleIcon,
  CheckIcon,
  ClipboardIcon,
  KeyRoundIcon,
} from "lucide-react";
import { toast } from "sonner";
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
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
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

type KeyRecord = {
  id: string;
  label: string;
  key_prefix: string;
  scopes: string[];
  revoked_at: string | null;
  created_at: string;
};

const KEY_SCOPES = [
  ["audio:write", "Speech synthesis and recognition"],
  ["usage:read", "Credit usage"],
  ["agents:read", "Read agent settings"],
  ["agents:write", "Create, update and delete agents"],
] as const;

export function KeysPanel() {
  const [keys, setKeys] = useState<KeyRecord[]>([]);
  const [label, setLabel] = useState("");
  const [scopes, setScopes] = useState<string[]>(["audio:write", "usage:read"]);
  const [newKey, setNewKey] = useState("");
  const [copied, setCopied] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const r = await fetch("/api/console/keys", { cache: "no-store" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Unable to load keys");
      setKeys(d.keys || []);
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

  async function issueKey(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setNewKey("");
    try {
      const r = await fetch("/api/console/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label, scopes }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Unable to create key");
      setNewKey(d.key);
      setLabel("");
      toast.success("API key generated.");
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    try {
      const r = await fetch("/api/console/keys/" + id, { method: "DELETE" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Unable to revoke key");
      toast.success("API key revoked.");
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function copySecret() {
    await navigator.clipboard.writeText(newKey);
    setCopied(true);
    toast.success("Copied to clipboard.");
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">API Keys</h1>
        <p className="text-sm text-muted-foreground">
          Issue server-side credentials for calling Vāchaspati REST APIs from
          your backend.
        </p>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Key management error</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Create API key</CardTitle>
          <CardDescription>
            Secrets are displayed once at creation and stored as SHA-256 hashes.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={issueKey} className="flex flex-col gap-5">
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="key-label">Key label</FieldLabel>
                <Input
                  id="key-label"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="Production backend"
                  required
                  maxLength={80}
                />
              </Field>

              <FieldSet>
                <FieldLegend variant="label">Permission scopes</FieldLegend>
                <FieldDescription>
                  Select at least one capability scope for this credential.
                </FieldDescription>
                <FieldGroup className="grid gap-3 sm:grid-cols-2">
                  {KEY_SCOPES.map(([scope, scopeLabel]) => (
                    <Field key={scope} orientation="horizontal">
                      <Checkbox
                        id={`scope-${scope}`}
                        checked={scopes.includes(scope)}
                        onCheckedChange={(checked) =>
                          setScopes((v) =>
                            checked === true
                              ? [...v, scope]
                              : v.filter((x) => x !== scope),
                          )
                        }
                      />
                      <FieldLabel
                        htmlFor={`scope-${scope}`}
                        className="font-normal"
                      >
                        {scopeLabel}
                      </FieldLabel>
                    </Field>
                  ))}
                </FieldGroup>
              </FieldSet>
            </FieldGroup>

            <div>
              <Button type="submit" disabled={busy || scopes.length === 0}>
                {busy && <Spinner data-icon="inline-start" />}
                {busy ? "Creating…" : "Create API key"}
              </Button>
            </div>
          </form>

          <AnimatePresence>
            {newKey && (
              <motion.div
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
              >
                <Alert className="mt-5">
                  <KeyRoundIcon />
                  <AlertTitle>Save this secret key now</AlertTitle>
                  <AlertDescription className="flex flex-col gap-3 pt-1">
                    <span>
                      It will not be displayed again after leaving this page.
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <code className="rounded border bg-muted px-2.5 py-1.5 font-mono text-xs break-all">
                        {newKey}
                      </code>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void copySecret()}
                      >
                        {copied ? (
                          <CheckIcon data-icon="inline-start" />
                        ) : (
                          <ClipboardIcon data-icon="inline-start" />
                        )}
                        {copied ? "Copied" : "Copy key"}
                      </Button>
                    </div>
                  </AlertDescription>
                </Alert>
              </motion.div>
            )}
          </AnimatePresence>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Issued keys</CardTitle>
          <CardDescription>
            Active and revoked keys for this workspace.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <Skeleton className="h-36 w-full" />
          ) : keys.length === 0 ? (
            <Empty className="border py-8">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <KeyRoundIcon />
                </EmptyMedia>
                <EmptyTitle>No API keys issued</EmptyTitle>
                <EmptyDescription>
                  Generate an API key above to authenticate server requests.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Label</TableHead>
                  <TableHead>Prefix</TableHead>
                  <TableHead>Scopes</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {keys.map((k) => (
                  <TableRow key={k.id}>
                    <TableCell className="font-medium">{k.label}</TableCell>
                    <TableCell className="font-mono text-xs">
                      {k.key_prefix}…
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {k.scopes.map((s) => (
                          <Badge key={s} variant="secondary">
                            {s}
                          </Badge>
                        ))}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Badge variant={k.revoked_at ? "destructive" : "default"}>
                        {k.revoked_at ? "Revoked" : "Active"}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {!k.revoked_at && (
                        <AlertDialog>
                          <AlertDialogTrigger asChild>
                            <Button variant="outline" size="sm">
                              Revoke
                            </Button>
                          </AlertDialogTrigger>
                          <AlertDialogContent>
                            <AlertDialogHeader>
                              <AlertDialogTitle>Revoke API key?</AlertDialogTitle>
                              <AlertDialogDescription>
                                Requests using {k.label} ({k.key_prefix}…) will
                                be rejected immediately.
                              </AlertDialogDescription>
                            </AlertDialogHeader>
                            <AlertDialogFooter>
                              <AlertDialogCancel>Cancel</AlertDialogCancel>
                              <AlertDialogAction
                                variant="destructive"
                                onClick={() => void revoke(k.id)}
                              >
                                Revoke key
                              </AlertDialogAction>
                            </AlertDialogFooter>
                          </AlertDialogContent>
                        </AlertDialog>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
