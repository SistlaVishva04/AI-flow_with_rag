import { createClient } from "@supabase/supabase-js";

declare global {
  interface Window {
    aiFlowSupabase?: { url: string; anonKey: string };
  }
}

const config = window.aiFlowSupabase;

export const supabase = createClient(
  config?.url ?? import.meta.env.VITE_SUPABASE_URL!,
  config?.anonKey ?? import.meta.env.VITE_SUPABASE_ANON_KEY!
);
