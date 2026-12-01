/**
 * Rascunho local das peças técnicas (protege contra F5 / fechar a aba).
 *
 * Guarda dados do titular no navegador, por isso:
 * - cada rascunho é do usuário logado (chave com o id dele); sem usuário, não grava;
 * - "Sair" apaga todos os rascunhos deste navegador;
 * - rascunho com mais de 7 dias é descartado.
 * Sessão expirada (401) NÃO apaga: é justamente o caso em que o rascunho salva o trabalho.
 */
export const LOCAL_DRAFT_PREFIX = "amazonika:pecas:rascunho:";
export const LOCAL_DRAFT_MAX_AGE_MS = 7 * 24 * 3600 * 1000;

let owner: string | null = null;

export function setLocalDraftOwner(userId: string | null) {
  owner = userId || null;
}

export function localDraftKey(pieceId: string | null | undefined): string | null {
  return owner ? `${LOCAL_DRAFT_PREFIX}${owner}:${pieceId || "novo"}` : null;
}

type Store = Pick<Storage, "length" | "key" | "getItem" | "removeItem">;

function storage(): Store | null {
  try { return typeof window === "undefined" ? null : window.localStorage; } catch { return null; }
}

/** Apaga os rascunhos: todos, ou só os vencidos / de formato antigo (sem dono na chave). */
export function purgeLocalDrafts(opts: { all?: boolean; now?: number; store?: Store | null } = {}) {
  const store = opts.store === undefined ? storage() : opts.store;
  if (!store) return;
  const now = opts.now ?? Date.now();
  const doomed: string[] = [];
  try {
    for (let i = 0; i < store.length; i++) {
      const key = store.key(i);
      if (!key || !key.startsWith(LOCAL_DRAFT_PREFIX)) continue;
      if (opts.all || key.slice(LOCAL_DRAFT_PREFIX.length).split(":").length < 2) { doomed.push(key); continue; }
      let savedAt = NaN;
      try { savedAt = Date.parse(JSON.parse(store.getItem(key) || "{}").savedAt); } catch { /* corrompido */ }
      if (!(now - savedAt <= LOCAL_DRAFT_MAX_AGE_MS)) doomed.push(key);
    }
    for (const key of doomed) store.removeItem(key);
  } catch { /* armazenamento bloqueado */ }
}
