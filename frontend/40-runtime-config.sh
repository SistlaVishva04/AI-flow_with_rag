#!/bin/sh
set -eu

: "${VITE_SUPABASE_URL:?Missing public Supabase URL}"
: "${VITE_SUPABASE_ANON_KEY:?Missing public Supabase anon key}"

# Base64 confines each value to a safe alphabet inside the JavaScript string.
encode() {
    printf '%s' "$1" | base64 | tr -d '\r\n'
}

public_dir=/usr/share/nginx/html
printf 'window.aiFlowSupabase = {url: atob("%s"), anonKey: atob("%s")};\n' \
    "$(encode "$VITE_SUPABASE_URL")" "$(encode "$VITE_SUPABASE_ANON_KEY")" \
    > "$public_dir/runtime-config.js"
