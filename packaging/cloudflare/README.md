# iceblood on Cloudflare Containers

A Worker in front of one container that runs [`iceblood serve`](../../docs/server.md):

- **Start and stop**: The first request with the right token starts the container; `IDLE_SECONDS` without a request stop it. All state is in the object store, so nothing is lost.
- **Access**: The Worker compares `Authorization: Bearer <ICEBLOOD_TOKEN>` before it starts anything, and iceblood checks it again. The server is read-only and takes table names only, no paths.
- **Tables**: [init.sql](init.sql) attaches the catalog `google`, 47 of Google's public Iceberg tables: NYC taxi trips, OpenStreetMap, Stack Overflow, and others. The Worker answers as their REST catalog, from [src/tables.json](src/tables.json), at an address that only the container can reach. Data is read from Google's buckets, which need no credentials.

## Deploy

Needs Docker, [Bun](https://bun.sh) or npm, and a Cloudflare account with the Workers Paid plan.

```sh
bun install
openssl rand -hex 32 | tee token | bunx wrangler secret put ICEBLOOD_TOKEN   # creates the Worker
bunx wrangler deploy
curl -H "Authorization: Bearer $(cat token)" https://iceblood-serve.<account>.workers.dev/v1/query \
  -d "SELECT count(*) FROM google.stackoverflow.posts_questions" -o result.arrow
```

Any [client of the server](../../docs/server.md#clients) works over HTTPS: the ADBC driver, MCP at `/mcp`, or HTTP. The PostgreSQL protocol and Arrow Flight SQL don't, since the Worker only passes on HTTP.

A deployment ends the running container, queries included, and the next request starts the new version.

## Settings

| Where | What |
|---|---|
| `ICEBLOOD_VERSION`, `ICEBLOOD_SHA256` in [wrangler.jsonc](wrangler.jsonc) | The [release](https://github.com/nicosuave/iceblood/releases) and the SHA-256 of its `linux-x86_64.tar.gz` |
| `INSTANCE` | [Instance type](https://developers.cloudflare.com/containers/platform-details/limits/). `standard-4` has 4 vCPUs, 12 GiB of memory, and 20 GB of disk for spilling |
| `IDLE_SECONDS` | Seconds without a request until the container stops |
| [init.sql](init.sql) | Catalogs. Credentials come from the Worker's secrets: `wrangler secret put R2_TOKEN`, pass it on in `env` in [src/index.ts](src/index.ts), and read it with `getenv('R2_TOKEN')` |

Cloudflare [bills](https://developers.cloudflare.com/containers/pricing/) memory and disk while the container runs, and CPU as it is used. For `standard-4` that is $0.11 per hour while it waits for requests and $0.40 with all cores busy, beyond what the plan includes.

## Develop

`bunx wrangler dev` runs the Worker and the container locally, with `ICEBLOOD_TOKEN=...` in `.dev.vars`. `bun run check` checks the types.
