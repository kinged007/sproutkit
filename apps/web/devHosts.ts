// Derive the Vite dev-server host allowlist from the same CORS_ORIGINS value
// the API uses for its cookie CSRF check, so a browser origin added in
// apps/api/.env (or the environment) is served by Vite and accepted by the
// API with no code change. A wildcard origin entry matches subdomains of its
// host; a concrete entry matches its host exactly. Loopback and IPs are
// allowed by Vite by default and need no entry. Keeps no imports beyond the
// types, so `node --test` can load it directly.

export function devHostsFromCorsOrigins(raw: string | undefined): string[] {
  if (!raw) return [];
  const hosts = new Set<string>();
  for (const part of raw.split(",")) {
    const entry = part.trim();
    if (!entry) continue;
    // `new URL` rejects a wildcard port, which the API accepts; only the host matters here.
    const origin = entry.replace(/:\d*\*[\d*]*$/, "");
    const url = origin.includes("://") ? origin : `http://${origin}`;
    let host: string;
    try {
      host = new URL(url).hostname;
    } catch {
      continue;
    }
    if (!host) continue;
    if (host.startsWith("*.")) {
      const suffix = host.slice(1);
      if (suffix) hosts.add(suffix);
      continue;
    }
    if (host.includes("*")) continue;
    hosts.add(host);
  }
  return [...hosts];
}
