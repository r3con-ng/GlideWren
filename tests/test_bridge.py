import sys
import tempfile
import time
from pathlib import Path
import unittest
from glidewren.workspace import Project, ROOT, Problem

try:
    from glidewren.bridge import server, Verifier
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    server = None


@unittest.skipUnless(server, "install MCP dependencies")
class Adapter(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = self.dir / "project"
        self.root.mkdir()
        (self.root / "readme").write_text("example")
        self.project = Project(self.root)

    async def test_stdio(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "glidewren", "mcp", str(self.root)],
            cwd=str(ROOT),
        )
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                tools = {x.name for x in (await session.list_tools()).tools}
                self.assertEqual(
                    tools, {"list_files", "read_text", "find_text", "preview_change"}
                )
                result = await session.call_tool("read_text", {"path": "readme"})
                self.assertFalse(result.isError)
                self.assertEqual(result.structuredContent["text"], "example")
                result = await session.call_tool(
                    "preview_change", {"path": "readme", "old": "example", "new": "new"}
                )
                self.assertFalse(result.isError)
                self.assertEqual((self.root / "readme").read_text(), "example")

    async def test_gateway(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (self.dir / "pub.pem").write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        config = self.dir / "access.toml"
        config.write_text(f"""project = "{self.root}"
issuer = "https://issuer.example.org/"
resource = "https://resource.example.org/mcp"
subject = "owner"
client_id = "desktop"
public_key = "pub.pem"
""")
        verify = Verifier(config, self.project)
        now = int(time.time())
        claims = dict(
            iss=verify.issuer,
            aud=verify.audience,
            sub="owner",
            client_id="desktop",
            iat=now,
            exp=now + 300,
            scope="glidewren.read",
        )

        def token(**overrides):
            return jwt.encode({**claims, **overrides}, key, algorithm="RS256")

        self.assertIsNotNone(await verify.verify_token(token()))
        for args in [
            dict(sub="other"),
            dict(client_id="other"),
            dict(exp=now - 1),
            dict(aud="wrong"),
            dict(scope="other"),
            dict(exp=now + 9999),
        ]:
            self.assertIsNone(await verify.verify_token(token(**args)))
        with self.assertRaises(Problem):
            server(self.project, True, config)
        app = server(self.project, False, config)
        self.assertEqual(len(await app.list_tools()), 4)
        from starlette.testclient import TestClient

        with TestClient(
            app.streamable_http_app(), base_url="http://127.0.0.1:8769"
        ) as client:
            payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            self.assertEqual(client.post("/mcp", json=payload).status_code, 401)
            headers = {
                "Authorization": "Bearer " + token(),
                "Accept": "application/json, text/event-stream",
            }
            self.assertEqual(
                client.post("/mcp", headers=headers, json=payload).status_code, 200
            )
            config.unlink()
            self.assertEqual(
                client.post("/mcp", headers=headers, json=payload).status_code, 401
            )
        self.assertIsNone(await verify.verify_token(token()))
