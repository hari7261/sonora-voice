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
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";

async function verifyRequest(action: "request" | "confirm", data: object) {
  const r = await fetch("/api/auth/verify/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || "Verification unsuccessful");
  return body;
}

export function EmailVerification({ token }: { token?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [isError, setIsError] = useState(false);
  const [working, setWorking] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setWorking(true);
    setMessage("");
    setIsError(false);
    try {
      const r = await verifyRequest(
        token ? "confirm" : "request",
        token ? { token } : { email, password },
      );
      setMessage(token ? "Email confirmed. You can now sign in." : r.message);
    } catch (e) {
      setIsError(true);
      setMessage((e as Error).message);
    } finally {
      setWorking(false);
    }
  }

  return (
    <AuthShell
      title={token ? "Confirm your email" : "Verify your address"}
      description="Verification tokens are single-use and hashed in PostgreSQL."
    >
      <Card>
        <CardHeader>
          <CardTitle>
            {token ? "Complete verification" : "Request verification link"}
          </CardTitle>
          <CardDescription>
            {token
              ? "Submit below to confirm your email address."
              : "Authenticate to receive a fresh verification email."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-5">
            {!token && (
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="verify-email">Account email</FieldLabel>
                  <Input
                    id="verify-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoComplete="email"
                    placeholder="you@example.com"
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="verify-password">
                    Account password
                  </FieldLabel>
                  <Input
                    id="verify-password"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="current-password"
                  />
                </Field>
              </FieldGroup>
            )}

            {message && (
              <Alert variant={isError ? "destructive" : "default"}>
                <InfoIcon />
                <AlertDescription>{message}</AlertDescription>
              </Alert>
            )}

            <Button type="submit" className="w-full" disabled={working}>
              {working && <Spinner data-icon="inline-start" />}
              {working
                ? "Working…"
                : token
                  ? "Verify email"
                  : "Send verification link"}
              {!working && <ArrowRightIcon data-icon="inline-end" />}
            </Button>
          </form>
        </CardContent>
        <CardFooter className="justify-center border-t pt-4 text-sm text-muted-foreground">
          <Link
            href="/login"
            className="font-medium text-foreground underline underline-offset-4"
          >
            Return to sign in
          </Link>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}
