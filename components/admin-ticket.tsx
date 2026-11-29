"use client";

import * as React from "react";
import { useEffect, useState } from "react";
import { AlertCircleIcon, SendIcon } from "lucide-react";
import { toast } from "sonner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";

type Message = {
  id: string;
  email: string;
  internal: boolean;
  content: string;
  created_at: string;
};

type Ticket = {
  id: string;
  subject: string;
  status: string;
  priority: string;
};

export function AdminTicketDetail({
  id,
  onClose,
  onSaved,
}: {
  id: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [reply, setReply] = useState("");
  const [status, setStatus] = useState("in_progress");
  const [internal, setInternal] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void fetch("/api/admin/support/" + id, { cache: "no-store" })
      .then(async (r) => {
        const d = await r.json();
        if (!r.ok) throw new Error(d.error);
        setTicket(d.ticket);
        setMessages(d.messages);
        setStatus(d.ticket.status);
      })
      .catch((e) => setError((e as Error).message));
  }, [id]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/admin/support/" + id, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: reply, status, internal }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error);
      setReply("");
      toast.success("Staff reply recorded.");
      onSaved();
      const get = await fetch("/api/admin/support/" + id);
      const data = await get.json();
      setMessages(data.messages);
      setTicket(data.ticket);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet open={!!id} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="flex w-full flex-col gap-4 overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{ticket?.subject || "Loading support ticket…"}</SheetTitle>
          <SheetDescription className="flex items-center gap-2">
            <span className="font-mono text-xs">{id}</span>
            {ticket && <Badge variant="outline">{ticket.status}</Badge>}
          </SheetDescription>
        </SheetHeader>

        {error && (
          <Alert variant="destructive">
            <AlertCircleIcon />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        <div className="flex max-h-80 flex-col gap-3 overflow-y-auto px-4">
          {messages.map((m) => (
            <div
              key={m.id}
              className="flex flex-col gap-1 rounded-lg border bg-muted/40 p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <strong className="text-xs font-semibold">{m.email}</strong>
                {m.internal && <Badge variant="secondary">Internal note</Badge>}
              </div>
              <span className="font-mono text-xs text-muted-foreground">
                {new Date(m.created_at).toLocaleString()}
              </span>
              <p className="text-sm whitespace-pre-wrap">{m.content}</p>
            </div>
          ))}
        </div>

        <Separator />

        <form onSubmit={send} className="flex flex-col gap-4 px-4 pb-6">
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="staff-reply">Staff reply</FieldLabel>
              <Textarea
                id="staff-reply"
                required
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                maxLength={10000}
                rows={4}
              />
            </Field>

            <Field>
              <FieldLabel htmlFor="ticket-status">Status</FieldLabel>
              <Select value={status} onValueChange={setStatus}>
                <SelectTrigger id="ticket-status" className="w-full">
                  <SelectValue placeholder="Status" />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectGroup>
                    {[
                      "open",
                      "in_progress",
                      "waiting_customer",
                      "resolved",
                      "closed",
                    ].map((x) => (
                      <SelectItem key={x} value={x}>
                        {x}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>

            <Field orientation="horizontal">
              <Checkbox
                id="internal-note"
                checked={internal}
                onCheckedChange={(checked) => setInternal(checked === true)}
              />
              <FieldLabel htmlFor="internal-note" className="font-normal">
                Private staff note (not visible to customer)
              </FieldLabel>
            </Field>
          </FieldGroup>

          <Button type="submit" disabled={busy}>
            {busy ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <SendIcon data-icon="inline-start" />
            )}
            {busy ? "Saving…" : "Send staff reply"}
          </Button>
        </form>
      </SheetContent>
    </Sheet>
  );
}
