#!/usr/bin/env bash
# Blocks writes that violate mechanically-checkable Hard Rules.
# Exit 2 = deny the tool call and tell Claude why.

input=$(cat)
path=$(echo "$input" | jq -r '.tool_input.file_path // empty')
content=$(echo "$input" | jq -r '.tool_input.content // .tool_input.new_string // empty')

[ -z "$content" ] && exit 0

# Hard Rule 5 — directional Tailwind classes
if [[ "$path" == *.tsx || "$path" == *.jsx || "$path" == *.css ]]; then
  if echo "$content" | grep -Eq '\b(class|className)="[^"]*\b(ml-|mr-|pl-|pr-|left-|right-|text-left|text-right)'; then
    echo "BLOCKED: directional Tailwind class detected. Hard Rule 5 requires logical properties (ms-, me-, ps-, pe-, start-, end-, text-start, text-end)." >&2
    exit 2
  fi
fi

# Money as float in the backend
if [[ "$path" == api/*.py ]]; then
  if echo "$content" | grep -Eq '(price|amount|total|subtotal|fee)[a-z_]*\s*:\s*float'; then
    echo "BLOCKED: money typed as float. Use integer minor units." >&2
    exit 2
  fi
fi

exit 0