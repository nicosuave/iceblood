# Distributed queries (experimental)

> Experimental: flags, the protocol between coordinator and workers, and the defaults can change in any release. Run the same build on all nodes.

One `iceblood` process, the coordinator, plans a query and lets 2 to 32 `iceblood serve` processes scan, join and group parts of it. Nothing changes without `--distributed`.

## When it helps

Distribution adds CPU and memory that one machine doesn't have, and the network bandwidth of each worker to the object store. With the same cores and memory in one machine, one process is faster: nothing has to be exchanged. Queries that read little stay on the coordinator.

## Setup

Workers and coordinator need:

- the same tables under the same URLs, with credentials for them on every node,
- one exchange directory that all nodes mount, owned and writable only by the user that runs iceblood,
- one token.

On each worker:

```bash
ICEBLOOD_TOKEN=$TOKEN iceblood serve --listen 10.0.0.11:8123 --cert cert.pem --key key.pem \
  --allow-paths --exchange-root /mnt/exchange
```

On the coordinator:

```bash
ICEBLOOD_WORKER_TOKEN=$TOKEN iceblood --stats \
  --distributed https://10.0.0.11:8123,https://10.0.0.12:8123 \
  --exchange-dir /mnt/exchange --worker-writes --replicated-joins \
  "SELECT l_returnflag, count(*) FROM lineitem GROUP BY 1"
```

`--stats` prints `fragments:` lines with the estimated bytes of each plan considered, and the reason when a query stays on one node.

A worker's token allows reading whatever the worker can read, see [Security](server.md#security). Keep workers on a private network.

## How a query is split

- **Scans**: Each worker reads a share of the files, cut between row groups where that evens out the shares ([fragment_cuts.blood](../pkg/engine/fragment_cuts.blood)).
- **Joins**: With `--replicated-joins`, each worker reads small inputs itself. Larger ones are split by ranges of the join key where the files are clustered by it, and otherwise repartitioned by hash, after a semi-join reduction where that pays ([fragment_ranges.blood](../pkg/engine/fragment_ranges.blood), [fragment_sends.blood](../pkg/engine/fragment_sends.blood)).
- **Groupings**: Workers aggregate before rows are exchanged. Groups whose key decides the partition need no second step.
- **Costs**: Every way is priced in bytes decoded, downloaded and moved, and compared with the coordinator alone ([fragments.blood](../pkg/engine/fragments.blood)). `--worker-link-mbps` sets each worker's bandwidth to the object store.
- **Limits**: Workers report their memory and threads, and the coordinator checks a plan against them before it starts. A plan that doesn't fit is replaced by the next cheapest, at last by local execution.

Queries in a transaction, over views with restricted access, with volatile functions, and over uploads or [extension row sources](extensions.md) run on the coordinator.

## Options

| Option | Default | Description |
|---|---|---|
| `--distributed URLS` | off | 2 to 32 comma-separated workers. Their token is `ICEBLOOD_WORKER_TOKEN` |
| `--exchange-dir DIR` | none | The shared directory for exchanged rows |
| `--worker-writes` | off | Workers partition their rows themselves. Needs `--exchange-root` on the workers |
| `--replicated-joins` | off | The planner described above. The tested way to run distributed queries |
| `--worker-link-mbps N` | `250` | Object-store bandwidth of each worker in MB/s, for the costs |
| `--exchange-mb MB` | none | Limit of the bytes that one exchange writes |
| `--exchange-root DIR` (`serve`) | off | Accept exchanges below this directory. Needs `--allow-paths` |

The remaining options that `iceblood --help` lists beside these (chained and adaptive stages, skew handling, join key filters) are less tested, and none has shown a gain in our benchmarks yet.

## Limitations

- A worker that fails ends the query, unless `--retry-exchange` is set.
- Only `SELECT` is distributed. `INSERT`, `CREATE TABLE AS` and other writes run on the coordinator, including the query that they read.
- If the coordinator is killed, the query is lost and its files stay in the exchange directory.
- Exchanges go through the shared directory. Put it on fast storage.
- With `--replicated-joins`, `ORDER BY ... LIMIT` over a plain scan, and `COUNT(DISTINCT)` without `GROUP BY`, run on the coordinator. Without it, workers send their own top rows or their distinct values, and the coordinator merges them.
- Tested with two and four workers and up to 10 GB of data, not yet on a cluster of separate machines.
