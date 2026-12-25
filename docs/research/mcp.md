# Model Context Protocol

As of 25 December 2026. How the protocol works, what of it is final, who supports it, and what iceblood builds on it. [mcp.md](../mcp.md) says how to use the result.

**In short.** Build for revision 2026-07-28, which has no sessions, and keep answering the `initialize` handshake of 2025-11-25 and 2025-06-18, since most clients still start with it. Tasks and skills are extensions with final proposals. The specification of tasks is stable, that of skills is beta. Claude Code supports both, and most other clients one or neither, so every tool also has to work for a client that knows neither.

- [Revisions](#revisions)
- [The current revision](#the-current-revision)
- [Transports](#transports)
- [Tasks](#tasks)
- [Skills](#skills)
- [Authorization](#authorization)
- [Other parts](#other-parts)
- [Client support](#client-support)
- [Design](#design)
- [Deviations and limits](#deviations-and-limits)
- [Tested](#tested)
- [Sources](#sources)

## Revisions

| Revision | State | Handshake | Here |
|---|---|---|---|
| 2026-07-28 | Current, final | None: each request describes itself | Served |
| 2025-11-25 | Final, superseded | `initialize` | Served |
| 2025-06-18 | Final, superseded | `initialize` | Served |
| 2025-03-26 | Final, superseded | `initialize`; batches of messages | A client gets 2025-11-25 offered |
| 2024-11-05 | Final, superseded | `initialize`; HTTP with a separate SSE endpoint | The same |

The draft after 2026-07-28 changes client identification for OAuth and restores some `_meta` fields; the first concerns [clients and providers](#authorization), not this server.

A server may serve both generations on one endpoint. A request whose `_meta` has a protocol version is of the current one, and `initialize` begins an earlier one.

## The current revision

- **Stateless.** No sessions, `initialize`, `ping`, `logging/setLevel`, `GET` stream or resumed streams. Lists may not depend on the connection. State that outlives a call has an explicit handle, such as a task id.
- **Every request describes itself.** `params._meta` has `io.modelcontextprotocol/protocolVersion` and `io.modelcontextprotocol/clientCapabilities`; without them the answer is `-32602`. `clientInfo` is optional, and a server may not insist on it.
- **`server/discover`** is mandatory: supported versions, capabilities, instructions.
- **Every result has a `resultType`**: `complete`, `input_required` or, with tasks, `task`. Lists and `resources/read` also say how long they may be kept (`ttlMs`) and by whom (`cacheScope`).
- **Errors.** `-32020` headers contradict the body, `-32021` the client lacks a capability that the request needs, `-32022` unsupported version, with those supported. Unknown tools, resources, cursors and tasks are `-32602`. What goes wrong inside a tool is a result with `isError`, so that the model reads it and can try again.
- **Structured results.** `structuredContent` has to match the tool's `outputSchema`, and the same JSON should be there as text for clients that show only text.
- **`subscriptions/listen`** replaces the `GET` stream and `resources/subscribe`: a request that stays open, whose first message says which of the wanted notifications are honored.
- **Progress** goes to the request's own stream only, for a request that has a `progressToken`. The number must grow with each notification.
- **Questions back to the client** are results of type `input_required`, which the client answers by repeating the request. They replace requests from the server.

Deprecated: roots, sampling, logging, HTTP with SSE, dynamic client registration. None of them is used here.

## Transports

**Streamable HTTP.** One path that takes `POST`. Other methods get 405. The answer is JSON, or a stream of events if the server has something to say before it.

| Rule | Reason |
|---|---|
| `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` repeat what the body says. A missing or different one is 400 with `-32020` | Proxies route and count by headers; one that disagrees with the body could be used to get past them |
| A foreign `Origin` is 403 | A web page may not reach a local server, also not by DNS rebinding |
| An unknown method is 404, an unsupported version 400 | |
| Accepted notifications are 202 without a body | |
| Closing the connection cancels the request | |

Servers on the user's machine should listen on localhost only.

**stdio.** The client starts the server. A line of JSON for each message, UTF-8, nothing else on standard output, logs on standard error. `notifications/cancelled` cancels, and no answer follows. The server ends when standard input closes. A client that knows both generations first tries `server/discover`.

## Tasks

`io.modelcontextprotocol/tasks`. SEP-2663 is final, and its schema of 2026-07-28 is marked stable. It isn't the experimental feature of the same name in 2025-11-25, which was removed: there the client asked for a task, here the server decides.

- A client declares the extension in the capabilities of each request. The server may then answer any `tools/call` with `resultType: "task"`, an id, a status, and how often to ask. It must not to a client that didn't.
- `tasks/get` gives the status, and when it is over the result or error in the same answer. `tasks/cancel` asks for an end. `tasks/update` answers questions of the task. `tasks/list` and `tasks/result` are gone.
- The id has to be found by `tasks/get` before the client learns it, and be hard to guess, as whoever has it can read the result.
- Notifications of a task go to a `subscriptions/listen` with `taskIds`. They are optional; asking works always.
- A failed tool is a *completed* task whose result has `isError`. The status `failed` is for protocol errors.

## Skills

`io.modelcontextprotocol/skills`. SEP-2640 is final since 13 September 2026. The extension's own specification is at the stage beta, so messages may still change.

A skill is a directory with a `SKILL.md`: a name, a description that says when to use it, and instructions. A client shows the model the descriptions and loads the rest on demand, so a server can go into detail without spending context on it in every conversation. That is the difference from the server's `instructions`, which are always loaded, and from prompts, which a person picks.

- `skills/list` and `skills/get` give for each skill its URI (`skill://name/SKILL.md`), its front matter, and all of its files with SHA-256 and size. The files are read with `resources/read`.
- The digests let a client ask the user once for each version. Claude Code does.
- At most 512 files and 16 MiB for a skill.
- Skills are instructions of the server's author, not of the user. Clients are told to treat them as such, and a skill grants no rights.

## Authorization

OAuth 2.1 is a SHOULD for HTTP and doesn't apply to stdio, where credentials come from the environment. A server may use a scheme of its own, and the static `ICEBLOOD_TOKEN` is one. Connectors of claude.ai [sign in with OAuth](https://claude.com/docs/connectors/building/authentication), so `iceblood serve` can be a resource server too. It isn't an authorization server.

| Requirement | iceblood |
|---|---|
| Protected resource metadata (RFC 9728), a MUST | At `/.well-known/oauth-protected-resource` and with `/mcp` behind it. claude.ai uses the first authorization server, and `resource` has to be the URL that the user entered |
| 401 with `WWW-Authenticate: Bearer resource_metadata=…` | Yes, with `scope` |
| Audience validation (RFC 8707), a MUST | `aud` has to contain the public address of `/mcp` or an `--oauth-audience` |
| Insufficient scope: 403 with `error`, `scope`, `resource_metadata` | Yes. `scope` lists all that are needed, as clients replace their token |
| Token types | JWTs (RFC 9068), also those that Keycloak and Entra ID type as `JWT`. No introspection (RFC 7662), which would need a secret and a request for each token |
| Authorization server metadata | RFC 8414, then OpenID Connect discovery, only for `jwks_uri`. `issuer` has to match |

- **Scopes in the 401**: the specification suggests the fewest scopes at first and more with a 403. iceblood names both if the server allows changes: a client that registers itself with Keycloak is limited to the scopes it named then, and its later request for `iceblood.write` fails with `invalid_scope`.
- **Missing `sub`**: RFC 9068 requires it, but Keycloak 26 leaves it out of tokens requested without `openid` by clients that name their scopes. The session (`sid`) then owns the tasks, or the token itself.
- **Registration** is between the client and the provider. claude.ai uses a client ID metadata document if the provider announces them, then dynamic registration, then an ID entered by hand.

## Other parts

| Part | State | Decision |
|---|---|---|
| Resource templates | Final | Tables and notebooks have URIs |
| Prompts | Final | None. A skill does the same and is found by the model itself |
| MCP Apps (`io.modelcontextprotocol/ui`) | Final extension | Later: a chart of a notebook could be shown in the client |
| Events (SEP-3415) | Final proposal, beta specification | Not needed: nothing here happens by itself |
| Completion of arguments | Final | Not needed: `list_tables` gives the names |

## Client support

By the clients' documentation and the extensions' lists of implementations, December 2026.

| Client | 2026-07-28 | Tasks | Skills |
|---|---|---|---|
| Claude Code | Yes, since 2.1.323, falls back | Since 2.1.304 | Beta, since 2.1.331; asks once per version |
| Claude on the web | Yes | Yes | Beta |
| Claude Desktop | Falls back | No | No |
| VS Code Copilot | | No | On by default since 1.147 |
| Cursor | | No | No |
| ChatGPT, Codex | | No | Partly, or planned |
| Kiro, Glean, Paperclip, Docker Agent | | Yes | Yes |
| OpenCode | | | Yes |
| MCP Inspector, MCPJam | Yes | Yes | Yes |

An empty field means that no statement was found. Of the SDKs, those for TypeScript, C#, Rust, Ruby and Swift have both extensions, the Python one skills only, FastMCP both.

So: a call of a client without tasks stays open until it is done, with progress if the client wants it. Skills are listed as ordinary resources too, and what a model must know is in `instructions` and in the descriptions of the tools.

## Design

**One layer.** [pkg/mcp](../../pkg/mcp) has the protocol without any input or output: it reads a message and says what to do. [pkg/server](../../pkg/server/agent.blood) has the tools and both transports. `iceblood serve` offers them at `/mcp`, and `iceblood mcp` over stdio, with the same engine processes behind both: a statement that crashes its engine or exceeds its memory is a failed call, not the end of the server. The notebook is no server of its own. It is five more tools of the same one, on a directory that `--notebooks` names. The notebook window already looks for changes from outside, so edits appear in it.

**Rights.** Tools go through the same engines with the same options as `/v1/query`. Without `--allow-writes` tables can't change, and `execute` isn't offered. Without `--allow-paths` a statement names only tables. `query` refuses statements that change something on a server with writes too, so a client can let `query` run unasked and ask for `execute`. `--notebooks` is the permission to change files in that directory and nowhere else: paths can't leave it, not by symbolic links either.

**Long calls.** Each call is a query with a turn in the server's line, on a thread of its own. If it takes over 5 s and the client declares tasks, the request is answered with a task and the call goes on. Otherwise the request stays open. A result waits an hour, and at most 256 are kept, in memory: a restart loses them. Cancelling a task, a request or a connection stops the engine's work.

**Small results.** A model reads a result into its context, so 100 rows are the default and about 64 KB the limit. A query without a `LIMIT` gets one of a row more than wanted, which lets the planner stop early and tells whether there is more.

**Notebooks are edited by cell, not as text.** Edits name cells by the numbers they had when read, together with the file's version. An outdated version is refused, so nobody's changes are lost. What doesn't read back as the same cells is refused as well.

## Deviations and limits

- **Disconnects cancel for earlier revisions too.** 2025-11-25 says that a closed connection should not be taken as cancelling. There the client could resume the stream; this server has nothing to resume, so nobody could get the result.
- **`initialize` isn't checked over HTTP.** Without sessions the server can't know whether a client sent it. It changes no answer.
- **Lists have no pages.** They are shorter than a page. `list_tables` cuts at 2,000 names and says so.
- **Long-lived `subscriptions/listen`.** Over HTTP it ends after 10 minutes, or when all its tasks are over. The client can ask again.
- **No task survives the server.** One that did would need a place to keep results; `CREATE TABLE AS` is that place.

## Tested

The protocol's own suite, `@modelcontextprotocol/conformance` 0.2.0, passes in its scenarios for tools, resources, headers, DNS rebinding, `initialize`, parallel streams, and all of skills. What fails in the others needs prompts or tools made for the test. For tasks a proxy gave the names of the test's tools to `query`; what then still failed also needed a tool that iceblood has no counterpart for. The TypeScript SDK 2.6.0 in both generations and the Python SDK 2.4.1 list tools and run queries over both transports. Claude Code 2.1.358 connects over stdio; tasks and skills weren't tried in it with a model.

[tests/mcp](../../tests/mcp) has the checks that run on every pull request.

## Sources

- Specification: [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28), [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25), [2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18), and the draft, read in full in [modelcontextprotocol/modelcontextprotocol](https://github.com/modelcontextprotocol/modelcontextprotocol)
- Tasks: SEP-2663 in that repository, [modelcontextprotocol/ext-tasks](https://github.com/modelcontextprotocol/ext-tasks)
- Skills: SEP-2640 there, [modelcontextprotocol/ext-skills](https://github.com/modelcontextprotocol/ext-skills), with its list of implementations
- Results that ask back: SEP-2322. Events: SEP-3415
- [Claude Code: MCP](https://code.claude.com/docs/en/mcp)
- [@modelcontextprotocol/conformance](https://www.npmjs.com/package/@modelcontextprotocol/conformance), the project's own tests of servers
