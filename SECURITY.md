# Security

BotHub v0.1 is intended for trusted local operators. Both server and agent
bind to loopback; deploy through authenticated SSH forwarding if remote access
is needed. Treat configuration files and local service metadata as private.
Use non-root accounts. Do not submit real deployment details in public issues.

Report suspected vulnerabilities privately through the repository's private
vulnerability reporting feature if available, or request a private contact
through a general issue without posting exploit or sensitive data.

No process command lines, arbitrary file reads, credentials, or service
mutation controls are part of the public interface.
