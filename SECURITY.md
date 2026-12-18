# Security policy

## Reporting a vulnerability

Please report security issues privately instead of opening a public issue:

- open a private advisory: repository **Security** tab -> **Report a vulnerability**;
- or contact the maintainer on GitHub: [@AlekPet](https://github.com/AlekPet).

You should get an acknowledgement as soon as possible, usually within a few
days. Please include the version or commit, the ComfyUI version, and the exact
request or workflow that reproduces the problem.

## Network exposure

ComfyUI does not authenticate HTTP routes registered by custom nodes, and
several nodes in this pack execute code or touch the filesystem. Treat any
ComfyUI instance with this pack installed as a remote code execution service:

- keep the default loopback bind (`--listen 127.0.0.1`);
- expose it to other machines only through an SSH tunnel, a VPN, or a reverse
  proxy that enforces authentication (for example nginx `auth_basic`, Caddy
  `basic_auth`, Cloudflare Access);
- with Docker, publish the port on loopback only: `-p 127.0.0.1:8188:8188`;
- never port-forward ComfyUI directly to the internet.

## IDENode

`IDENode` runs Python/JavaScript from the workflow and provides a code manager
(`/alekpet/ide_node_*` routes) that reads, writes, renames and deletes files in
`web_alekpet_nodes/lib/idenode/codes`.

Version 1.3.1 fixes a path traversal (CWE-22) in the code manager: `language`
and file names are validated against the existing language folders and every
resolved path must stay inside the codes directory. Versions before 1.3.1 let
an unauthenticated client delete, overwrite and list files outside that
directory. Update to 1.3.1 or later.

## Acknowledgements

- Livio Victoriano ([@Gammaeater](https://github.com/Gammaeater)) reported the
  IDENode code manager path traversal (CWE-22), fixed in 1.3.1.

## Supported versions

Security fixes are released for the latest version on the default branch. Run
`git pull` (or update through ComfyUI-Manager) to stay current.
