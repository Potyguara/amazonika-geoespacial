"""Compara o banco apontado por DATABASE_URL com os modelos desta versão da API.

Roda dentro da imagem nova da API (precisa de app.models):
  python /verificar_schema.py            -> só lista o que falta (não altera nada)
  APLICAR=1 python /verificar_schema.py  -> cria tabelas e colunas que faltam

Tabelas novas são criadas pelo próprio create_all da API ao iniciar, mas
colunas novas em tabelas que já existem NÃO são. Este script gera os
ALTER TABLE ... ADD COLUMN IF NOT EXISTS para essas colunas.
Nunca apaga nem altera colunas existentes. Termina com código 2 se encontrar
coluna obrigatória sem valor padrão (precisa de decisão manual).
"""
import json
import os
import sys

from sqlalchemy import inspect, text
from sqlalchemy.dialects import postgresql

import app.models  # noqa: F401  registra todos os modelos
from app.db.base import Base
from app.db.session import engine


def default_sql(col):
    """SQL do DEFAULT para uma coluna nova, ou None se não houver padrão seguro."""
    if col.server_default is not None and getattr(col.server_default, "arg", None) is not None:
        arg = col.server_default.arg
        return arg.text if hasattr(arg, "text") else repr(str(arg))
    d = col.default
    if d is None:
        return None
    arg = d.arg
    if callable(arg):
        try:
            arg = arg(None)
        except TypeError:
            try:
                arg = arg()
            except Exception:
                return None
        except Exception:
            return None
    type_name = col.type.__class__.__name__.upper()
    if isinstance(arg, (dict, list)):
        cast = "jsonb" if "JSONB" in type_name else "json"
        return "'" + json.dumps(arg).replace("'", "''") + "'::" + cast
    if isinstance(arg, bool):
        return "true" if arg else "false"
    if isinstance(arg, (int, float)):
        return str(arg)
    if isinstance(arg, str):
        return "'" + arg.replace("'", "''") + "'"
    return None


def main():
    aplicar = os.environ.get("APLICAR") == "1"
    dialect = postgresql.dialect()
    insp = inspect(engine)
    existentes = set(insp.get_table_names(schema="public"))
    tabelas_novas, alters, bloqueios = [], [], []

    for table in Base.metadata.sorted_tables:
        if table.schema not in (None, "public"):
            continue
        if table.name not in existentes:
            tabelas_novas.append(table.name)
            continue
        cols = {c["name"] for c in insp.get_columns(table.name, schema="public")}
        for col in table.columns:
            if col.name in cols:
                continue
            tipo = col.type.compile(dialect=dialect)
            dflt = default_sql(col)
            sql = f'ALTER TABLE "{table.name}" ADD COLUMN IF NOT EXISTS "{col.name}" {tipo}'
            if dflt is not None:
                sql += f" DEFAULT {dflt}"
            if not col.nullable and not col.primary_key:
                if dflt is None:
                    bloqueios.append(f"{table.name}.{col.name} ({tipo}) é obrigatória e não tem valor padrão")
                    continue
                sql += " NOT NULL"
            alters.append(sql)

    sobrando = sorted(existentes - {t.name for t in Base.metadata.sorted_tables})
    print(f"Tabelas no banco: {len(existentes)}. Tabelas nos modelos: {len(Base.metadata.tables)}.")
    print(f"Tabelas novas (o create_all cria ao iniciar): {', '.join(tabelas_novas) or 'nenhuma'}")
    print(f"Tabelas no banco que esta versão não usa (ficam intactas): {', '.join(sobrando) or 'nenhuma'}")
    print(f"Colunas novas em tabelas existentes: {len(alters)}")
    for s in alters:
        print("   " + s + ";")
    for b in bloqueios:
        print("   BLOQUEIO: " + b)

    if aplicar and alters:
        with engine.begin() as conn:
            for s in alters:
                conn.execute(text(s))
        print("Colunas aplicadas.")
    if aplicar and tabelas_novas:
        Base.metadata.create_all(bind=engine)
        print("Tabelas novas criadas.")

    if bloqueios:
        sys.exit(2)
    if aplicar:
        # Confere de novo: nada pode faltar depois de aplicar.
        insp = inspect(engine)
        faltando = []
        for table in Base.metadata.sorted_tables:
            if table.schema not in (None, "public"):
                continue
            have = {c["name"] for c in insp.get_columns(table.name, schema="public")}
            faltando += [f"{table.name}.{c.name}" for c in table.columns if c.name not in have]
        if faltando:
            print("ERRO: ainda faltam " + ", ".join(faltando))
            sys.exit(1)
        print("Banco compatível com esta versão.")


if __name__ == "__main__":
    main()
