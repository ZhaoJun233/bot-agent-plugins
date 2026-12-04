# Security and privacy

English | [简体中文](SECURITY.md)

Plugins run in process with full .NET code trust. **There is no sandbox.** Permissions are descriptive declarations, not access control. SHA256 detects changed bytes only when the index/manifest is independently trusted. HTTPS and a public source link do not establish publisher trust.

Review source and build provenance, pin a specific catalog revision when practical, inspect the full manifest, keep rollback copies, and enable only the intended plugin. New community plugins are disabled by default; capable hosts hot-apply activation while compatibility hosts require a restart (the host operation receipt is authoritative). Never enable code merely because it appears in a catalog. This project does not perform production deployment.

Installable ZIPs may contain only compiled plugin assemblies, declared `SharedContracts` DLLs (such as `Media`, `Profiles`, or `Quota`), and validated static `web/` sandbox UI assets. Never include `BotAgent.Core.dll`, `BotAgent.Plugin.Contracts.dll`, source code, secrets, chat logs, member profiles, personal identifiers, install hooks, build scripts, or post-install commands. Checked-in maintainer tools run only during development/CI and are never distributed in plugin ZIPs.

Report vulnerabilities using GitHub's private vulnerability reporting if available. Do not post sensitive material to a public issue. If private reporting is unavailable, open a minimal issue requesting a private channel without disclosing exploit secrets, private messages or personal data. Public reproductions must use synthetic data only.
