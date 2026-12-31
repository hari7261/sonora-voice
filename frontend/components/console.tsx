"use client";
import * as React from "react";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertCircleIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckIcon,
  ClipboardIcon,
  GlobeIcon,
  Mic2Icon,
  PauseIcon,
  PlayIcon,
  PlusIcon,
  RocketIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import {
  AgentTestPanel,
  Builder,
  VoicePicker,
  defaults,
  CallRules,
  voiceName,
} from "@/components/agent-test-panel";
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
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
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
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
type Agent = {
  id: string;
  name: string;
  avatar_emoji?: string;
  status: string;
  instructions: string;
  language_code: string;
  greeting: string;
  accent_color: string;
  voice_id: string | null;
  preferences?: Partial<typeof defaults>;
  domains: string[];
};
type UsageSummary = {
  balance: null | {
    remaining: string;
    monthly_credits: string;
    plan_name: string;
  };
};
const LANGUAGES = [
  ["en", "English"],
  ["hi", "Hindi (हिन्दी)"],
  ["kn", "Kannada (ಕನ್ನಡ)"],
  ["ta", "Tamil (தமிழ்)"],
  ["te", "Telugu (తెలుగు)"],
  ["es", "Spanish"],
  ["fr", "French"],
  ["de", "German"],
] as const;
function statusLabel(status: string) {
  if (status === "active") return "Live";
  if (status === "paused") return "Paused";
  return "Draft";
}
function statusVariant(status: string) {
  if (status === "active") return "default";
  if (status === "paused") return "outline";
  return "secondary";
}
function languageName(code: string) {
  return LANGUAGES.find(([c]) => c === code)?.[1] || code.toUpperCase();
}
async function api<T>(url: string, method = "GET", body?: object): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const result = (await r.json()) as T & { error?: string };
  if (!r.ok) throw new Error(result.error || "Request failed");
  return result;
}
function CopyButton({
  text,
  label = "Copy",
}: {
  text: string;
  label?: string;
}) {
  const [done, setDone] = useState(false);
  async function copy() {
    await navigator.clipboard.writeText(text);
    setDone(true);
    toast.success("Copied to clipboard.");
    setTimeout(() => setDone(false), 1800);
  }
  return (
    <Button type="button" variant="outline" size="sm" onClick={copy}>
      {done ? (
        <CheckIcon data-icon="inline-start" />
      ) : (
        <ClipboardIcon data-icon="inline-start" />
      )}
      {done ? "Copied" : label}
    </Button>
  );
}
function AgentStudio({
  agent,
  onBack,
  onSaved,
  onDeleted,
}: {
  agent: Agent;
  onBack: () => void;
  onSaved: () => void;
  onDeleted: () => void;
}) {
  const [name, setName] = useState(agent.name);
  const [instructions, setInstructions] = useState(agent.instructions);
  const [greeting, setGreeting] = useState(agent.greeting || "");
  const [domains, setDomains] = useState<string[]>(agent.domains || []);
  const [domainInput, setDomainInput] = useState("");
  const [language, setLanguage] = useState(agent.language_code || "en");
  const [voiceId, setVoiceId] = useState(agent.voice_id || "af_heart");
  const [status, setStatus] = useState(agent.status);
  const [pref, setPref] = useState({ ...defaults, ...agent.preferences });
  const [color, setColor] = useState(agent.accent_color || "#0f172a");
  const [activeTab, setActiveTab] = useState("profile");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const currentHost =
    typeof window === "undefined" ? "" : window.location.hostname;
  const embed = origin
    ? `<script src="${origin}/widget.js" data-agent-id="${agent.id}" async></script>`
    : "";
  const apiEndpoint = origin
    ? `${origin}/api/v1/agents/${agent.id}/voice/session`
    : "";
  function addDomain(raw: string) {
    const clean = raw
      .trim()
      .toLowerCase()
      .replace(/^https?:\/\//, "")
      .split("/")[0]
      .split(":")[0];
    if (!clean) return;
    if (!domains.includes(clean)) {
      setDomains((prev) => [...prev, clean]);
    }
    setDomainInput("");
  }
  async function commitSave(nextStatus = status) {
    setSaving(true);
    setError("");
    try {
      await api("/api/console/agents/" + agent.id, "PATCH", {
        name,
        instructions,
        greeting,
        language,
        voiceId,
        interactionMode: "voice",
        preferences: pref,
        accentColor: color,
        status: nextStatus,
        domains,
      });
      setStatus(nextStatus);
      toast.success(
        nextStatus === "active"
          ? "Agent deployed and live."
          : "Agent changes saved.",
      );
      onSaved();
    } catch (err) {
      const msg = (err as Error).message;
      setError(msg);
      if (nextStatus === "active" && msg.toLowerCase().includes("domain")) {
        setActiveTab("deploy");
      } else if (
        nextStatus === "active" &&
        msg.toLowerCase().includes("audio worker")
      ) {
        setActiveTab("voice");
      }
    } finally {
      setSaving(false);
    }
  }
  async function remove() {
    setDeleting(true);
    setError("");
    try {
      await api("/api/console/agents/" + agent.id, "DELETE");
      toast.success("Agent deleted.");
      onDeleted();
    } catch (err) {
      setError((err as Error).message);
      setDeleting(false);
    }
  }
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
      className="flex flex-col gap-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-4 border-b pb-4">
        <div className="flex items-center gap-3 min-w-0">
          <Button type="button" variant="ghost" size="sm" onClick={onBack}>
            <ArrowLeftIcon data-icon="inline-start" />
            All agents
          </Button>
          <Separator orientation="vertical" className="h-5" />
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl border bg-muted text-xl">
            <Mic2Icon />
          </div>
          <div className="flex min-w-0 flex-col">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-xl font-semibold tracking-tight">
                {name || agent.name}
              </h1>
              <Badge variant={statusVariant(status)}>
                {statusLabel(status)}
              </Badge>
            </div>
            <span className="text-xs text-muted-foreground">
              {voiceName(voiceId)} · {languageName(language)}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {status === "active" ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={saving}
              onClick={() => void commitSave("paused")}
            >
              <PauseIcon data-icon="inline-start" />
              Pause
            </Button>
          ) : (
            <Button
              type="button"
              size="sm"
              disabled={saving}
              onClick={() => void commitSave("active")}
            >
              {saving ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <RocketIcon data-icon="inline-start" />
              )}
              {status === "paused" ? "Resume & Deploy" : "Deploy agent"}
            </Button>
          )}
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={deleting}
              >
                <Trash2Icon data-icon="inline-start" />
                Delete
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete {name}?</AlertDialogTitle>
                <AlertDialogDescription>
                  This permanently deletes the agent and its test or live
                  conversation history. Embedded widgets using it will stop
                  responding.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction variant="destructive" onClick={remove}>
                  Delete agent
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Action needed</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <div className="grid gap-6 lg:grid-cols-12 items-start">
        <Card className="lg:col-span-7">
          <Tabs
            value={activeTab}
            onValueChange={setActiveTab}
            className="flex flex-col"
          >
            <CardHeader className="border-b pb-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle>Agent configuration</CardTitle>
                  <CardDescription>
                    Edit behavior, voice settings, or website deployment.
                  </CardDescription>
                </div>
                <TabsList>
                  <TabsTrigger value="profile">Profile</TabsTrigger>
                  <TabsTrigger value="voice">Voice</TabsTrigger>
                  <TabsTrigger value="deploy">Deploy</TabsTrigger>
                </TabsList>
              </div>
            </CardHeader>
            <CardContent className="pt-6">
              <TabsContent value="profile" className="mt-0">
                <FieldGroup>
                  <label className="grid gap-2 text-sm font-medium">
                    Business name
                    <Input
                      maxLength={100}
                      value={pref.business}
                      onChange={(e) =>
                        setPref({ ...pref, business: e.target.value })
                      }
                    />
                  </label>
                  <Field>
                    <FieldLabel htmlFor="studio-name">Agent name</FieldLabel>
                    <Input
                      id="studio-name"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      maxLength={90}
                      required
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="studio-greeting">
                      Welcome greeting
                    </FieldLabel>
                    <Input
                      id="studio-greeting"
                      value={greeting}
                      onChange={(e) => setGreeting(e.target.value)}
                      maxLength={300}
                      placeholder="Hi! How can I help you today?"
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="studio-instructions">
                      Description &amp; behavior
                    </FieldLabel>
                    <Textarea
                      id="studio-instructions"
                      rows={6}
                      value={instructions}
                      onChange={(e) => setInstructions(e.target.value)}
                      maxLength={10000}
                      placeholder="Describe what this agent knows, its tone, and how it should assist visitors."
                    />
                  </Field>
                  <CallRules {...{ pref, setPref }} />
                </FieldGroup>
              </TabsContent>
              <TabsContent value="voice" className="mt-0">
                <FieldGroup>
                  <VoicePicker
                    voice={voiceId}
                    setVoice={setVoiceId}
                    {...{ language, setLanguage, pref, setPref }}
                  />
                  <Field>
                    <FieldLabel htmlFor="studio-color">
                      Widget accent color
                    </FieldLabel>
                    <div className="flex items-center gap-3">
                      <Input
                        id="studio-color"
                        type="color"
                        value={color}
                        onChange={(e) => setColor(e.target.value)}
                        className="h-9 w-16 p-1"
                      />
                      <span className="font-mono text-xs text-muted-foreground">
                        {color}
                      </span>
                    </div>
                  </Field>
                </FieldGroup>
              </TabsContent>
              <TabsContent value="deploy" className="mt-0">
                <FieldGroup>
                  <Field>
                    <FieldLabel htmlFor="studio-domain">
                      Allowed website domains
                    </FieldLabel>
                    <div className="flex flex-wrap gap-2">
                      <InputGroup className="flex-1">
                        <InputGroupInput
                          id="studio-domain"
                          value={domainInput}
                          onChange={(e) => setDomainInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              addDomain(domainInput);
                            }
                          }}
                          placeholder="example.com"
                        />
                        <InputGroupAddon align="inline-end">
                          <InputGroupButton
                            type="button"
                            onClick={() => addDomain(domainInput)}
                          >
                            Add
                          </InputGroupButton>
                        </InputGroupAddon>
                      </InputGroup>
                      {currentHost && !domains.includes(currentHost) && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => addDomain(currentHost)}
                        >
                          <PlusIcon data-icon="inline-start" />
                          {currentHost}
                        </Button>
                      )}
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {domains.length === 0 ? (
                        <span className="text-xs text-muted-foreground">
                          No domains added yet. Add at least one domain to
                          deploy.
                        </span>
                      ) : (
                        domains.map((d) => (
                          <Badge
                            key={d}
                            variant="secondary"
                            className="flex items-center gap-1 pr-1"
                          >
                            <GlobeIcon data-icon="inline-start" />
                            <span>{d}</span>
                            <button
                              type="button"
                              aria-label={`Remove ${d}`}
                              className="ml-1 rounded p-0.5 hover:bg-muted"
                              onClick={() =>
                                setDomains((prev) =>
                                  prev.filter((item) => item !== d),
                                )
                              }
                            >
                              <XIcon className="size-3" />
                            </button>
                          </Badge>
                        ))
                      )}
                    </div>
                  </Field>
                  <Separator />
                  <div className="flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium">
                        Website embed snippet
                      </span>
                      <CopyButton text={embed} label="Copy script" />
                    </div>
                    <pre className="overflow-x-auto rounded-lg border bg-muted p-3 font-mono text-xs">
                      {embed}
                    </pre>
                  </div>
                  <div className="flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium">
                        Application REST endpoint
                      </span>
                      <CopyButton text={apiEndpoint} label="Copy URL" />
                    </div>
                    <pre className="overflow-x-auto rounded-lg border bg-muted p-3 font-mono text-xs">
                      {`POST ${apiEndpoint}`}
                    </pre>
                  </div>
                </FieldGroup>
              </TabsContent>
            </CardContent>
            <CardFooter className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
              <span className="text-xs text-muted-foreground">
                Save changes before testing a call.
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={saving}
                  onClick={() => void commitSave(status)}
                >
                  {saving && <Spinner data-icon="inline-start" />}
                  Save changes
                </Button>
                {status !== "active" && (
                  <Button
                    type="button"
                    disabled={saving}
                    onClick={() => void commitSave("active")}
                  >
                    <RocketIcon data-icon="inline-start" />
                    Save &amp; Deploy
                  </Button>
                )}
              </div>
            </CardFooter>
          </Tabs>
        </Card>
        <div className="order-first lg:order-last lg:col-span-5">
          <AgentTestPanel
            agentId={agent.id}
            agentName={name}
            greeting={greeting}
            language={language}
            speed={pref.speed}
            dirty={
              name !== agent.name ||
              greeting !== (agent.greeting || "") ||
              instructions !== agent.instructions ||
              language !== agent.language_code ||
              voiceId !== (agent.voice_id || "af_heart") ||
              JSON.stringify(pref) !==
                JSON.stringify({ ...defaults, ...agent.preferences })
            }
          />
        </div>
      </div>
    </motion.div>
  );
}
export function Console() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const [a, u] = await Promise.all([
        api<{ agents: Agent[] }>("/api/console/agents"),
        api<UsageSummary>("/api/console/usage"),
      ]);
      setAgents(a.agents || []);
      setUsage(u);
      setError("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  async function createAgent(data: object) {
    setBusy(true);
    setError("");
    try {
      const created = await api<{ id: string }>(
        "/api/console/agents",
        "POST",
        data,
      );
      setCreateOpen(false);
      await load();
      setSelectedId(created.id);
      toast.success("Voice agent saved as a draft.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const activeAgent = agents.find((a) => a.id === selectedId) ?? null;
  if (activeAgent) {
    return (
      <AgentStudio
        key={activeAgent.id}
        agent={activeAgent}
        onBack={() => setSelectedId(null)}
        onSaved={() => void load()}
        onDeleted={() => {
          setSelectedId(null);
          void load();
        }}
      />
    );
  }
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">
            Voice Agents
          </h1>
          <p className="text-sm text-muted-foreground">
            Choose a voice, rehearse a greeting and take calls on your website.
          </p>
        </div>
        <Dialog
          open={createOpen}
          onOpenChange={(open) => {
            setError("");
            setCreateOpen(open);
          }}
        >
          <DialogTrigger asChild>
            <Button>
              <PlusIcon data-icon="inline-start" />
              Create voice agent
            </Button>
          </DialogTrigger>
          <DialogContent className="flex max-h-[92dvh] flex-col sm:max-w-lg">
            <Builder busy={busy} onCreate={createAgent} error={error} />
          </DialogContent>
        </Dialog>
      </div>
      {usage?.balance && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border bg-card px-4 py-3 text-sm">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <span className="text-muted-foreground">Plan:</span>
              <Badge variant="secondary">{usage.balance.plan_name}</Badge>
            </div>
            <Separator orientation="vertical" className="hidden h-4 sm:block" />
            <div className="flex items-center gap-2">
              <span className="text-muted-foreground">Remaining credits:</span>
              <strong className="font-mono tabular-nums">
                {Number(usage.balance.remaining).toLocaleString()}
              </strong>
            </div>
          </div>
          <Button variant="ghost" size="sm" asChild>
            <Link href="/dashboard/billing">
              Add credits
              <ArrowRightIcon data-icon="inline-end" />
            </Link>
          </Button>
        </div>
      )}
      {error && (
        <Alert variant="destructive">
          <AlertCircleIcon />
          <AlertTitle>Workspace error</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {loading ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          <Skeleton className="h-48 w-full" />
          <Skeleton className="h-48 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : agents.length === 0 ? (
        <Card>
          <CardContent className="py-12">
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <Mic2Icon />
                </EmptyMedia>
                <EmptyTitle>No voice agents yet</EmptyTitle>
                <EmptyDescription>
                  Choose a voice, write a greeting and try a private call.
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button onClick={() => setCreateOpen(true)}>
                  <PlusIcon data-icon="inline-start" />
                  Create voice agent
                </Button>
              </EmptyContent>
            </Empty>
          </CardContent>
        </Card>
      ) : (
        <AnimatePresence>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {agents.map((a, idx) => (
              <motion.div
                key={a.id}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{
                  duration: 0.2,
                  delay: Math.min(idx * 0.03, 0.15),
                  ease: [0.16, 1, 0.3, 1],
                }}
              >
                <Card className="flex h-full flex-col">
                  <CardHeader className="flex flex-row items-start justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="flex size-11 shrink-0 items-center justify-center rounded-xl border bg-muted text-2xl">
                        <Mic2Icon />
                      </div>
                      <div className="flex min-w-0 flex-col">
                        <CardTitle className="truncate text-base">
                          {a.name}
                        </CardTitle>
                        <CardDescription className="text-xs">
                          {voiceName(a.voice_id)} ·{" "}
                          {languageName(a.language_code)}
                        </CardDescription>
                      </div>
                    </div>
                    <Badge variant={statusVariant(a.status)}>
                      {statusLabel(a.status)}
                    </Badge>
                  </CardHeader>
                  <CardContent className="flex-1">
                    <p className="line-clamp-3 text-sm text-muted-foreground">
                      {a.instructions?.trim() ||
                        "No description added yet. Open Studio to define behavior and test live."}
                    </p>
                  </CardContent>
                  <CardFooter className="flex items-center justify-between gap-2 border-t pt-4">
                    <span className="text-xs text-muted-foreground">
                      {a.domains.length > 0
                        ? `${a.domains.length} ${a.domains.length === 1 ? "domain" : "domains"}`
                        : "Not deployed"}
                    </span>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => setSelectedId(a.id)}
                    >
                      <PlayIcon data-icon="inline-start" />
                      Open studio
                    </Button>
                  </CardFooter>
                </Card>
              </motion.div>
            ))}
          </div>
        </AnimatePresence>
      )}
    </div>
  );
}
