# ClamAV — the §9 virus scan

SPEC §9: *"Run a virus scan (ClamAV) before the file is accessible to staff."*

**Required in production. Optional in development, and "optional" means the app runs, not that
uploads pass** (phase-7 Q7 / D15). With no scanner configured, `services/virusscan.NullScanner`
reports an error, every uploaded asset stays `virus_scan_status = pending`, and the §9 gate refuses
`pending` — so a box whose `VIRUS_SCAN_ENABLED` was never set **serves nothing** rather than serving
unscanned bytes. That is the intended failure direction. The visible symptom is an order carrying a
customer image that cannot generate production files and cannot advance to `in_production`, both
refused with `virusscan.pending`.

## Install (Debian/Ubuntu)

```bash
sudo apt-get install -y clamav clamav-daemon
sudo systemctl enable --now clamav-freshclam   # signature updates; run first
sudo systemctl enable --now clamav-daemon
```

`clamav-freshclam` must have downloaded a signature database at least once before `clamav-daemon`
will start. On a fresh box that is a few minutes; `sudo journalctl -u clamav-freshclam -f` shows it.

## Configure

`/etc/clamav/clamd.conf`:

```
LocalSocket /run/clamav/clamd.ctl
StreamMaxLength 64M
```

**`StreamMaxLength` is not optional.** Its default is 25 MB and §9's upload cap is 50 MB
(`upload.max_bytes`), so every large-but-legitimate print file would come back
`INSTREAM size limit exceeded` and stay `pending` forever. `ClamdScanner` reports that answer as its
own non-retryable reason (`stream_size_limit_exceeded`) precisely so this shows up in the logs as a
configuration problem rather than as a mysterious retry loop. Keep it comfortably above whatever
`upload.max_bytes` is set to.

The application user must be able to read the socket:

```bash
sudo usermod -aG clamav nibras
```

Then in `backend/.env`:

```
VIRUS_SCAN_ENABLED=true
VIRUS_SCAN_SOCKET=/run/clamav/clamd.ctl
```

## Wire it to the worker

Scanning runs in the RQ worker, never on the request path, so `deploy/nibras-worker.service` is the
unit that needs clamd up. Add to its `[Unit]` section:

```
After=network.target redis-server.service postgresql.service clamav-daemon.service
Wants=clamav-daemon.service
```

The API does not need clamd to start — a scan that cannot run leaves the asset `pending`, which is
refused downstream rather than crashing anything.

## Verify

```bash
sudo systemctl status clamav-daemon
curl -s localhost:8000/health | python3 -m json.tool
```

`/health` reports `virus_scan: {"status": "up", "critical": false}` when clamd answers `PING`. The
key is **absent** when `VIRUS_SCAN_ENABLED` is false — a scanner this deployment does not run is not
a dependency it has. It is non-critical because an unreachable clamd degrades the shop (uploads
queue up as `pending`) without stopping it serving.

End to end, with the harmless industry-standard test signature:

```bash
printf 'X5O!P%%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > /tmp/eicar.txt
clamdscan --stream /tmp/eicar.txt   # expect: Eicar-Test-Signature FOUND
rm /tmp/eicar.txt
```

An asset that scans `infected` is **moved out of the public `assets/` prefix** to `quarantine/`,
which `app.main` does not serve, and the row keeps pointing at it so an operator can still see what
was uploaded. Nothing deletes it; pruning quarantine is a manual decision.

## Signature updates

`clamav-freshclam` runs as a daemon and updates on its own schedule (12 checks/day by default). No
cron entry is needed. Check it with `sudo systemctl status clamav-freshclam`; a box whose signatures
have gone stale is scanning, but against an old database.
