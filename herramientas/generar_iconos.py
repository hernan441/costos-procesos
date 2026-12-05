#!/usr/bin/env python3
"""Genera los íconos de la PWA (necesita Pillow solo para regenerarlos; los PNG ya están en el repo).

Dibujo: tres etapas de un proceso como barras crecientes (el costo que se acumula) y un punto ocre.
"""
from pathlib import Path

from PIL import Image, ImageDraw

DESTINO = Path(__file__).resolve().parent.parent / "pwa" / "static" / "icons"
FONDO, BARRA, OCRE = (13, 95, 115), (235, 244, 246), (224, 167, 74)


def dibujar(tam: int, margen_seguro: float, redondeo: float | None) -> Image.Image:
    escala = 4
    s = tam * escala
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if redondeo is None:
        d.rectangle([0, 0, s, s], fill=FONDO)
    else:
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * redondeo), fill=FONDO)
    zona = s * margen_seguro                         # lado del área donde va el dibujo
    x0 = (s - zona) / 2
    base = x0 + zona * 0.9
    ancho = zona * 0.2
    hueco = zona * 0.1
    alturas = (0.3, 0.48, 0.64)
    for i, h in enumerate(alturas):
        x = x0 + zona * 0.1 + i * (ancho + hueco)
        d.rounded_rectangle([x, base - zona * h, x + ancho, base], radius=int(ancho * 0.18), fill=BARRA)
    r = zona * 0.085
    cx, cy = x0 + zona * 0.1 + 2 * (ancho + hueco) + ancho / 2, base - zona * 0.64 - r * 1.6
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=OCRE)
    return img.resize((tam, tam), Image.LANCZOS)


def main():
    DESTINO.mkdir(parents=True, exist_ok=True)
    dibujar(192, 0.78, 0.22).save(DESTINO / "icon-192.png")
    dibujar(512, 0.78, 0.22).save(DESTINO / "icon-512.png")
    dibujar(512, 0.62, None).save(DESTINO / "icon-maskable-512.png")          # Android recorta a su forma
    dibujar(180, 0.72, None).convert("RGB").save(DESTINO / "apple-touch-icon.png")  # iOS redondea solo, sin transparencia
    dibujar(32, 0.86, 0.2).save(DESTINO / "favicon-32.png")
    print("Íconos generados en", DESTINO)


if __name__ == "__main__":
    main()
