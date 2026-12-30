import { WorkerEntrypoint } from "cloudflare:workers";
import tables from "./tables.json";

const namespaces: Record<string, Record<string, string>> = tables;

/** A read-only Iceberg REST catalog of the tables in tables.json, reachable only from the container. */
export class Catalog extends WorkerEntrypoint<Env> {
  async fetch(request: Request): Promise<Response> {
    if (request.method !== "GET" && request.method !== "HEAD") return missing(405, "UnsupportedOperationException", "the catalog is read-only");
    const url = new URL(request.url);
    const [version, kind, namespace, list, table, ...rest] = url.pathname.split("/").slice(1).map(decodeURIComponent);
    if (version !== "v1" || rest.length > 0) return missing(404, "NotFoundException", "no such route");
    if (kind === "config" && namespace === undefined) return Response.json({ defaults: {}, overrides: {} });
    if (kind !== "namespaces") return missing(404, "NotFoundException", "no such route");
    if (namespace === undefined) {
      const names = url.searchParams.has("parent") ? [] : Object.keys(namespaces);
      return Response.json({ namespaces: names.map(name => [name]) });
    }
    if (!Object.hasOwn(namespaces, namespace)) return missing(404, "NoSuchNamespaceException", `there is no namespace ${namespace}`);
    const members = namespaces[namespace];
    if (list === undefined) return Response.json({ namespace: [namespace], properties: {} });
    if (list === "views" && table === undefined) return Response.json({ identifiers: [] });
    if (list !== "tables") return missing(404, "NoSuchViewException", "there are no views");
    if (table === undefined) {
      return Response.json({ identifiers: Object.keys(members).map(name => ({ namespace: [namespace], name })) });
    }
    if (!Object.hasOwn(members, table)) return missing(404, "NoSuchTableException", `there is no table ${namespace}.${table}`);
    return this.load(request, members[table]);
  }

  private async load(request: Request, location: string): Promise<Response> {
    // A metadata file never changes, so its name is enough of an ETag.
    const etag = `"${location}"`;
    if (request.headers.get("If-None-Match") === etag) return new Response(null, { status: 304, headers: { ETag: etag } });
    const file = await fetch(location.replace("gs://", "https://storage.googleapis.com/"), {
      cf: { cacheEverything: true, cacheTtl: 86_400 },
    });
    if (!file.ok) return missing(502, "ServiceFailureException", `${location}: status ${file.status}`);
    const reply = `{"metadata-location":${JSON.stringify(location)},"config":{},"metadata":${await file.text()}}`;
    return new Response(reply, { headers: { "Content-Type": "application/json", ETag: etag } });
  }
}

function missing(code: number, type: string, message: string): Response {
  return Response.json({ error: { code, type, message } }, { status: code });
}
