# MCP clients

Use Python 3.11 or newer with `mcp>=1.28,<2` and `PyJWT[crypto]>=2.10,<3`. The launcher uses the system Python by default. A separate virtual environment can invoke `python -m glidewren` from the repository instead.

## Local clients

Configure a stdio-capable MCP client with an absolute executable and two arguments.

```json
{
  "mcpServers": {
    "glidewren": {
      "command": "/absolute/path/to/GlideWren/glidewren.sh",
      "args": ["mcp", "/absolute/path/to/trusted-project"]
    }
  }
}
```

By default the tools are `list_files`, `read_text`, `find_text` and `preview_change`. Project content returned through any MCP tool becomes available to that client and any provider it uses. Choose the smallest project possible. For local stdio only, the explicit `--allow-tests` option preauthorizes a fixed isolated unittest recipe, adding `run_tests`, `job_status` and `cancel_job`. Use a unique request_id for each new run and the same ID to inspect or retry it. There is one running job at a time and a limit of 32 jobs per session. State ends with the process. Restarting does not resume old tasks.

## Optional OAuth resource server

The HTTP adapter is experimental. It binds to 127.0.0.1 on port 8769 and expects an external OAuth issuer. It does not issue tokens or provide a hosted relay. Put the following configuration outside any shared project. Use your own registered client, issuer, subject, public key and exact project.

```toml
project = "/absolute/path/to/trusted-project"
issuer = "https://issuer.example.org/"
resource = "https://resource.example.org/mcp"
subject = "expected-user-subject"
client_id = "authorized-client"
public_key = "issuer-public.pem"
```

Run `./glidewren.sh mcp /absolute/path/to/trusted-project --gateway /private/path/access.toml` in the foreground. The local route is `/mcp`. The trusted public key must be an RSA public key of at least 2048 bits. Access tokens must use RS256 and carry matching iss, sub, client_id and a single aud, with an iat and exp at most 15 minutes apart and the glidewren.read scope. Removing the config or changing the key revokes subsequent requests. Stop the process to disconnect. No HTTP job execution is supported.

For a remote integration use an approved authenticated private tunnel or a properly managed TLS endpoint with correct issuer discovery and host validation. Preserve the loopback backend's supported host policy. Never expose the raw port directly. A public Git repository does not install a ChatGPT plugin. Full client pairing and internet deployment have not been validated.
