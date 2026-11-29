import { NextRequest } from "next/server";
import { database } from "@/lib/server/db";
import { apiError, readJson, safeOrigin, userWorkspace, validUuid } from "@/lib/server/platform";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const S = "vachaspati_private";

export type NotificationSourceType = "announcement" | "incident";

export type NotificationRow = {
  id: string;
  key: string;
  source_type: NotificationSourceType;
  title: string;
  content: string;
  category: string;
  status: string;
  created_at: string;
  updated_at: string;
  read: boolean;
  read_at: string | null;
};

async function fetchNotificationsForUser(userId: string) {
  const pool = database();
  const [listResult, countResult] = await Promise.all([
    pool.query<NotificationRow>(
      `select
         n.id,
         n.source_type || ':' || n.id::text as key,
         n.source_type,
         n.title,
         n.content,
         n.category,
         n.status,
         n.created_at,
         n.updated_at,
         (r.read_at is not null) as read,
         r.read_at
       from (
         select
           a.id,
           'announcement'::text as source_type,
           a.title,
           a.content,
           a.audience as category,
           'published'::text as status,
           a.created_at,
           a.updated_at
         from ${S}.vachaspati_announcements a
         where a.published = true
         union all
         select
           i.id,
           'incident'::text as source_type,
           i.title,
           i.details as content,
           i.severity as category,
           i.status,
           i.created_at,
           coalesce(i.resolved_at, i.created_at) as updated_at
         from ${S}.vachaspati_service_incidents i
       ) n
       left join ${S}.vachaspati_notification_reads r
         on r.user_id = $1
        and r.source_type = n.source_type
        and r.source_id = n.id
       order by n.created_at desc
       limit 50`,
      [userId]
    ),
    pool.query<{ unread_count: number }>(
      `select (
         (select count(*)::int from ${S}.vachaspati_announcements a
          where a.published = true
            and not exists (
              select 1 from ${S}.vachaspati_notification_reads r
              where r.user_id = $1 and r.source_type = 'announcement' and r.source_id = a.id
            ))
         +
         (select count(*)::int from ${S}.vachaspati_service_incidents i
          where not exists (
            select 1 from ${S}.vachaspati_notification_reads r
            where r.user_id = $1 and r.source_type = 'incident' and r.source_id = i.id
          ))
       ) as unread_count`,
      [userId]
    ),
  ]);

  return {
    notifications: listResult.rows,
    unread_count: Number(countResult.rows[0]?.unread_count ?? 0),
  };
}

export async function GET(req: NextRequest) {
  const ws = await userWorkspace(req);
  if (!ws) return apiError("Unauthorized", 401);
  try {
    const data = await fetchNotificationsForUser(ws.user_id);
    return Response.json(data, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return apiError("Notifications unavailable", 503);
  }
}

export async function POST(req: NextRequest) {
  if (!safeOrigin(req)) return apiError("Invalid origin", 403);
  const ws = await userWorkspace(req);
  if (!ws) return apiError("Unauthorized", 401);

  const body = await readJson(req, 4096);
  if (!body) return apiError("Invalid request", 400);

  const pool = database();
  try {
    if (body.markAll === true) {
      await pool.query(
        `insert into ${S}.vachaspati_notification_reads (user_id, source_type, source_id)
         select $1::uuid, src.source_type, src.id
         from (
           select 'announcement'::text as source_type, a.id
           from ${S}.vachaspati_announcements a
           where a.published = true
           union all
           select 'incident'::text as source_type, i.id
           from ${S}.vachaspati_service_incidents i
         ) src
         on conflict (user_id, source_type, source_id) do nothing`,
        [ws.user_id]
      );
    } else {
      const sourceType = body.sourceType;
      const id = body.id;
      if ((sourceType !== "announcement" && sourceType !== "incident") || !validUuid(id)) {
        return apiError("Valid notification sourceType and id required", 400);
      }

      const exists =
        sourceType === "announcement"
          ? await pool.query(
              `select 1 from ${S}.vachaspati_announcements where id = $1 and published = true`,
              [id]
            )
          : await pool.query(
              `select 1 from ${S}.vachaspati_service_incidents where id = $1`,
              [id]
            );

      if ((exists.rowCount ?? 0) === 0) {
        return apiError("Notification not found", 404);
      }

      await pool.query(
        `insert into ${S}.vachaspati_notification_reads (user_id, source_type, source_id)
         values ($1, $2, $3)
         on conflict (user_id, source_type, source_id) do nothing`,
        [ws.user_id, sourceType, id]
      );
    }

    const updated = await fetchNotificationsForUser(ws.user_id);
    return Response.json(
      { ok: true, unread_count: updated.unread_count },
      { headers: { "Cache-Control": "no-store" } }
    );
  } catch {
    return apiError("Unable to update notification state", 503);
  }
}
