"""CPF/CNPJ no formato que a macro da planilha SIGEF confere."""


def digits_only(value) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def format_sigef_document(value) -> str:
    """A verificação da planilha SIGEF exige o CPF com 14 caracteres (000.000.000-00)
    e o CNPJ com 18 (00.000.000/0000-00). Outros tamanhos ficam como vieram (só dígitos)."""
    d = digits_only(value)
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return d
