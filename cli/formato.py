"""Salida de texto legible para el agente y para una persona: números en formato argentino."""


def num(x, dec=2) -> str:
    if x is None or x == "":
        return "—"
    s = f"{float(x):,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def cant(x) -> str:
    if x is None:
        return "—"
    x = float(x)
    return num(x, 0) if abs(x - round(x)) < 1e-9 else num(x, 3).rstrip("0").rstrip(",")


def pesos(x) -> str:
    return "—" if x is None else f"$ {num(x)}"


def pct(x, dec=1) -> str:
    return "—" if x is None else f"{num(float(x) * 100, dec)} %"


def tabla(columnas: list[tuple[str, str]], filas: list[list], titulo: str | None = None) -> str:
    """columnas: [(titulo, 'i'|'d')] — alineación izquierda o derecha."""
    celdas = [[str(c) for c in f] for f in filas]
    anchos = [max([len(t)] + [len(f[i]) for f in celdas]) for i, (t, _) in enumerate(columnas)]

    def linea(valores):
        partes = []
        for i, v in enumerate(valores):
            partes.append(v.rjust(anchos[i]) if columnas[i][1] == "d" else v.ljust(anchos[i]))
        return "  ".join(partes).rstrip()

    salida = []
    if titulo:
        salida.append(titulo)
    salida.append(linea([t for t, _ in columnas]))
    salida.append("  ".join("─" * a for a in anchos))
    salida += [linea(f) for f in celdas]
    return "\n".join(salida)
