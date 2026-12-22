#!/bin/bash
# Real systemd test of the restart policy in deploy/altura-era5-recent.service, with a stand-in command (no ERA5, no CDS, no network).
# Transient user units named altura-era5-test-*; --collect removes them afterwards, so `systemctl --user --failed` stays empty.
# RestartSec is 2 s here (600 s in the unit); everything else is the unit's policy. Usage: bash tests/systemd_restart_check.sh <scratch dir>
set -u
D="${1:?scratch dir}"; mkdir -p "$D"
cat > "$D/standin.sh" <<'IN'
#!/bin/bash
# $1 = file counting starts, rest = the exit codes of start 1, 2, 3 ...; "kill" = SIGKILL itself (a crash). Starts beyond the list exit 0.
f="$1"; shift; n=$(( $(cat "$f" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$f"
code="${!n:-0}"; echo "start $n -> $code"
[ "$code" = kill ] && kill -9 $$
exit "$code"
IN
chmod +x "$D/standin.sh"
run() {   # name, expected starts, expected final result, exit codes...
  local name="$1" want_starts="$2" want_result="$3"; shift 3
  local u="altura-era5-test-$name-$$"; rm -f "$D/$name.count"
  out=$(systemd-run --user --unit="$u" --collect --wait --quiet \
     -p Restart=on-failure -p RestartSec=2 -p "RestartPreventExitStatus=2 3" -p StartLimitIntervalSec=86400 -p StartLimitBurst=8 \
     "$D/standin.sh" "$D/$name.count" "$@" 2>&1); rc=$?
  starts=$(cat "$D/$name.count"); res=$(echo "$out" | grep -o -E "Result=.*|Main processes terminated with.*" | head -1)
  if [ "$starts" = "$want_starts" ]; then verdict=PASS; else verdict=FAIL; fi
  echo "$verdict  $name: exit codes [$*] -> $starts starts (expected $want_starts), systemd-run rc=$rc (expected: $want_result)"
}
run temporary-then-ok   3 "success"  75 1 0       # 75 and 1 are restarted; the third start succeeds
run crash-then-ok       2 "success"  kill 0       # a SIGKILL (crash / OOM) is restarted
run fatal-2-not-restarted    1 "failed"  2 0     # exit 2: stays failed, not restarted
run failed-months-3-not-restarted 1 "failed" 3 0 # exit 3: stays failed, not restarted
echo "failed or leftover test units: $(systemctl --user list-units --all --no-legend | grep -c altura-era5-test) (expected 0)"
