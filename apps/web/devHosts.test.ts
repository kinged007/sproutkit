import assert from "node:assert/strict";
import { test } from "node:test";

import { devHostsFromCorsOrigins } from "./devHosts.ts";

test("wildcard origin entries become suffix allowlist entries", () => {
  assert.deepEqual(devHostsFromCorsOrigins("*.coder.example.com"), [".coder.example.com"]);
  assert.deepEqual(devHostsFromCorsOrigins("https://*.example.com"), [".example.com"]);
});

test("concrete origins map to their host; loopback entries are kept", () => {
  assert.deepEqual(devHostsFromCorsOrigins("http://localhost:5173"), ["localhost"]);
  assert.deepEqual(devHostsFromCorsOrigins("https://app.example.com:8443"), ["app.example.com"]);
});

test("comma lists, whitespace and blanks are tolerated", () => {
  assert.deepEqual(devHostsFromCorsOrigins(" http://localhost:5173, *.example.com ,"), [
    "localhost",
    ".example.com",
  ]);
  assert.deepEqual(devHostsFromCorsOrigins(undefined), []);
  assert.deepEqual(devHostsFromCorsOrigins(""), []);
  assert.deepEqual(devHostsFromCorsOrigins("   "), []);
});

test("duplicates collapse in first-seen order", () => {
  assert.deepEqual(devHostsFromCorsOrigins("http://a.example,https://a.example:8443,*.a.example"), [
    "a.example",
    ".a.example",
  ]);
});

test("a wildcard port keeps the host, as the API accepts any port there", () => {
  assert.deepEqual(
    devHostsFromCorsOrigins("http://dev.example.com:*,*.example.org:*,https://a.example:8*"),
    ["dev.example.com", ".example.org", "a.example"],
  );
});

test("patterns Vite cannot express are skipped rather than widened", () => {
  assert.deepEqual(
    devHostsFromCorsOrigins("*,http://*,*:*,http://*:5173,app-*.example.com,http://dev.example.com*"),
    [],
  );
});
