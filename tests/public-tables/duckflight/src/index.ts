import { DurableObject } from "cloudflare:workers";

export { Catalog } from "../../../../packaging/cloudflare/src/catalog";

const PORT = 8123;
const START_TIMEOUT_MS = 60_000;

/** One container that runs DuckDB with duckflight, otherwise as in packaging/cloudflare. It starts with the first request and stops after IDLE_SECONDS without one. */
export class Server extends DurableObject<Env> {
  private starting?: Promise<void>;

  async fetch(request: Request): Promise<Response> {
    try {
      const last = this.starting;
      // Of several requests that find the container gone, only the first starts another.
      if (last && (await this.stopped()) && this.starting === last) this.starting = undefined;
      this.starting ??= this.start();
      await this.starting;
    } catch (error) {
      this.starting = undefined;
      console.error("start failed", error);
      return failure(503, "57P03", "the server didn't start");
    }
    // A container's port takes only http.
    const url = new URL(request.url);
    url.protocol = "http:";
    // Workers ask the container for Brotli and decode it here.
    const reply = await this.container.getTcpPort(PORT).fetch(new Request(url, request));
    const headers = new Headers(reply.headers);
    headers.delete("Content-Encoding");
    return new Response(reply.body, { status: reply.status, headers });
  }

  private get container(): Container {
    return this.ctx.container!;
  }

  /** Whether the container has gone since it started. A monitor() that stays open would tell, but keeps the container up. */
  private async stopped(): Promise<boolean> {
    await this.starting;
    if (await this.container.inspect()) return false;
    // `running` stays true until monitor() has seen the end.
    await this.container.monitor().catch(error => console.error("container failed", error));
    return true;
  }

  private async start(): Promise<void> {
    const container = this.container;
    const version = this.env.VERSION.id;
    // A deploy restarts this object but not its container, which would go on with the old image and settings.
    if (container.running && (await container.inspect())?.labels?.version !== version) await container.destroy();
    if (!container.running) {
      container.start({
        image: container.images.duckflight,
        instance: this.env.INSTANCE,
        enableInternet: true,
        labels: { version },
        env: { ICEBLOOD_TOKEN: this.env.ICEBLOOD_TOKEN },
      });
    }
    await container.interceptOutboundHttp("catalog.internal", this.ctx.exports.Catalog({}));
    await container.setInactivityTimeout(Number(this.env.IDLE_SECONDS) * 1000);
    await this.ready();
  }

  private async ready(): Promise<void> {
    const deadline = Date.now() + START_TIMEOUT_MS;
    while (Date.now() < deadline && this.container.running) {
      try {
        const reply = await this.container.getTcpPort(PORT).fetch("http://duckflight/streaming-query", {
          method: "POST",
          headers: { Authorization: `Bearer ${this.env.ICEBLOOD_TOKEN}`, "Content-Type": "application/json" },
          body: '{"query": "SELECT 1"}',
        });
        await reply.body?.cancel();
        if (reply.ok) return;
      } catch {
        // Nothing listens yet.
      }
      await scheduler.wait(100);
    }
    throw new Error("duckflight does not answer");
  }
}

export default {
  // The token is checked here too, so that strangers can't start a container.
  async fetch(request, env): Promise<Response> {
    if (!env.ICEBLOOD_TOKEN) return failure(503, "57P03", "ICEBLOOD_TOKEN isn't set");
    if (!(await same(request.headers.get("Authorization") ?? "", `Bearer ${env.ICEBLOOD_TOKEN}`))) {
      return failure(401, "28000", "a valid token is required", { "WWW-Authenticate": "Bearer" });
    }
    return env.SERVER.getByName("duckflight", { locationHint: "enam" }).fetch(request);
  },
} satisfies ExportedHandler<Env>;

async function same(a: string, b: string): Promise<boolean> {
  const digest = (text: string) => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const [left, right] = await Promise.all([digest(a), digest(b)]);
  return crypto.subtle.timingSafeEqual(left, right);
}

function failure(status: number, sqlstate: string, message: string, headers?: HeadersInit): Response {
  return Response.json({ error: { message, sqlstate } }, { status, headers });
}
