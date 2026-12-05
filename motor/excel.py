"""Exportación de informes a xlsx (formato argentino: dd/mm/aaaa, miles con punto, sin celdas basura)."""
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

FMT = {"pesos": '#,##0.00;[Red]-#,##0.00', "num": '#,##0.###', "pct": '0.0%', "fecha": "dd/mm/yyyy",
       "texto": "@", "cu": '#,##0.0000'}
CABECERA = PatternFill("solid", fgColor="0D5F73")
FINA = Side(style="thin", color="BFC9CF")


def escribir(destino: Path, titulo: str, subtitulo: str, hojas: list[dict]) -> Path:
    """hojas: [{"nombre", "columnas": [(titulo, clave, formato)], "filas": [dict], "totales": {clave: valor}}]"""
    wb = Workbook()
    wb.remove(wb.active)
    for h in hojas:
        ws = wb.create_sheet(h["nombre"][:31])
        ws["A1"] = titulo
        ws["A1"].font = Font(bold=True, size=13)
        ws["A2"] = subtitulo
        ws["A2"].font = Font(italic=True, color="5A6873")
        cols = h["columnas"]
        for j, (tit, _, _) in enumerate(cols, 1):
            c = ws.cell(row=4, column=j, value=tit)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = CABECERA
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        fila = 5
        for d in h["filas"]:
            for j, (_, clave, fmt) in enumerate(cols, 1):
                v = d.get(clave)
                if v is None or v == "":
                    continue                       # celda vacía, nunca un 0 de relleno
                if fmt == "fecha" and isinstance(v, str):
                    v = date.fromisoformat(v[:10])
                c = ws.cell(row=fila, column=j, value=v)
                c.number_format = FMT[fmt]
                c.border = Border(bottom=FINA)
            fila += 1
        if h.get("totales"):
            ws.cell(row=fila, column=1, value="Total").font = Font(bold=True)
            for j, (_, clave, fmt) in enumerate(cols, 1):
                if clave in h["totales"]:
                    c = ws.cell(row=fila, column=j, value=h["totales"][clave])
                    c.number_format = FMT[fmt]
                    c.font = Font(bold=True)
                    c.border = Border(top=Side(style="medium"))
        for j, (tit, clave, _) in enumerate(cols, 1):
            ancho = max([len(str(tit))] + [len(f"{d.get(clave, '')}") for d in h["filas"]] + [8])
            ws.column_dimensions[get_column_letter(j)].width = min(ancho + 3, 45)
        ws.freeze_panes = "A5"
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino
