"use client";

import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertCircleIcon,
  MessageCircleIcon,
  PlusIcon,
  SendIcon,
} from "lucide-react";
import { toast } from "sonner";
import { cn } from "cn";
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";

type Ticket = {
  id: string;
  subject: string;
  category: string;
  priority: string;
  status: string;
  created_at: string;
  updated_at: string;
};

type Message = {
  id: string;
  author_id: string;
  display_name: string;
  content: string;
  created_at: string;
};

async function call<T>(
  url: string,
  method = "GET",
  body?: object,
): Promise<T> {
  const r = await fetch(url, {
    method,
    cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "Unable to load support");
  return d as T;
}

export function SupportPanel() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selected, setSelected] = useState("");
  const [thread, setThread] = useState<Message[]>([]);
  const [dialogOpen, setDialogOpen] = useState(false);

  const [subject, setSubject] = useState("");
  const [category, setCategory] = useState("other");
  const [message, setMessage] = useState("");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const r = await call<{ tickets: Ticket[] }>("/api/support/tickets");
      setTickets(r.tickets);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function open(id: string) {
    setSelected(id);
    setError("");
    try {
      const t = await call<{ messages: Message[] }>(
        "/api/support/tickets/" + id,
      );
      setThread(t.messages);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const t = await call<{ id: string }>("/api/support/tickets", "POST", {
        subject,
        category,
        message,
      });
      setSubject("");
      setMessage("");
      setDialogOpen(false);
      await refresh();
      await open(t.id);
      toast.success("Your support request has been submitted.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await call("/api/support/tickets/" + selected, "POST", {
        message: reply,
      });
      setReply("");
      await open(selected);
      await refresh();
      toast.success("Reply sent.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const activeTicket = tickets.find((t) => t.id === selected);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">
            Support center
          </h1>
          <p className="text-sm text-muted-foreground">
            Track support requests and communicate with the operations team.
          </p>
        </div>

        <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
          <DialogTrigger asChild>
            <Button>
              <PlusIcon data-icon="inline-start" />
              New ticket
            </Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>New support request</DialogTitle>
              <DialogDescription>
                Describe your issue and our team will respond in this thread.
              </DialogDescription>
            </DialogHeader>
            <form
              id="new-ticket-form"
              onSubmit={create}
              className="flex flex-col gap-4"
            >
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="ticket-subject">Subject</FieldLabel>
                  <Input
                    id="ticket-subject"
                    required
                    minLength={4}
                    maxLength={200}
                    value={subject}
                    onChange={(e) => setSubject(e.target.value)}
                    placeholder="Briefly summarize your request"
                  />
                </Field>

                <Field>
                  <FieldLabel htmlFor="ticket-category">Category</FieldLabel>
                  <Select value={category} onValueChange={setCategory}>
                    <SelectTrigger id="ticket-category" className="w-full">
                      <SelectValue placeholder="Choose category" />
                    </SelectTrigger>
                    <SelectContent position="popper">
                      <SelectGroup>
                        {[
                          "billing",
                          "account",
                          "voice",
                          "agent",
                          "api",
                          "other",
                        ].map((x) => (
                          <SelectItem key={x} value={x}>
                            {x}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>

                <Field>
                  <FieldLabel htmlFor="ticket-message">Message</FieldLabel>
                  <Textarea
                    id="ticket-message"
                    required
                    minLength={5}
                    maxLength={10000}
                    rows={5}
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                  />
                </Field>
              </FieldGroup>
            </form>
            <DialogFooter>
              <Button
                type="submit"
                form="new-ticket-form"
                disabled={busy}
              >
                {busy && <Spinner data-icon="inline-start" />}
                {busy ? "Submitting…" : "Create ticket"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Support error</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-3 items-start">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <MessageCircleIcon className="size-4" />
              Your tickets
            </CardTitle>
            <CardDescription>
              Select a ticket to inspect its conversation history.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {tickets.length === 0 ? (
              <Empty className="border py-8">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <MessageCircleIcon />
                  </EmptyMedia>
                  <EmptyTitle>No tickets yet</EmptyTitle>
                  <EmptyDescription>
                    Open a support request if you need assistance.
                  </EmptyDescription>
                </EmptyHeader>
                <EmptyContent>
                  <Button size="sm" onClick={() => setDialogOpen(true)}>
                    <PlusIcon data-icon="inline-start" />
                    New ticket
                  </Button>
                </EmptyContent>
              </Empty>
            ) : (
              tickets.map((t) => (
                <button
                  type="button"
                  key={t.id}
                  onClick={() => void open(t.id)}
                  className={cn(
                    "relative flex w-full flex-col gap-1.5 rounded-lg border p-3 text-left transition-colors duration-150",
                    selected === t.id
                      ? "border-primary text-accent-foreground"
                      : "hover:bg-muted/50",
                  )}
                >
                  {selected === t.id && (
                    <motion.span
                      layoutId="support-active-ticket"
                      transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
                      className="absolute inset-0 rounded-lg bg-accent"
                      aria-hidden="true"
                    />
                  )}
                  <div className="relative z-10 flex items-center justify-between gap-2">
                    <span className="truncate text-sm font-medium">
                      {t.subject}
                    </span>
                    <Badge variant="secondary">{t.status}</Badge>
                  </div>
                  <span className="relative z-10 font-mono text-xs text-muted-foreground">
                    {t.category} · {new Date(t.updated_at).toLocaleDateString()}
                  </span>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle>
                {activeTicket ? activeTicket.subject : "Conversation"}
              </CardTitle>
              {activeTicket && (
                <Badge variant="outline">{activeTicket.status}</Badge>
              )}
            </div>
            <CardDescription>
              {activeTicket
                ? `Category: ${activeTicket.category}`
                : "Select a ticket from the list to view messages."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <AnimatePresence mode="wait">
              {!selected ? (
                <motion.div
                  key="support-empty"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.14 }}
                >
                  <Empty className="border py-12">
                    <EmptyHeader>
                      <EmptyMedia variant="icon">
                        <MessageCircleIcon />
                      </EmptyMedia>
                      <EmptyTitle>No ticket selected</EmptyTitle>
                      <EmptyDescription>
                        Choose a ticket on the left to view replies or post an
                        update.
                      </EmptyDescription>
                    </EmptyHeader>
                  </Empty>
                </motion.div>
              ) : (
                <motion.div
                  key={selected}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                  className="flex flex-col gap-5"
                >
                  <div className="flex max-h-96 flex-col gap-3 overflow-y-auto pr-1">
                    {thread.map((m) => (
                      <motion.div
                        key={m.id}
                        initial={{ opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                        className="flex flex-col gap-1.5 rounded-lg border bg-muted/40 p-3.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-sm">{m.display_name}</strong>
                          <span className="font-mono text-xs text-muted-foreground">
                            {new Date(m.created_at).toLocaleString()}
                          </span>
                        </div>
                        <p className="text-sm whitespace-pre-wrap">
                          {m.content}
                        </p>
                      </motion.div>
                    ))}
                  </div>

                  <Separator />

                  <form onSubmit={send} className="flex flex-col gap-4">
                    <FieldGroup>
                      <Field>
                        <FieldLabel htmlFor="ticket-reply">Reply</FieldLabel>
                        <Textarea
                          id="ticket-reply"
                          value={reply}
                          onChange={(e) => setReply(e.target.value)}
                          required
                          maxLength={10000}
                          rows={4}
                          placeholder="Write a reply…"
                        />
                      </Field>
                    </FieldGroup>
                    <div>
                      <Button type="submit" disabled={busy}>
                        {busy ? (
                          <Spinner data-icon="inline-start" />
                        ) : (
                          <SendIcon data-icon="inline-start" />
                        )}
                        {busy ? "Sending…" : "Send reply"}
                      </Button>
                    </div>
                  </form>
                </motion.div>
              )}
            </AnimatePresence>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
