# Model Context Protocol

`check.py ICEBLOOD` talks to `iceblood mcp` over its standard input and output and to `/mcp` of `iceblood serve`, in the
current revision of the protocol and in 2025-11-25: tools and their schemas, errors, rights, resources, skills and their
digests, tasks, progress, cancelling, notebooks and the ways out of their directory, HTTP headers, origins, and clients that
leave. It needs nothing but Python and takes under a minute. `tests/quick.sh` runs it.

The protocol's own tests run against a server too:

```sh
iceblood serve --folder tables --listen 127.0.0.1:8123 &
npx @modelcontextprotocol/conformance server --url http://127.0.0.1:8123/mcp
```

Many of its scenarios need a server with tools made for the test (`test_simple_text` and others), or prompts, and fail here
for that reason.
