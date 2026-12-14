# FAQ

**I lost my password or my 2FA phone.**
On the sign-in page click *Forgot password or cannot sign in?*. You get a code; the admin runs
`docker exec -it $(docker ps -qf label=com.docker.compose.service=platform) python -m app.cli reset-account <code>`
and gives you a temporary password.

**Can I use it without a domain?**
Yes. In your own network it works on `http://<ip>`. For access from outside you need a domain
for HTTPS, or a reverse proxy.

**How do I change the language?**
Account menu (top right) → Language. The default for the installation is under
*Admin → Overview → Branding*.

**Does it work on a Raspberry Pi?**
The core runs on arm64, but office, faces and media transcoding need a stronger machine.

**Why is the update button missing?**
Either the installation is managed by ClusterForge (update there), the quick start is used
(`docker compose pull`), or the install script has not been run since self-update was added
(run it once more).

**Where are the logs?**
`docker compose logs platform` in `/opt/platform/src/infra/single` (with
`--env-file /opt/platform/.env`), and *Admin → Jobs* for background jobs.

**How do I report a bug or a security problem?**
Bugs: a GitHub issue with the template. Security problems: privately, see
[SECURITY.md](https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/blob/main/SECURITY.md).

**What is the licence?**
The [GNU Affero General Public License v3.0](https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/blob/HEAD/LICENSE).
Use it, change it and share it freely; if you offer a changed version to others over a network,
offer them its source code too.
