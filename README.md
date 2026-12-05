# Costos por Procesos

Sistema de costos para una empresa que **elabora productos por procesos**, con la lógica de un ERP
(maestros, comprobantes numerados, kardex, cierre mensual bloqueado, auditoría) y un **agente de IA
como única interfaz**: la persona conversa desde el celular o la PC, y el agente usa los programas.

La IA solo traduce y explica. **Todo cálculo lo hacen programas deterministas en Python**, y la base
de datos se defiende sola: los comprobantes no se editan ni se borran (se anulan), y un período cerrado
no admite movimientos nuevos.

```
 Persona ──chat──▶ Agente (Claude, modelo Opus 5.5) ──▶ cli/costos.py ──▶ motor/ ──▶ SQLite
   ▲                      │  simula → confirma → graba        (sin IA)
   └──── PWA ◀── panel de la PC (lee el motor directo, sin IA)
```

## Qué hace
- **Costeo por procesos** con promedio ponderado: unidades físicas, unidades equivalentes por elemento
  (materia prima y conversión), transferencia secuencial entre procesos, merma normal absorbida y merma
  anormal a pérdida, producción en proceso al cierre.
- **CIF**: imputación directa o prorrateo por horas de MOD o en partes iguales; fijos y variables.
- **Stock valuado** a precio promedio ponderado, con kardex.
- **Compras y proveedores; ventas, CMV y márgenes** por producto y por cliente.
- El producto terminado entra al depósito a **costo estándar** y el cierre lo ajusta al real,
  repartiendo la diferencia entre CMV y stock.
- **Informes**: costo de producción por proceso, desvíos contra receta (precio y cantidad), estado de
  resultados, punto de equilibrio con mezcla de ventas, evolución del costo unitario. Exportables a xlsx.
- **Verificador** que recalcula todo desde cero (kardex, cierres, cadena de transferencias, numeración).

## Base de datos
Una sola base **SQLite** (`db/schema.sql`), organizada como un ERP:

| Grupo | Tablas |
|---|---|
| Maestros | empresa, parametros, periodos, unidades, articulos, lineas, procesos, proveedores, clientes, receta_lineas, categorias_mod, conceptos_gasto, bases_prorrateo |
| Movimientos (solo se agregan filas) | compras, compra_lineas, movimientos_stock, lotes, consumos, partes_proceso, inventario_proceso, horas_mod, gastos, ventas, venta_lineas, cmv |
| Resultados del cierre (congelados al cerrar) | cierres, costo_proceso_periodo, cif_prorrateo, costo_lote, valuacion_stock |
| Control | auditoria, numeradores, schema_version |

Las reglas críticas están en **triggers** (no solo en el código): nada se modifica ni se borra, nada
entra a un período cerrado, un período cerrado no se reabre. El SQL es estándar para poder migrar a
PostgreSQL.

## Estructura
```
db/          esquema, migraciones, conexión (simular = misma transacción con ROLLBACK)
motor/       lógica: maestros, stock, compras, produccion, cierre, ventas, informes, excel
cli/         costos.py (único punto de entrada del agente) y verificar.py
pwa/         server.py (biblioteca estándar) + static/ (la app)
.claude/     agente costos (Opus 5.5), candado que lo encierra en los programas, permisos
seed_demo.py empresa de ejemplo ficticia: «Quesería La Esperanza S.A.»
tests/       unittest, incluye un ejercicio clásico de costeo por procesos resuelto a mano
```

## Probarlo
Requisitos: Python 3.10+ y `openpyxl` (solo para exportar a xlsx). Para el agente y la PWA,
[Claude Code](https://docs.claude.com/en/docs/claude-code) instalado y con sesión iniciada.

```bash
python3 seed_demo.py                         # crea costos.db con 3 meses de ejemplo
python3 cli/verificar.py
python3 cli/costos.py informe resumen
python3 cli/costos.py informe costo-proceso --periodo 2026-10
python3 cli/costos.py cierre --periodo 2026-11          # simula el cierre de noviembre
python3 -m unittest discover -s tests
```

Hablar con el agente desde la terminal:
```bash
claude --agent costos "¿Cuánto costó el kg de queso cremoso en octubre y por qué subió?"
```

## La PWA (celular y PC)
- **Celular**: chat a pantalla completa; sacar foto o adjuntar el PDF de una factura; en Android,
  "Compartir" una foto o PDF hacia la app.
- **PC (≥ 1000 px)**: chat a la izquierda y panel a la derecha con costo unitario real contra estándar,
  costo acumulado por proceso, resultado del mes, stock valuado y alertas. El panel lee el motor
  directo, sin IA.
- **Instalable**: Android (Chrome → Instalar app), iOS/iPadOS (Safari → Compartir → Agregar a inicio),
  Windows (Edge o Chrome → Instalar app, con barra de título propia).

```bash
cp config.ejemplo.env .env      # completar COSTOS_PWA_TOKEN
set -a; . ./.env; set +a
python3 pwa/server.py           # http://127.0.0.1:8080
```
Para instalarla en un teléfono hace falta servirla por **HTTPS** (por ejemplo detrás de un proxy
inverso o un túnel privado). El servidor escucha por defecto solo en 127.0.0.1.

## Seguridad del agente
- Solo puede correr `python3 cli/costos.py …` y `python3 cli/verificar.py …`, y leer archivos del
  proyecto (las fotos o PDF que se le mandan). Un hook (`.claude/candado.py`) bloquea cualquier otra
  cosa: SQL directo, edición de archivos, encadenar comandos, otra base, internet.
- Todo comando que graba simula primero; el agente pide confirmación antes de repetirlo con `--aplicar`.
- Cada operación es atómica y queda en la auditoría.

Referencia completa de comandos: [README_ARNES.md](README_ARNES.md).

## Licencia
MIT. Los datos de ejemplo son ficticios.
