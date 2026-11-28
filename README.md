# SWVPN

SSH SOCKS proxy for macOS, with reconnect monitoring and an optional reverse proxy for a work server.

The Mac listens on `127.0.0.1:9090`. Apps that honor the macOS SOCKS setting use that tunnel. The optional HTTP bridge listens on `127.0.0.1:8118`. A reverse SSH forward lets Claude Code and Codex on a work server use the same exit.

This is an application proxy. It does **not** tunnel every packet or prevent WebRTC, DNS, IPv6, or apps that ignore proxy settings from revealing your address. Safari using the system proxy does not establish that WebRTC is protected. Firefox needs its own proxy configuration if it ignores the system setting. A proxy health check verifies that specific path, not all traffic from the Mac or work server.

## Private configuration

```sh
cp .env.example .env
chmod 600 .env
```

Edit `.env` locally. Replace the example exit addresses and set your network service. Keep `WORKPROXY_ENABLED=no` unless you want the optional work setup. Profile IDs `76` and `87` are labels retained from the original scripts.

Only `.env.example` belongs in Git. `.env` is ignored. The parser accepts literal `KEY=value` lines, quoted values, blank lines, and comments. It does not expand `$VARIABLES`, execute commands, or accept unknown keys. Use quotes around values with spaces. This project does not need API keys or SSH private keys in `.env`.

Keep SSH usernames, addresses, jump hosts, key paths, and Teleport configuration in your local `~/.ssh/config`. Start from [the SSH example](examples/ssh-config.example). Use the fixed aliases `swvpn-exit-76` and `swvpn-exit-87`. Set `WORK_SSH_HOST` to your work SSH alias. Never commit a populated SSH config or a private key.

## Install without connecting

Requires macOS, Python 3.10+, and working SSH access. The optional notification app also needs Apple's Command Line Tools. The work server needs Python 3, curl, and permission for loopback remote forwarding.

First inspect the install in a scratch directory:

```sh
python3 install.py --home /tmp/swvpn-preview --dry-run
python3 install.py --home /tmp/swvpn-preview
```

Choose a fresh preview directory for another rehearsal. When ready for a fresh installation:

```sh
python3 install.py
```

Installation creates user scripts and inactive LaunchAgents. It never loads jobs, starts tunnels, changes proxy settings, installs dependencies, or edits your SSH config. It copies the local `.env` to `~/.config/swvpn/.env` with mode `600`, or copies the placeholder example if no local `.env` exists. Existing installed configuration is preserved. After installation, edit the installed `.env`; changing the checkout's `.env` does not update it.

The installer refuses to overwrite existing scripts or SWVPN/workproxy LaunchAgents. This package has configuration and label changes; it is not an automatic upgrade over a live installation. Keep the current setup intact and compare a staged install before planning a migration.

Add `~/.local/bin` to your shell's PATH if needed. No connection starts at login or reboot. The first `swvpn on` starts the supervisor, checks the tunnel, and requests administrator authorization to change the SOCKS setting for the configured network service.

## Commands

```sh
swvpn config       # Select a profile for the next manual connection
swvpn list
swvpn on
swvpn status
swvpn test
swvpn logs
swvpn off
```

Selecting a profile leaves the current connection running. Apply it with a deliberate disconnect and reconnect. Stop SWVPN before editing its installed configuration.

`off` restores the saved SOCKS state before stopping the Mac tunnel. A stale backup pointing at SWVPN's own stopped listener is restored as disabled. The script checks ownership before stopping SSH processes. It does not manage routes, PF rules, DNS settings, network interfaces, Hiddify, or Firefox preferences. A dropped tunnel can still interrupt proxy-dependent apps while reconnecting. There is no system-wide kill switch.

The supervisor retries SSH and performs traffic checks. Health checks contact the configured endpoints through the proxy; those endpoints see the exit address. Logs and runtime state stay under `~/Library/Application Support/SWVPN` and `~/.swvpn` and are excluded from this repository.

## Optional work proxy

Prepare the HTTP bridge yourself only if you need this feature:

```sh
python3 -m venv ~/.swvpn/http-bridge/venv
~/.swvpn/http-bridge/venv/bin/python -m pip install -r requirements-bridge.txt
```

Configure and verify your work SSH alias. If it uses Teleport, retain its generated SSH configuration. Optional login fallback uses `TELEPORT_PROXY`, `TELEPORT_CLUSTER`, and `TSH_BIN` from the installed `.env`; leave them empty for ordinary SSH. The work SSH transport deliberately removes inherited HTTP/SOCKS proxy environment variables so it can use its own route.

```sh
swvpn on
swvpn work on
swvpn work status
swvpn work test
swvpn work off
```

`swvpn work on` explicitly modifies **the remote user's** `~/.claude/settings.json` and `~/.codex/.env` to set proxy environment variables. It makes a first-use backup of existing files and stores routing metadata in remote `~/.workproxy`. Review these settings before using it with an existing environment. Restart the affected applications to pick up their new environment. An application can still make connections outside those proxy settings.

The first connection allocates a remote loopback port and saves it locally. Recovery reuses that port after a disconnect, backs off between retries, and adopts an existing SSH master without restarting it. It does not renew expired authentication automatically. `work status` requires a successful SSH/curl result and the configured expected exit IPv4 before reporting healthy. Timeout/error text is a failure.

`swvpn work off` stops its tunnel and recovery but leaves the remote application settings pointing at the stopped port. Proxy-dependent requests then fail until you reconnect or explicitly restore the remote settings. It does not prove that every application fails closed. `swvpn off` also stops the work proxy. The idle local HTTP bridge may remain running; its upstream disappears when the SOCKS tunnel stops.

Set `WORKPROXY_ENABLED=yes` to request work setup automatically after `swvpn on`; otherwise start it manually. Only loopback listeners are configured. Keep the SSH server's `GatewayPorts` disabled so it does not widen a remote loopback bind.

## Optional notifications

```sh
swvpn notifier-install
swvpn notify-setup
swvpn notify-test
```

These are explicit actions: building/ad-hoc signing the notification app and requesting macOS notification permission. Without the app, messages are logged and desktop notifications are unavailable. The notification app is not part of the file-only installer.

## Tests and publishing

```sh
python3 -m unittest discover -s tests -v
python3 tools/check_secrets.py
```

Tests mock network mutations and SSH recovery and stage an install in a temporary home. They do not connect, toggle the real proxy, or modify the live setup. They are not a live Safari or network leak test.

Optional local commit/push checks can be enabled with `git config core.hooksPath .githooks`. They scan tracked files, the index, and reachable history for common secret formats, private filenames, personal home paths, email addresses, and unexpected literal IPs. They cannot identify every possible secret.

Before pushing, review `git diff --cached` and `git ls-files`. Keep the repository private. Do not add `.env` with `git add -f`. Do not include logs, state, backups, keys, browser data, incident attachments, or real SSH configuration. If a secret ever enters a commit, ignoring or deleting the file later does not remove it from history; rotate it and clean the history before publishing.
