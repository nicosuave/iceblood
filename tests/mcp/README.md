# Model Context Protocol

`check.py ICEBLOOD` talks to `iceblood mcp` over its standard input and output and to `/mcp` of `iceblood serve`, in the
current revision of the protocol and in 2025-11-25: tools and their schemas, errors, rights, resources, skills and their
digests, tasks, progress, cancelling, notebooks and the ways out of their directory, HTTP headers, origins, and clients that
leave. It needs nothing but Python and takes under a minute. `tests/quick.sh` runs it.

`oauth.py ICEBLOOD` has an identity provider of its own and asks `/mcp` with its access tokens: signatures, issuers, audiences,
times, scopes, tasks of others, and providers that are down, lie, or change their keys (`--slow`, half a minute). It needs
`openssl`, takes 6 s, and is in `quick.sh` too. Signing in was tried by hand against Keycloak 26.4.7 with the client of the
TypeScript SDK.

`hostile.py ICEBLOOD SEED SECONDS [CLIENTS] [kill]` sends `/mcp` right, broken and huge messages, bad HTTP, writes, tasks that are
cancelled or forgotten, and clients that leave at any moment, all at once. Right requests get right answers, others are answered at
once, each write's outcome is reported truthfully, and memory, files and work don't grow. `kill` ends engines at random as well.
`pipe.py ICEBLOOD SEED SECONDS [CLIENTS]` does the like over standard input and output: each request is answered once, and the program
ends with its client. `quick.sh` has a short run of both.

The protocol's own tests run against a server too:

```sh
iceblood serve --folder tables --listen 127.0.0.1:8123 &
npx @modelcontextprotocol/conformance server --url http://127.0.0.1:8123/mcp
```

Many of its scenarios need a server with tools made for the test (`test_simple_text` and others), or prompts, and fail here
for that reason.
