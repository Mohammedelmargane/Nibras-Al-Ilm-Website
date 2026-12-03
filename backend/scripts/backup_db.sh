#!/usr/bin/env bash
# Nightly database backup with rotation (SPEC §1, §16 "scripts/backup_db.sh").
#
#   scripts/backup_db.sh            # dump + rotate
#   scripts/backup_db.sh --check    # dump + rotate, then RESTORE the dump and compare it
#   scripts/backup_db.sh --help
#
# Scheduled by deploy/nibras-backup.timer (02:30 nightly, with --check). The cron equivalent is in
# docs/RUNBOOK.md for a host that prefers cron.
#
# **The target is never guessed.** DATABASE_URL from the environment, else the one in
# backend/.env — the same derivation the Makefile's scratch targets use. With neither, the script
# exits non-zero rather than dumping "whatever postgres was listening". A backup script that picks
# its own database is a backup of the wrong thing.
#
# **--check is the reason this script is worth having.** It restores the dump it has just written
# into a throwaway database, compares it table by table against the source, and drops it. An
# unverified backup is worse than none: it converts "we have no backups" — which someone would
# act on — into "we have backups", which nobody checks until the night it matters. The comparison
# is deliberately one-directional: the source may have MORE rows than the dump (writes landed
# after pg_dump took its snapshot), but never fewer, and never a missing table. That asymmetry is
# what makes the check safe to run against a live database without false alarms.
#
# Custom format (-Fc), not plain SQL: it is compressed, it restores selectively, and pg_restore
# refuses a truncated file instead of replaying half of one.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(dirname -- "$SCRIPT_DIR")"
REPO_ROOT="$(dirname -- "$BACKEND_DIR")"

# Where dumps land. The systemd unit sets /var/backups/nibras; this default keeps the script
# runnable from a checkout without arguments (and `backups/` is git-ignored).
BACKUP_DIR="${BACKUP_DIR:-$REPO_ROOT/backups}"
# How many dumps to keep. Fourteen is two weeks of nightlies — long enough that a corruption
# noticed on a Monday still has a clean Friday behind it.
BACKUP_KEEP="${BACKUP_KEEP:-14}"

usage() {
	sed -n '2,26p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

CHECK=0
case "${1:-}" in
--check) CHECK=1 ;;
--help | -h)
	usage
	exit 0
	;;
"") ;;
*)
	echo "backup_db.sh: unknown argument '$1' (try --help)" >&2
	exit 2
	;;
esac

# --- Resolve the target -------------------------------------------------------------------------

url="${DATABASE_URL:-}"
if [ -z "$url" ] && [ -f "$BACKEND_DIR/.env" ]; then
	url="$(sed -n 's/^DATABASE_URL=//p' "$BACKEND_DIR/.env" | head -n1)"
fi
if [ -z "$url" ]; then
	echo "backup_db.sh: no target database." >&2
	echo "  Set DATABASE_URL, or put it in $BACKEND_DIR/.env (see .env.example)." >&2
	exit 2
fi

# SQLAlchemy's async driver suffix is not a libpq scheme — pg_dump rejects it.
pg_url="${url/+asyncpg/}"
db_name="${pg_url##*/}"
db_name="${db_name%%\?*}"
# The `postgres` maintenance database on the same server, for CREATE/DROP during --check.
maint_url="${pg_url%/*}/postgres"

if [ -z "$db_name" ]; then
	echo "backup_db.sh: could not read a database name out of DATABASE_URL." >&2
	exit 2
fi

# --- Dump ---------------------------------------------------------------------------------------

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dump="$BACKUP_DIR/nibras-$db_name-$stamp.dump"

echo "backup_db.sh: dumping $db_name -> $dump"
# --no-owner/--no-privileges so the dump restores as whatever role runs the restore, which is what
# makes --check (and a restore onto a rebuilt host) work without recreating the original grants.
pg_dump --dbname="$pg_url" --format=custom --no-owner --no-privileges --file="$dump"
echo "backup_db.sh: wrote $(du -h "$dump" | cut -f1)"

# --- Rotate -------------------------------------------------------------------------------------
#
# Keep the newest $BACKUP_KEEP dumps *for this database*, so a scratch-database dump taken by hand
# during a drill cannot evict the production nightlies.
if [ "$BACKUP_KEEP" -gt 0 ]; then
	mapfile -t stale < <(
		find "$BACKUP_DIR" -maxdepth 1 -type f -name "nibras-$db_name-*.dump" -printf '%T@ %p\n' |
			sort -rn | tail -n "+$((BACKUP_KEEP + 1))" | cut -d' ' -f2-
	)
	for old in "${stale[@]:-}"; do
		[ -n "$old" ] || continue
		echo "backup_db.sh: rotating out $(basename "$old")"
		rm -f -- "$old"
	done
fi

[ "$CHECK" -eq 1 ] || exit 0

# --- Restore and compare ------------------------------------------------------------------------

check_db="${db_name}_restorecheck_$$"
check_url="${pg_url%/*}/$check_db"

cleanup() {
	psql --dbname="$maint_url" -v ON_ERROR_STOP=1 -q \
		-c "DROP DATABASE IF EXISTS $check_db WITH (FORCE);" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "backup_db.sh: --check: restoring into $check_db"
# PGOPTIONS, not psql's --set: `client_min_messages` is a server GUC, and --set would define a
# psql variable the server never sees. It drops the "does not exist, skipping" NOTICE, which is the
# expected case here and reads like a problem in a nightly journal entry.
PGOPTIONS="-c client_min_messages=warning" \
	psql --dbname="$maint_url" -v ON_ERROR_STOP=1 -q \
	-c "DROP DATABASE IF EXISTS $check_db WITH (FORCE);"
psql --dbname="$maint_url" -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE $check_db;"
# --exit-on-error: a restore that reports "37 errors ignored" is not a restore.
pg_restore --dbname="$check_url" --no-owner --no-privileges --exit-on-error "$dump"

# The migration the dump was taken at. A restore that lands on a different head than the code
# expects is restorable but not deployable, and this is where that is cheapest to notice.
head_rev="$(psql --dbname="$check_url" -tAc 'SELECT version_num FROM alembic_version' 2>/dev/null || true)"
if [ -z "$head_rev" ]; then
	echo "backup_db.sh: --check FAILED — the restored database has no alembic_version row." >&2
	exit 1
fi
echo "backup_db.sh: --check: restored at migration $head_rev"

tables_sql="SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
mapfile -t restored_tables < <(psql --dbname="$check_url" -tAc "$tables_sql")
mapfile -t source_tables < <(psql --dbname="$pg_url" -tAc "$tables_sql")

if [ "${#restored_tables[@]}" -eq 0 ]; then
	echo "backup_db.sh: --check FAILED — the restored database has no tables." >&2
	exit 1
fi

failures=0
total=0
for table in "${source_tables[@]}"; do
	found=0
	for have in "${restored_tables[@]}"; do
		[ "$have" = "$table" ] && found=1 && break
	done
	if [ "$found" -eq 0 ]; then
		echo "backup_db.sh: --check FAILED — table '$table' is in $db_name and not in the restore." >&2
		failures=$((failures + 1))
		continue
	fi
	src="$(psql --dbname="$pg_url" -tAc "SELECT count(*) FROM \"$table\"")"
	res="$(psql --dbname="$check_url" -tAc "SELECT count(*) FROM \"$table\"")"
	# One-directional: the live source may have gained rows since the snapshot. It may never have
	# fewer than the dump carries — that would mean the dump invented data or the restore dropped it.
	if [ "$res" -gt "$src" ]; then
		echo "backup_db.sh: --check FAILED — '$table': restore has $res rows, source has $src." >&2
		failures=$((failures + 1))
	fi
	total=$((total + res))
done

if [ "$failures" -gt 0 ]; then
	echo "backup_db.sh: --check FAILED with $failures problem(s). The dump at $dump is NOT trusted." >&2
	exit 1
fi

echo "backup_db.sh: --check OK — ${#restored_tables[@]} tables, $total rows restored and verified"
echo "backup_db.sh: dropping $check_db"
