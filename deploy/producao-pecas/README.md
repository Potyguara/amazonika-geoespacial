# Subida das peças técnicas para a produção do Geoespacial

Leva para a produção a mesma versão testada na homologação (peças NTGIR/MTGIR,
desenho de sobreposição, PS4/CBERS), já com as parcelas e a medição da PR #23.

Produção hoje (27/11): `amazonika-api-sigef-geonode:geo44p-202611271158` e
`amazonika-web-candidato:geo44p-202611271158`, compose
`docker-compose.production.yml + geo73 + geo47-web-candidato + geo-parcelas`.
Sempre com `--env-file /opt/amazonika-geoespacial/.env.production` (o script confere).

## Antes
1. Plinio testa na homologação o fluxo completo com o relatório corrigido:
   importar → V/PA1 → altimetria IBGE → análise de sobreposição → ODS final → simulação SIGEF.
2. Plinio aprova por escrito o commit exato.

## Etapa 1 — montar e testar (não mexe na produção)
```
cd /opt/amazonika-geo90-ps4-homolog && git fetch origin claude/project-thread-3z0k5x
git show <hash>:deploy/producao-pecas/publicar.sh > /root/publicar-pecas.sh
COMMIT=<hash> bash /root/publicar-pecas.sh
```
- monta as imagens `geoprod-<hash>` do commit exato (web com a mesma `NEXT_PUBLIC_API_URL` da produção);
- roda os testes da API sem rede;
- lista rotas da API e textos de tela que existem hoje e sumiriam;
- copia o banco da produção (pg_dump só lê) para um PostGIS temporário,
  mostra o que falta, aplica na cópia, sobe a API nova sobre a cópia e confere `/ready`;
- confere o limite de envio do nginx e a articulação PB1. Apaga os containers temporários no fim.

## Etapa 2 — publicar (só com "pode subir <hash> em produção")
```
PUBLICAR=1 COMMIT=<hash> bash /root/publicar-pecas.sh
```
Backup do banco em `/opt/amazonika-backups/geo-antes-geoprod-<hash>-<data>.sql.gz`, cópia da
`.env.production`, anota as imagens atuais, acrescenta colunas/tabelas que faltam (nunca apaga),
grava o override `/opt/amazonika-geo-relatorio-comparacao/geo-pecas/docker-compose.pecas.yml`
e troca `api`, `web` e `package-worker`. Se não responder em 3 minutos, volta sozinho.

## Voltar
```
VOLTAR=1 bash /root/publicar-pecas.sh
```
Volta para as imagens de 27/11. O banco fica como está: só houve acréscimos, que a versão
anterior ignora. Restaurar o backup só se algo tiver sido gravado errado.

## Depois
Conferir no navegador: mapa, identificar/baixar parcelas, medição, Peças técnicas (abrir uma
peça salva, análise de sobreposição, desenho), PS4/CBERS. O nginx da produção aceita 100M;
importação de pacotes grandes pode pedir 270m como na homologação (mudança separada).
