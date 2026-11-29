"use client";

import * as React from "react";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircleIcon,
  ArrowRightIcon,
  CheckIcon,
  ClipboardIcon,
  ShieldIcon,
} from "lucide-react";
import { toast } from "sonner";
import { AuthShell } from "@/components/auth-shell";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  InputOTP,
  InputOTPGroup,
  InputOTPSeparator,
  InputOTPSlot,
} from "@/components/ui/input-otp";
import { Spinner } from "@/components/ui/spinner";

async function post(action: string, body: object) {
  const r = await fetch("/api/admin/auth/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "Authentication failed");
  return d;
}

export function AdminLogin() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await post("login", { email, password, code });
      router.replace("/superadmin");
      router.refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Vāchaspati Control"
      description="Administrator access requires an assigned role and 6-digit TOTP verification."
    >
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldIcon className="size-4" />
            Admin sign in
          </CardTitle>
          <CardDescription>
            Enter your account credentials and authenticator code.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-5">
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="admin-email">Email</FieldLabel>
                <Input
                  id="admin-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="username"
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="admin-password">Password</FieldLabel>
                <Input
                  id="admin-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="admin-totp">Authenticator code</FieldLabel>
                <InputOTP
                  id="admin-totp"
                  maxLength={6}
                  value={code}
                  onChange={setCode}
                >
                  <InputOTPGroup>
                    <InputOTPSlot index={0} />
                    <InputOTPSlot index={1} />
                    <InputOTPSlot index={2} />
                  </InputOTPGroup>
                  <InputOTPSeparator />
                  <InputOTPGroup>
                    <InputOTPSlot index={3} />
                    <InputOTPSlot index={4} />
                    <InputOTPSlot index={5} />
                  </InputOTPGroup>
                </InputOTP>
              </Field>
            </FieldGroup>

            {error && (
              <Alert variant="destructive">
                <AlertCircleIcon />
                <AlertTitle>Sign in failed</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}

            <Button
              type="submit"
              disabled={busy || code.length !== 6}
              className="w-full"
            >
              {busy && <Spinner data-icon="inline-start" />}
              {busy ? "Verifying…" : "Secure sign in"}
              {!busy && <ArrowRightIcon data-icon="inline-end" />}
            </Button>
          </form>
        </CardContent>
        <CardFooter className="justify-center border-t pt-4 text-sm text-muted-foreground">
          <span>
            First administrator?{" "}
            <Link
              href="/superadmin/setup"
              className="font-medium text-foreground underline underline-offset-4"
            >
              Enroll MFA
            </Link>
          </span>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export function AdminSetup() {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [secret, setSecret] = useState("");
  const [uri, setUri] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  async function enroll(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await post("enroll", { password });
      setSecret(r.secret);
      setUri(r.otpauth);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function confirm(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await post("confirm", { code });
      router.replace("/superadmin");
      router.refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function copySecret() {
    await navigator.clipboard.writeText(secret);
    setCopied(true);
    toast.success("MFA secret copied.");
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <AuthShell
      title="Protect the control plane"
      description="Your account must already have an assigned admin role in PostgreSQL."
    >
      <Card>
        <CardHeader>
          <CardTitle>Configure MFA</CardTitle>
          <CardDescription>
            {secret
              ? "Add this setup key to your authenticator app and verify with a 6-digit code."
              : "Confirm your account password to generate a TOTP setup key."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          {!secret ? (
            <form onSubmit={enroll} className="flex flex-col gap-5">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="setup-password">
                    Account password
                  </FieldLabel>
                  <Input
                    id="setup-password"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </Field>
              </FieldGroup>

              {error && (
                <Alert variant="destructive">
                  <AlertCircleIcon />
                  <AlertDescription>{error}</AlertDescription>
                </Alert>
              )}

              <Button type="submit" className="w-full" disabled={busy}>
                {busy && <Spinner data-icon="inline-start" />}
                Generate authenticator secret
              </Button>
            </form>
          ) : (
            <form onSubmit={confirm} className="flex flex-col gap-5">
              <Alert>
                <ShieldIcon />
                <AlertTitle>Authenticator setup key</AlertTitle>
                <AlertDescription className="flex flex-col gap-2 pt-1">
                  <span>
                    Choose <strong>Enter setup key</strong> in your
                    authenticator app (TOTP / SHA1 / 30s).
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <code
                      className="rounded border bg-muted px-2.5 py-1.5 font-mono text-xs break-all"
                      data-uri={uri || undefined}
                    >
                      {secret}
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
                      {copied ? "Copied" : "Copy"}
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>

              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="confirm-totp">
                    6-digit verification code
                  </FieldLabel>
                  <InputOTP
                    id="confirm-totp"
                    maxLength={6}
                    value={code}
                    onChange={setCode}
                  >
                    <InputOTPGroup>
                      <InputOTPSlot index={0} />
                      <InputOTPSlot index={1} />
                      <InputOTPSlot index={2} />
                    </InputOTPGroup>
                    <InputOTPSeparator />
                    <InputOTPGroup>
                      <InputOTPSlot index={3} />
                      <InputOTPSlot index={4} />
                      <InputOTPSlot index={5} />
                    </InputOTPGroup>
                  </InputOTP>
                  <FieldDescription>Issuer: Vāchaspati AI</FieldDescription>
                </Field>
              </FieldGroup>

              {error && (
                <Alert variant="destructive">
                  <AlertCircleIcon />
                  <AlertDescription>{error}</AlertDescription>
                </Alert>
              )}

              <Button
                type="submit"
                className="w-full"
                disabled={busy || code.length !== 6}
              >
                {busy && <Spinner data-icon="inline-start" />}
                Verify and open Super Admin
              </Button>
            </form>
          )}
        </CardContent>
        <CardFooter className="justify-center border-t pt-4 text-sm text-muted-foreground">
          <Link
            href="/superadmin/login"
            className="font-medium text-foreground underline underline-offset-4"
          >
            Return to administrator sign in
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}
