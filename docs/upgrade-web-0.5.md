# Upgrade the wispsy.tech web publisher to 0.5.0

Schedule this separately from transferring the remaining notebook. The paths
below are for the wheel-based Oracle installation originally deployed with
`prettynb-web-04.service`, a loopback port of 8002, and
`/var/lib/prettynb-web-04`. Confirm those values against the installed unit
before taking the outage. Use a root shell on the host and keep its output
and the checkpoint private.

## Preflight

```sh
sudo systemctl show prettynb-web-04.service -p FragmentPath -p DropInPaths -p User -p ExecStart
sudo test -r /etc/prettynb-web-04/environment
sudo test -f /var/lib/prettynb-web-04/db.sqlite3
curl --fail --silent --show-error --max-time 7 -H 'Host: wispsy.tech' http://127.0.0.1:8002/healthz
curl --fail --silent --show-error --max-time 7 https://wispsy.tech/healthz
```

Pause the publisher and save its latest local sync receipts. Record the
remote notebook UUID, representative publication UUIDs/revisions, a retained
redirect, a search result, and a published image for post-upgrade comparison.
Use the existing site hostname, service user and credential setup.

Create a fresh versioned virtual environment. Keep the old one available for
rollback.

```sh
sudo /opt/prettynb-web/0.4.0/venv/bin/python -m venv /opt/prettynb-web/0.5.0/venv
sudo /opt/prettynb-web/0.5.0/venv/bin/python -m pip install \
  'prettynb==0.19.0' 'prettynb-web==0.5.0'
sudo /opt/prettynb-web/0.5.0/venv/bin/python -m pip check
sudo /opt/prettynb-web/0.5.0/venv/bin/python -m prettynb_web.install_assets --check
```

## Stopped-site backup and upgrade

Run the following in a root shell, with publisher activity still paused.

```bash
set -euo pipefail
umask 077
site=prettynb-web-04.service
state=/var/lib/prettynb-web-04
checkpoint=$(mktemp -d /var/backups/prettynb-web-05.XXXXXXXX)
dropin=/etc/systemd/system/prettynb-web-04.service.d/50-web-05.conf
test ! -e "$dropin"
systemctl cat "$site" > "$checkpoint/service.txt"
systemctl stop "$site"
if systemctl is-active --quiet "$site"; then exit 1; fi
tar -cpf "$checkpoint/site.tar" -C / \
  var/lib/prettynb-web-04 etc/prettynb-web-04
(cd "$checkpoint" && sha256sum site.tar > SHA256SUMS && sha256sum -c SHA256SUMS)
printf '%s\n' "$checkpoint"
install -d -m 0755 "$(dirname "$dropin")"
cat > "$dropin" <<'UNIT'
[Service]
ExecStart=
ExecStart=/opt/prettynb-web/0.5.0/venv/bin/prettynb-web --workers 4 --port 8002
UNIT
systemctl daemon-reload
systemctl start "$site"
curl --fail --silent --show-error --retry 10 --retry-delay 1 --retry-connrefused \
  --max-time 7 -H 'Host: wispsy.tech' http://127.0.0.1:8002/healthz
curl --fail --silent --show-error --max-time 7 https://wispsy.tech/healthz
curl --fail --silent --show-error --max-time 7 https://wispsy.tech/n -o /dev/null
```

First startup migrates the database and writes a separate SQLite backup receipt
under `$state/migration-backups`. It can take longer to serve the first public
index request while it verifies existing blobs and builds derivatives.
Compare the recorded UUIDs, revisions, redirect, search result and image.
Confirm owner login and that checked capabilities advertise `session-1`.
Keep publication paused until those checks pass.

## Rollback

Use the checkpoint printed during upgrade. Preserve the migrated state for
diagnosis. A rollback restores the catalog and credentials as of the backup.
Any later committed publications must be reconciled before resuming.

```bash
set -euo pipefail
umask 077
checkpoint=/var/backups/prettynb-web-05.REPLACE_WITH_PRINTED_SUFFIX
site=prettynb-web-04.service
state=/var/lib/prettynb-web-04
dropin=/etc/systemd/system/prettynb-web-04.service.d/50-web-05.conf
(cd "$checkpoint" && sha256sum -c SHA256SUMS)
systemctl stop "$site"
if systemctl is-active --quiet "$site"; then exit 1; fi
failed=$(mktemp -d /var/lib/prettynb-web-05-failed.XXXXXXXX)
mv "$state" "$failed/state"
tar -xpf "$checkpoint/site.tar" -C /
rm "$dropin"
systemctl daemon-reload
systemctl start "$site"
curl --fail --silent --show-error --max-time 7 -H 'Host: wispsy.tech' http://127.0.0.1:8002/healthz
curl --fail --silent --show-error --max-time 7 https://wispsy.tech/healthz
```

Recheck owner login, the checked inventory and representative notes. Use the
same environment and state snapshot from the checkpoint.

## Resume the notebook migration separately

Update the local publisher to `prettynb==0.19.0`. Use the existing notebook
and private settings so the local and server identity bindings are preserved.
Review the fresh plan in pages of up to 200. A new renderer fingerprint can
produce planned updates to already published notes. Check the current actions
and remote UUIDs before approving them. Resolve reported conflicts explicitly;
omit `--prune` unless a deletion set has been reviewed and requested.

```sh
prettynb --notebook "$NOTEBOOK" publish plan --mode checked --json --limit 200 --offset 0
prettynb --notebook "$NOTEBOOK" publish begin
prettynb --notebook "$NOTEBOOK" publish stage SESSION_UUID
prettynb --notebook "$NOTEBOOK" publish status SESSION_UUID
prettynb --notebook "$NOTEBOOK" publish commit SESSION_UUID
prettynb --notebook "$NOTEBOOK" remote list --json --limit 200 --offset 0
```

Retain the session UUID and commit receipt. After an interrupted transfer, use
the same UUID and repeat stage. If a commit reply is lost, repeat commit and
compare the returned receipt. Review the next plan without applying changes and
compare the committed page UUIDs, revisions and hashes with the receipt.
