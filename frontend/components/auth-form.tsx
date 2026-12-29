"use client";

import * as React from "react";
import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertCircleIcon,
  ArrowRightIcon,
  EyeIcon,
  EyeOffIcon,
  LogOutIcon,
} from "lucide-react";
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
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { Spinner } from "@/components/ui/spinner";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const register = mode === "register";

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    if (register && password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    setLoading(true);
    try {
      const response = await fetch("/api/auth/" + mode, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          password,
          ...(register ? { displayName } : {}),
        }),
      });
      const data = (await response.json()) as {
        ok?: boolean;
        error?: string;
        verification_required?: boolean;
      };
      if (data.verification_required) {
        router.replace("/verify-email");
        router.refresh();
        return;
      }
      if (!response.ok) {
        setError(data.error || "Unable to continue.");
        return;
      }
      router.replace("/dashboard");
      router.refresh();
    } catch {
      setError("Unable to contact the authentication service.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthShell
      title={register ? "Create your workspace" : "Sign in to Vāchaspati"}
      description={
        register
          ? "Manage voice agents, API keys, and metered speech credits."
          : "Access your projects, agents, and developer credentials."
      }
    >
      <Card>
        <CardHeader>
          <CardTitle>{register ? "Create account" : "Welcome back"}</CardTitle>
          <CardDescription>
            {register
              ? "Enter your details to provision a private workspace."
              : "Sign in with your email and password."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form id="auth-form" onSubmit={submit} className="flex flex-col gap-5">
            <FieldGroup>
              {register && (
                <Field>
                  <FieldLabel htmlFor="display-name">Full name</FieldLabel>
                  <Input
                    id="display-name"
                    autoComplete="name"
                    required
                    maxLength={120}
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    placeholder="Ada Lovelace"
                  />
                </Field>
              )}

              <Field>
                <FieldLabel htmlFor="email">Email address</FieldLabel>
                <Input
                  id="email"
                  type="email"
                  autoComplete="email"
                  required
                  maxLength={254}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                />
              </Field>

              <Field>
                <div className="flex items-center justify-between">
                  <FieldLabel htmlFor="password">Password</FieldLabel>
                  {!register && (
                    <Link
                      href="/forgot-password"
                      className="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
                    >
                      Forgot password?
                    </Link>
                  )}
                </div>
                <InputGroup>
                  <InputGroupInput
                    id="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete={
                      register ? "new-password" : "current-password"
                    }
                    required
                    minLength={12}
                    maxLength={128}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 12 characters"
                  />
                  <InputGroupAddon align="inline-end">
                    <InputGroupButton
                      size="icon-xs"
                      aria-label={
                        showPassword ? "Hide password" : "Show password"
                      }
                      onClick={() => setShowPassword((v) => !v)}
                    >
                      {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                    </InputGroupButton>
                  </InputGroupAddon>
                </InputGroup>
                {register && (
                  <FieldDescription>
                    Must be 12–128 characters.
                  </FieldDescription>
                )}
              </Field>

              {register && (
                <Field>
                  <FieldLabel htmlFor="confirm-password">
                    Confirm password
                  </FieldLabel>
                  <Input
                    id="confirm-password"
                    type="password"
                    autoComplete="new-password"
                    required
                    minLength={12}
                    maxLength={128}
                    value={confirmation}
                    onChange={(e) => setConfirmation(e.target.value)}
                    placeholder="Re-enter password"
                  />
                </Field>
              )}
            </FieldGroup>

            {error && (
              <Alert variant="destructive">
                <AlertCircleIcon />
                <AlertTitle>Authentication failed</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}

            <Button type="submit" className="w-full" disabled={loading}>
              {loading && <Spinner data-icon="inline-start" />}
              {loading
                ? "Working…"
                : register
                  ? "Create account"
                  : "Sign in"}
              {!loading && <ArrowRightIcon data-icon="inline-end" />}
            </Button>
          </form>
        </CardContent>
        <CardFooter className="justify-center border-t pt-4 text-sm text-muted-foreground">
          <span>
            {register ? "Already have an account?" : "New to Vāchaspati AI?"}{" "}
            <Link
              href={register ? "/login" : "/signup"}
              className="font-medium text-foreground underline underline-offset-4"
            >
              {register ? "Sign in" : "Create an account"}
            </Link>
          </span>
        </CardFooter>
      </Card>
    </AuthShell>
  );
}

export function LogoutButton({
  variant = "outline",
}: {
  variant?: "outline" | "ghost" | "default";
}) {
  const router = useRouter();
  const [working, setWorking] = useState(false);

  async function logOut() {
    setWorking(true);
    try {
      const response = await fetch("/api/auth/logout", { method: "POST" });
      if (!response.ok) throw new Error("Logout failed");
      router.replace("/login");
      router.refresh();
    } catch {
      setWorking(false);
    }
  }

  return (
    <Button
      type="button"
      variant={variant}
      disabled={working}
      onClick={logOut}
    >
      {working ? (
        <Spinner data-icon="inline-start" />
      ) : (
        <LogOutIcon data-icon="inline-start" />
      )}
      {working ? "Signing out…" : "Sign out"}
    </Button>
  );
}
