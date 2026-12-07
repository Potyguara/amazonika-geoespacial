import { test } from "node:test";
import assert from "node:assert/strict";
import { localDraftKey, purgeLocalDrafts, setLocalDraftOwner, LOCAL_DRAFT_PREFIX } from "../lib/local-draft.ts";

function memory(entries: Record<string, string>) {
  const map = new Map(Object.entries(entries));
  return {
    get length() { return map.size; },
    key: (i: number) => [...map.keys()][i] ?? null,
    getItem: (k: string) => map.get(k) ?? null,
    removeItem: (k: string) => { map.delete(k); },
    setItem: (k: string, v: string) => { map.set(k, v); },
    map,
  };
}

test("sem usuário logado não há chave; com usuário a chave é dele", () => {
  setLocalDraftOwner(null);
  assert.equal(localDraftKey("p1"), null);
  setLocalDraftOwner("u1");
  assert.equal(localDraftKey("p1"), LOCAL_DRAFT_PREFIX + "u1:p1");
  assert.equal(localDraftKey(null), LOCAL_DRAFT_PREFIX + "u1:novo");
});

test("apaga vencidos, passa o formato antigo para o usuário; sair apaga todos", () => {
  setLocalDraftOwner("u1");
  const now = Date.parse("2026-12-10T00:00:00Z");
  const s = memory({
    [LOCAL_DRAFT_PREFIX + "u1:p1"]: JSON.stringify({ savedAt: "2026-12-09T00:00:00Z" }),
    [LOCAL_DRAFT_PREFIX + "u1:p2"]: JSON.stringify({ savedAt: "2026-11-01T00:00:00Z" }),
    [LOCAL_DRAFT_PREFIX + "novo"]: JSON.stringify({ savedAt: "2026-12-09T00:00:00Z" }),
    "outra:chave": "x",
  });
  purgeLocalDrafts({ now, store: s });
  assert.deepEqual([...s.map.keys()].sort(), [LOCAL_DRAFT_PREFIX + "u1:p1", LOCAL_DRAFT_PREFIX + "u1:novo", "outra:chave"].sort());
  purgeLocalDrafts({ all: true, store: s });
  assert.deepEqual([...s.map.keys()], ["outra:chave"]);
});
