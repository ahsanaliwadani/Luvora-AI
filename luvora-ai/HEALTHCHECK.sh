#!/usr/bin/env bash
# Luvora AI — Health Check Script
set -euo pipefail

APP_URL="${HEALTHCHECK_URL:-http://127.0.0.1:8000/api/health}"
AI_URL="${AI_HEALTHCHECK_URL:-http://127.0.0.1:8000/api/health/ai}"

echo "=== Luvora AI Health Check ==="
echo "Architecture: $(uname -m)"
echo "Memory:"
free -m | awk 'NR<=2{print "  " $0}'
echo "Disk:"
df -h . | awk 'NR<=2{print "  " $0}'

echo -n "API Health (${APP_URL}): "
if curl -fsS --max-time 8 "${APP_URL}"; then
  echo ""
else
  echo "FAILED"
  exit 1
fi

echo -n "AI Engine Health (${AI_URL}): "
if curl -fsS --max-time 8 "${AI_URL}"; then
  echo ""
else
  echo "UNREACHABLE"
fi
