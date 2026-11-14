import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { fakeTable, inert, TABLE_FIELDS } from "./fakes.mjs";

test("fakeTable has every field Table's constructor sets", () => {
  const source = readFileSync(new URL("../../static/table/js/Table.js", import.meta.url), "utf8");
  const start = source.indexOf("\n  constructor(");
  const body = source.slice(start, source.indexOf("\n  }\n", start));
  const fields = [...new Set([...body.matchAll(/^\s+this\.(\w+) =/gm)].map((match) => match[1]))];
  assert.deepEqual([...fields].sort(), [...TABLE_FIELDS].sort());
  assert.deepEqual(Object.keys(fakeTable()).sort(), [...TABLE_FIELDS].sort());
});

test("inert components accept any call, and overrides win over getters", () => {
  const component = inert({ size: 2 });
  assert.equal(component.size, 2);
  assert.equal(component.anything.deeper(1, 2), undefined);
  assert.equal(fakeTable().isMaster, false);
  assert.equal(fakeTable({ isMaster: true }).isMaster, true);
  const table = fakeTable();
  assert.equal(table.access, table.store.access);
  table.store.me.is_gm = true;
  assert.equal(table.access.role, "gm");
});
