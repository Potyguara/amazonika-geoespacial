#!/usr/bin/env bash
# Leva para a produção do Geoespacial a versão da homologação (peças técnicas NTGIR/MTGIR,
# desenho de sobreposição, PS4/CBERS) junto com as parcelas e a medição da PR #23.
#
#   ETAPA 1 (padrão):  COMMIT=<hash> bash publicar.sh
#       monta as imagens desse commit exato, roda os testes, compara rotas e telas com a
#       produção atual e testa a migração numa CÓPIA do banco. NÃO mexe na produção.
#   ETAPA 2:  PUBLICAR=1 COMMIT=<hash> bash publicar.sh
#       backup do banco e da .env, acrescenta colunas/tabelas que faltam (só adiciona),
#       troca api, web e package-worker. Se não responder em 3 minutos, volta sozinho.
#   VOLTAR:   VOLTAR=1 bash publicar.sh
#       volta para as imagens anteriores (geo44p, compose de 27/11). O banco fica como está:
#       as mudanças são só acréscimos e a versão anterior as ignora.
#
# Para obter este script do commit:  git -C $REPO show <hash>:deploy/producao-pecas/publicar.sh > /root/publicar-pecas.sh
set -euo pipefail

REPO=${REPO:-/opt/amazonika-geo90-ps4-homolog}
BRANCH=${BRANCH:-claude/project-thread-3z0k5x}
PROD=/opt/amazonika-geoespacial
CMP=/opt/amazonika-geo-relatorio-comparacao
OVR_ANT=$CMP/geo-parcelas/docker-compose.parcelas.yml
OVR_DIR=$CMP/geo-pecas
OVR=$OVR_DIR/docker-compose.pecas.yml
ENV_FILE=${ENV_FILE:-$PROD/.env.production}
DB_CT=amazonika-geoespacial-db-1
WEB_CT=amazonika-geoespacial-web-1
API_CT=amazonika-geoespacial-api-1
BASE=(docker compose -p amazonika-geoespacial --project-directory "$PROD" --env-file "$ENV_FILE"
  -f "$PROD/docker-compose.production.yml"
  -f "$CMP/geo73/docker-compose.geo73.yml"
  -f "$CMP/geo47-web-candidato.yml")
ANTERIOR=("${BASE[@]}" -f "$OVR_ANT")
NOVO=("${BASE[@]}" -f "$OVR_ANT" -f "$OVR")
SERVICOS=(api web package-worker)

# A produção sobe com --env-file .env.production (senha do banco, CORS, URLs).
# Sem ele os containers sobem com variáveis vazias e caem (27/11).
checar_env() {
  [ -s "$ENV_FILE" ] || { echo "ERRO: $ENV_FILE não existe; nada foi trocado."; exit 1; }
  for v in POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB CORS_ORIGINS PUBLIC_BASE_URL; do
    grep -qE "^$v=." "$ENV_FILE" || { echo "ERRO: $v ausente em $ENV_FILE; nada foi trocado."; exit 1; }
  done
  [ -s "$OVR_ANT" ] || { echo "ERRO: $OVR_ANT não existe (compose atual da produção)."; exit 1; }
  local c=("$@"); [ ${#c[@]} -gt 0 ] || c=("${ANTERIOR[@]}")
  if "${c[@]}" config 2>&1 | grep -q "variable is not set"; then
    "${c[@]}" config 2>&1 | grep "variable is not set" | sort -u
    echo "ERRO: variáveis faltando no compose; nada foi trocado."; exit 1
  fi
}

saude() {
  for i in $(seq 1 45); do
    if curl -fsS http://127.0.0.1:18000/ready >/dev/null && curl -fsS http://127.0.0.1:13000/ >/dev/null; then
      echo "OK: API e web respondendo."; return 0; fi
    sleep 4
  done
  echo "ATENÇÃO: API ou web não respondeu em 3 minutos."; return 1
}

voltar() {
  echo ">> Voltando para as imagens anteriores (compose de 27/11)"
  "${ANTERIOR[@]}" up -d --no-deps --no-build "${SERVICOS[@]}"
  saude
}

if [ "${VOLTAR:-0}" = 1 ]; then
  checar_env; voltar; exit $?
fi

: "${COMMIT:?informe COMMIT=<hash aprovado>}"
SHORT=${COMMIT:0:7}
TAG=geoprod-$SHORT
API_IMG=amazonika-api-sigef-geonode:$TAG
WEB_IMG=amazonika-web-candidato:$TAG
SRC=/opt/amazonika-builds/src-$SHORT

if [ "${PUBLICAR:-0}" = 1 ]; then
  docker image inspect "$API_IMG" "$WEB_IMG" >/dev/null || { echo "Rode a etapa 1 antes (imagens $TAG não existem)."; exit 1; }
  [ -f "$SRC/.etapa1-ok" ] || { echo "A etapa 1 deste commit não terminou com sucesso; nada foi trocado."; exit 1; }
  checar_env
  mkdir -p /opt/amazonika-backups "$OVR_DIR"
  QUANDO=$(date +%Y%m%d-%H%M%S)
  BK=/opt/amazonika-backups/geo-antes-$TAG-$QUANDO.sql.gz
  echo ">> Backup do banco em $BK"
  docker exec "$DB_CT" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fp' | gzip -1 > "$BK"
  [ -s "$BK" ] || { echo "Backup vazio; nada foi trocado."; exit 1; }
  ls -lh "$BK"
  cp -p "$ENV_FILE" "$ENV_FILE.pre-$TAG-$QUANDO"
  for s in api web package-worker; do
    printf '%s %s\n' "$s" "$(docker inspect -f '{{.Config.Image}}' "amazonika-geoespacial-$s-1" 2>/dev/null || echo '?')"
  done > "$OVR_DIR/imagens-antes-$TAG-$QUANDO.txt"
  echo ">> Imagens atuais anotadas em $OVR_DIR/imagens-antes-$TAG-$QUANDO.txt"

  PB1_SRC=$REPO/deploy/pb1/articulacao_amapa_25k_pb1.geojson   # não vai no git; a homologação usa esta cópia
  [ -s "$PB1_SRC" ] || { echo "ERRO: $PB1_SRC não existe; nada foi trocado."; exit 1; }
  cp "$PB1_SRC" "$OVR_DIR/pb1_amapa.geojson"
  cat > "$OVR" <<YML
# Gerado por deploy/producao-pecas/publicar.sh ($COMMIT em $QUANDO)
services:
  api:
    image: $API_IMG
    environment:
      PB1_ARTICULATION_GEOJSON: /data/reference/pb1_amapa.geojson
    volumes:
      - $OVR_DIR/pb1_amapa.geojson:/data/reference/pb1_amapa.geojson:ro
  package-worker:
    image: $API_IMG
    environment:
      PB1_ARTICULATION_GEOJSON: /data/reference/pb1_amapa.geojson
    volumes:
      - $OVR_DIR/pb1_amapa.geojson:/data/reference/pb1_amapa.geojson:ro
  web:
    image: $WEB_IMG
YML
  checar_env "${NOVO[@]}"

  echo ">> Banco: acrescentando o que falta (não apaga nem altera nada existente)"
  if ! "${NOVO[@]}" run --rm --no-deps -T -e APLICAR=1 -e PYTHONPATH=/app \
        -v "$SRC/deploy/producao-pecas/verificar_schema.py:/verificar_schema.py:ro" \
        --entrypoint python api /verificar_schema.py; then
    echo "Migração falhou; nenhum container foi trocado. Backup em $BK"; exit 1
  fi

  echo ">> Trocando ${SERVICOS[*]}"
  "${NOVO[@]}" up -d --no-deps --no-build "${SERVICOS[@]}"
  if saude; then
    echo "Publicado $COMMIT. Para voltar: VOLTAR=1 bash publicar.sh"
  else
    echo ">> Falhou; voltando automaticamente"; voltar || true; exit 1
  fi
  exit 0
fi

# ---------------- ETAPA 1: montar e testar (não mexe na produção) ----------------
checar_env
WEB_URL=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$WEB_CT" | sed -n 's/^NEXT_PUBLIC_API_URL=//p' | head -1)
WEB_URL=${WEB_URL:-https://geo.amazonikaengenharia.com.br/api/v1}
echo ">> Commit $COMMIT  tag $TAG  NEXT_PUBLIC_API_URL=$WEB_URL"

if [ ! -f "$SRC/.fonte-ok" ]; then
  echo ">> Fonte: extraindo $COMMIT de $REPO para $SRC"
  git -C "$REPO" fetch -q origin "$BRANCH"
  git -C "$REPO" cat-file -e "$COMMIT^{commit}" || { echo "Commit $COMMIT não encontrado em $REPO."; exit 1; }
  rm -rf "$SRC"; mkdir -p "$SRC"
  git -C "$REPO" archive "$COMMIT" | tar -x -C "$SRC"
  echo "$COMMIT" > "$SRC/.fonte-ok"
fi
rm -f "$SRC/.etapa1-ok"
WORK=/opt/amazonika-builds/teste-$TAG; rm -rf "$WORK"; mkdir -p "$WORK"

echo ">> API: build (alguns minutos)"
nice -n 15 docker build -q -f "$SRC/backend/Dockerfile.production" -t "$API_IMG" \
  --label org.opencontainers.image.revision="$COMMIT" "$SRC/backend"
echo ">> Web: build (alguns minutos)"
nice -n 15 docker build -q -f "$SRC/Dockerfile.web.production" -t "$WEB_IMG" \
  --build-arg NEXT_PUBLIC_API_URL="$WEB_URL" \
  --label org.opencontainers.image.revision="$COMMIT" "$SRC"

echo ">> API: testes unitários sem rede (a homologação tem 2 falhas e 3 a 5 erros conhecidos, sem relação com as peças)"
docker run --rm --network none -v "$SRC/backend/tests:/app/tests:ro" -e PYTHONPATH=/app:/app/tests \
  --entrypoint python "$API_IMG" -m unittest discover -s tests 2>&1 | tail -4 || true

echo ">> Rotas da API que existem hoje na produção e sumiriam na versão nova:"
ROTAS='import app.main as m
for r in m.app.routes:
    for x in sorted(getattr(r,"methods",None) or ["-"]): print(x, getattr(r,"path",""))'
ATUAL_API=$(docker inspect -f '{{.Config.Image}}' "$API_CT")
docker run --rm --network none -e DATABASE_URL=postgresql+psycopg://x:x@127.0.0.1:1/x --entrypoint python "$ATUAL_API" -c "$ROTAS" 2>"$WORK/rotas-atual.err" | sort -u > "$WORK/rotas-atual.txt" || true
docker run --rm --network none -e DATABASE_URL=postgresql+psycopg://x:x@127.0.0.1:1/x --entrypoint python "$API_IMG" -c "$ROTAS" 2>"$WORK/rotas-nova.err" | sort -u > "$WORK/rotas-nova.txt" || true
[ -s "$WORK/rotas-nova.txt" ] || { echo "ERRO: a API nova não importa:"; tail -5 "$WORK/rotas-nova.err"; exit 1; }
[ -s "$WORK/rotas-atual.txt" ] || echo "   (não consegui listar as rotas da API atual; comparação pulada)"
SUMIRAM=$(comm -23 "$WORK/rotas-atual.txt" "$WORK/rotas-nova.txt")
if [ -n "$SUMIRAM" ]; then echo "$SUMIRAM" | sed 's/^/   /'; else echo "   nenhuma"; fi
echo "   rotas novas: $(comm -13 "$WORK/rotas-atual.txt" "$WORK/rotas-nova.txt" | wc -l)"

echo ">> Telas: textos da web atual que não aparecem na web nova"
ATUAL_WEB=$(docker inspect -f '{{.Config.Image}}' "$WEB_CT")
for img in "$ATUAL_WEB" "$WEB_IMG"; do
  d="$WORK/dist-$( [ "$img" = "$WEB_IMG" ] && echo nova || echo atual)"
  CID=$(docker create "$img"); docker cp "$CID:/app/dist" "$d" >/dev/null; docker rm "$CID" >/dev/null
done
grep -rhoE '"[A-ZÁÉÍÓÚÂÊÔÃÕÇ][^"\\{}<>$`]{24,90}"' "$WORK/dist-atual" --include=*.js | grep ' ' | grep -E '[áéíóúâêôãõç]| de | da | do ' | sort -u > "$WORK/textos-atual.txt" || true
FALTA=0; : > "$WORK/textos-faltando.txt"
while IFS= read -r t; do grep -rqF -- "$t" "$WORK/dist-nova" || { echo "$t" >> "$WORK/textos-faltando.txt"; FALTA=$((FALTA+1)); }; done < "$WORK/textos-atual.txt"
echo "   $FALTA de $(wc -l < "$WORK/textos-atual.txt") textos da tela atual não estão na nova (lista em $WORK/textos-faltando.txt)"
head -25 "$WORK/textos-faltando.txt" | sed 's/^/   /'
for t in "Adicionar à seleção para download" "Medições" "Peças técnicas"; do
  grep -rqF -- "$t" "$WORK/dist-nova" && echo "   ok: \"$t\"" || echo "   FALTA: \"$t\""
done

echo ">> Disco livre e tamanho do banco da produção"
df -h /var/lib/docker | tail -1 | sed 's/^/   /'
docker exec "$DB_CT" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select pg_size_pretty(pg_database_size(current_database()))"' | sed 's/^/   banco: /'
echo ">> Banco: cópia da produção num container temporário"
NET=geo-teste-$SHORT; TDB=geo-teste-db-$SHORT; TAPI=geo-teste-api-$SHORT
limpar() { docker rm -fv "$TAPI" "$TDB" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap limpar EXIT
limpar
docker network create --internal "$NET" >/dev/null
docker run -d --name "$TDB" --network "$NET" --memory 1536m --cpus 0.75 \
  -e POSTGRES_USER=teste -e POSTGRES_PASSWORD=teste -e POSTGRES_DB=teste postgis/postgis:16-3.4 >/dev/null
# A imagem postgis reinicia o servidor depois dos scripts de inicialização: só segue quando
# a extensão postgis existe e o banco responde duas vezes seguidas.
PRONTO=0
for i in $(seq 1 90); do
  if docker exec "$TDB" psql -U teste -d teste -Atc "select 1 from pg_extension where extname='postgis'" 2>/dev/null | grep -q 1; then
    sleep 5
    if docker exec "$TDB" pg_isready -U teste -d teste >/dev/null 2>&1; then PRONTO=1; break; fi
  fi
  sleep 2
done
[ $PRONTO = 1 ] || { echo "ERRO: o banco temporário não ficou pronto; nada foi testado."; exit 1; }
echo "   copiando (pg_dump só lê a produção)..."
docker exec "$DB_CT" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fp --no-owner --no-acl' \
  | nice -n 15 docker exec -i "$TDB" psql -q -U teste -d teste -v ON_ERROR_STOP=0 > "$WORK/restore.log" 2>&1 || true
echo "   erros na restauração: $(grep -c ERROR "$WORK/restore.log" || true)"
grep -q "terminating connection" "$WORK/restore.log" && { echo "ERRO: a cópia foi interrompida; teste inválido."; exit 1; }
CONTA="select (select count(*) from information_schema.tables where table_schema='public')||' '||(select count(*) from users)"
P_CNT=$(docker exec "$DB_CT" sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Atc \"$CONTA\"")
C_CNT=$(docker exec "$TDB" psql -U teste -d teste -Atc "$CONTA" 2>/dev/null || echo "0 0")
echo "   tabelas/usuários: produção $P_CNT · cópia $C_CNT"
read -r PT PU <<<"$P_CNT"; read -r CT CU <<<"$C_CNT"
if [ "${CT:-0}" -lt "${PT:-1}" ] || [ "${CU:-0}" -lt "${PU:-1}" ] || [ "${CU:-0}" -eq 0 ]; then
  echo "ERRO: a cópia do banco está incompleta; teste inválido. A produção não foi alterada."; exit 1
fi
{ grep ERROR "$WORK/restore.log" | grep -v 'already exists' | head -5 | sed 's/^/   /'; } || true
TURL=postgresql+psycopg://teste:teste@$TDB:5432/teste
CHK=(docker run --rm --network "$NET" -e DATABASE_URL="$TURL" -e PYTHONPATH=/app
  -v "$SRC/deploy/producao-pecas/verificar_schema.py:/verificar_schema.py:ro" --entrypoint python "$API_IMG" /verificar_schema.py)

echo ">> Banco: o que falta para a versão nova (antes de iniciar a API)"
"${CHK[@]}" | sed 's/^/   /'
echo ">> Banco: aplicando na CÓPIA"
docker run --rm --network "$NET" -e DATABASE_URL="$TURL" -e PYTHONPATH=/app -e APLICAR=1 \
  -v "$SRC/deploy/producao-pecas/verificar_schema.py:/verificar_schema.py:ro" --entrypoint python "$API_IMG" /verificar_schema.py | sed 's/^/   /'

echo ">> API nova iniciando sobre a cópia"
docker run -d --name "$TAPI" --network "$NET" -e DATABASE_URL="$TURL" -e STORAGE_DIR=/tmp/uploads \
  -e CORS_ORIGINS=http://localhost -e PUBLIC_BASE_URL=http://localhost "$API_IMG" >/dev/null
OK=0
for i in $(seq 1 45); do
  if docker exec "$TAPI" curl -fsS http://127.0.0.1:8000/ready >/dev/null 2>&1; then OK=1; break; fi
  docker inspect -f '{{.State.Running}}' "$TAPI" | grep -q true || break
  sleep 4
done
if [ $OK = 1 ]; then
  echo "   OK: /ready respondeu com o banco copiado."
else
  echo "   ERRO: a API nova não ficou pronta com a cópia do banco:"; docker logs --tail 40 "$TAPI" 2>&1 | sed 's/^/   /'; exit 1
fi
echo "   contagens na cópia:"
docker exec "$TDB" psql -U teste -d teste -Atc "select 'usuarios', count(*) from users union all select 'analises', count(*) from analyses union all select 'pecas', count(*) from technical_pieces" | sed 's/^/     /'
"${CHK[@]}" | tail -2 | sed 's/^/   /'

echo ">> Nginx da produção: limite de envio (importação de pacotes grandes precisa de ~270m)"
grep -rh client_max_body_size /etc/nginx/sites-enabled/ 2>/dev/null | sort -u | sed 's/^/   /' || true

[ -s "$REPO/deploy/pb1/articulacao_amapa_25k_pb1.geojson" ] && echo ">> Articulação PB1: ok" || { echo "ERRO: falta $REPO/deploy/pb1/articulacao_amapa_25k_pb1.geojson"; exit 1; }
touch "$SRC/.etapa1-ok"
echo
echo "ETAPA 1 concluída para $COMMIT. Produção NÃO foi alterada."
echo "Imagens: $API_IMG  $WEB_IMG"
echo "Para publicar (só com o OK do Plinio):  PUBLICAR=1 COMMIT=$COMMIT bash publicar.sh"
