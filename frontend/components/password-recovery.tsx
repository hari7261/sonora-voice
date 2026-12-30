"use client";

import * as React from "react";
import { useState } from "react";
import Link from "next/link";
import { ArrowRightIcon, InfoIcon } from "lucide-react";
import { AuthShell } from "@/components/auth-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { Spinner } from "@/components/ui/spinner";

export function PasswordRecovery({ token }: { token?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMessage("");
    setIsError(false);
    if (token && password !== confirm) {
      setIsError(true);
      setMessage("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const url = "/api/auth/password-reset/" + (token ? "confirm" : "request");
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(token ? { token, password } : { email }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || "Request failed");
      setMessage(
        token
          ? "Password changed successfully. Sign in with your new password."
          : data.message,
      );
    } catch (e) {
      setIsError(true);
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title={token ? "Set a new password" : "Reset your password"}
      description="Existing sessions are revoked automatically after a password reset."
    >
      <Card>
        <CardHeader>
          <CardTitle>{token ? "New password" : "Password reset"}</CardTitle>
          <CardDescription>
            {token
              ? "Choose a new password between 12 and 128 characters."
              : "Enter your account email to receive a single-use reset link."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-5">
            <FieldGroup>
              {!token ? (
                <Field>
                  <FieldLabel htmlFor="reset-email">Email address</FieldLabel>
                  <Input
                    id="reset-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoComplete="email"
                    placeholder="you@example.com"
                  />
                </Field>
              ) : (
                <>
                  <Field>
                    <FieldLabel htmlFor="new-password">New password</FieldLabel>
                    <Input
                      id="new-password"
                      type="password"
                      required
                      minLength={12}
                      maxLength={128}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      autoComplete="new-password"
                    />
                    <FieldDescription>
                      Must be at least 12 characters.
                    </FieldDescription>
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="confirm-new-password">
                      Confirm password
                    </FieldLabel>
                    <Input
                      id="confirm-new-password"
                      type="password"
                      required
                      value={confirm}
                      onChange={(e) => setConfirm(e.target.value)}
                      autoComplete="new-password"
                    />
                  </Field>
                </>
              )}
            </FieldGroup>

            {message && (
              <Alert variant={isError ? "destructive" : "default"}>
                <InfoIcon />
                <AlertDescription>{message}</AlertDescription>
              </Alert>
            )}

            <Button type="submit" disabled={busy} className="w-full">
              {busy && <Spinner data-icon="inline-start" />}
              {busy
                ? "Submitting…"
                : token
                  ? "Update password"
                  : "Email reset link"}
              {!busy && <ArrowRightIcon data-icon="inline-end" />}
            </Button>
          </form>
        </CardContent>
        <CardFooter className="justify-center border-t pt-4 text-sm text-muted-foreground">
          <Link
            href="/login"
            className="font-medium text-foreground underline underline-offset-4"
          >
            Back to sign in
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}
