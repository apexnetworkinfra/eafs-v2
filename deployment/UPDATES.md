# Updating the VPS from GitHub

The VPS fetches new builds from the private GitHub repo itself; no laptop download or upload.

| Part | How | Command |
| --- | --- | --- |
| Admin website `attendance.grazetech.in` | Automatic every 10 minutes (systemd timer) | `sudo eafs-update web` to run now |
| Employee APK `attendance.grazetech.in/download/grazetech-workforce.apk` | Automatic, with the website | — |
| Admin APK `attendance.grazetech.in/download/grazetech-workforce-admin.apk` | Automatic, with the website | — |
| Backend API | When you choose (about 1 minute downtime, may upgrade the database) | `sudo eafs-update backend` |
| The updater itself | When told to | `sudo eafs-update self` |
| What is installed | — | `sudo eafs-update status` |

`eafs-update backend` takes an encrypted backup, verifies the bundle checksum, refuses to run if
`compose.production.yaml` changed (that needs a reviewed manual deployment), builds the new image while
the current one keeps running, upgrades the database in one transaction, and rolls code and image back
automatically if the health check fails.

## One-time setup

1. On GitHub: **Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token**.
   Name `vps-updater`, expiry 1 year, **Repository access: Only select repositories > eafs-v2**,
   **Permissions > Repository > Contents: Read-only**. Copy the token (it starts with `github_pat_`).
2. On the VPS, run the setup block from the deployment notes (saves the token for root only, installs
   `/usr/local/bin/eafs-update`, enables the 10-minute timer, runs the first website update).

When the token expires, create a new one and save it again with:

```bash
sudo sh -c 'read -rs -p "Paste the GitHub token: " T; echo; umask 077; printf %s "$T" > /etc/grazetech-workforce/github-token'
```

Logs: `sudo journalctl -u eafs-web-update --since today`
