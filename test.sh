#!/usr/bin/env bash

set -uo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
PYTHON="${PYTHON:-.venv/bin/python}"
LOG_FILE="sirah_test_$(date +%Y%m%d_%H%M%S).log"

PASS=0
FAIL=0

redact() {
    sed -E \
      -e 's/(Bearer )[A-Za-z0-9._~+\/=-]+/\1[REDACTED]/Ig' \
      -e 's/((api[_-]?key|token|secret|password)[":= ]+)[^", ]+/\1[REDACTED]/Ig' \
      -e 's#(https?://)[^/@ ]+:[^/@ ]+@#\1[REDACTED]@#g'
}

run_check() {
    local name="$1"
    shift

    echo "===== $name ====="

    if "$@"; then
        echo "[PASS] $name"
        PASS=$((PASS + 1))
    else
        echo "[FAIL] $name"
        FAIL=$((FAIL + 1))
    fi

    echo
}

{
    echo "===== SIRAH RAG LOCAL SMOKE TEST ====="
    date
    echo "Backend URL: $BASE_URL"
    echo "Python: $PYTHON"
    echo

    echo "===== ENVIRONMENT ====="

    if [ -x "$PYTHON" ]; then
        "$PYTHON" --version
        "$PYTHON" -c "import httpx; print('httpx:', httpx.__version__)" \
            || echo "[FAIL] httpx missing from project venv"
    else
        echo "[FAIL] Virtual environment Python not found"
    fi
    echo

    echo "===== HEALTH ====="

    HEALTH=$(curl -sS --max-time 20 "$BASE_URL/health") || HEALTH=""

    if [ -n "$HEALTH" ]; then
        echo "$HEALTH"
        if echo "$HEALTH" | grep -q '"status":"ok"'; then
            echo "[PASS] Backend health"
            PASS=$((PASS + 1))
        else
            echo "[FAIL] Backend health response"
            FAIL=$((FAIL + 1))
        fi
    else
        echo "[FAIL] Backend unreachable"
        FAIL=$((FAIL + 1))
    fi
    echo

    echo "===== SHAMELA MCP SEARCH ====="

    if [ -x "$PYTHON" ]; then
        "$PYTHON" scripts/check_shamela_mcp.py "غزوة بدر"
        RESULT=$?
    else
        RESULT=1
    fi

    if [ "$RESULT" -eq 0 ]; then
        echo "[PASS] Shamela MCP"
        PASS=$((PASS + 1))
    else
        echo "[FAIL] Shamela MCP"
        FAIL=$((FAIL + 1))
    fi
    echo

    echo "===== CHAT API ====="

    CHAT_RESPONSE=$(curl -sS --max-time 180 \
      -w '\nHTTP_STATUS:%{http_code}' \
      -X POST "$BASE_URL/api/v1/chat" \
      -H "Content-Type: application/json" \
      -d '{
        "question": "احكي لي عن غزوة بدر اعتمادا على المصادر واذكر المراجع",
        "language": "ar"
      }') || CHAT_RESPONSE=""

    echo "$CHAT_RESPONSE"

    if echo "$CHAT_RESPONSE" | grep -q 'HTTP_STATUS:200'; then
        echo "[PASS] Chat API"
        PASS=$((PASS + 1))
    else
        echo "[FAIL] Chat API"
        FAIL=$((FAIL + 1))
    fi
    echo

    echo "===== SUMMARY ====="
    echo "Passed: $PASS"
    echo "Failed: $FAIL"

    if [ "$FAIL" -eq 0 ]; then
        echo "RESULT: ALL CHECKS PASSED"
    else
        echo "RESULT: SOME CHECKS FAILED"
    fi

    # Return the aggregate test status from this subshell to the pipeline.
    [ "$FAIL" -eq 0 ]

} 2>&1 | redact | tee "$LOG_FILE"
TEST_STATUS=$?

echo
echo "Test finished. Log saved to: $LOG_FILE"
echo "Review the log for secrets before sharing."

exit "$TEST_STATUS"
