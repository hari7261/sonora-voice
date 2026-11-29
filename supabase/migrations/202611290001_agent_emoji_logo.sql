-- Add emoji logo column for user-friendly voice agent avatars without file uploads.
alter table vachaspati_private.vachaspati_agents
  add column if not exists avatar_emoji text not null default '🎙️';
