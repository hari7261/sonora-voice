"use client";

import { useEffect, useState } from "react";
import { BellIcon } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

type Announcement = {
  id: string;
  title: string;
  content: string;
  created_at: string;
};

export function Announcements() {
  const [items, setItems] = useState<Announcement[]>([]);

  useEffect(() => {
    void fetch("/api/public/announcements", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d) => setItems(d.announcements || []))
      .catch(() => {});
  }, []);

  if (items.length === 0) return null;

  return (
    <div className="flex flex-col gap-3">
      {items.map((a) => (
        <Alert key={a.id}>
          <BellIcon />
          <AlertTitle className="flex items-center justify-between gap-2">
            <span>{a.title}</span>
            <span className="font-mono text-xs font-normal text-muted-foreground">
              {new Date(a.created_at).toLocaleDateString()}
            </span>
          </AlertTitle>
          <AlertDescription className="whitespace-pre-wrap">
            {a.content}
          </AlertDescription>
        </Alert>
      ))}
    </div>
  );
}
