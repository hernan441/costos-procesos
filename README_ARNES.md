# Arnés del agente `costos`: referencia de comandos

El agente usa estos programas; la persona no. Todos se corren desde la raíz del proyecto.

## Reglas
- Todo comando que graba **simula por defecto**. Graba solo con `--aplicar`, después del "sí" de la persona.
- `ALTO: …` y código de salida 2 = el sistema se negó. No hay otra vía: corregir el dato o preguntar.
- Fechas: `AAAA-MM-DD` o `dd/mm/aaaa`. Períodos: `AAAA-MM`. Números: `1234.5` o `1.234,5`.
- Importes **netos de IVA**. Avances de producción entre 0 y 1.
- Un error grabado se corrige con `anular` + carga nueva. Los comprobantes nunca se editan ni se borran.
- Después de cada `--aplicar`: `python3 cli/verificar.py --corto`.

## Maestros
```
python3 cli/costos.py listar articulos|lineas|procesos|proveedores|clientes|categorias|conceptos|receta|unidades|periodos|lotes|parametros

python3 cli/costos.py empresa --razon-social "…" [--cuit 30123456789] [--rubro "…"]
python3 cli/costos.py alta unidad     --codigo kg --descripcion kilogramo
python3 cli/costos.py alta articulo   --codigo SAL --descripcion "Sal fina" --tipo insumo --unidad kg [--stock-minimo 300]
python3 cli/costos.py alta articulo   --codigo QCREMOSO --descripcion "Queso cremoso" --tipo terminado --unidad kg --costo-estandar 5200
python3 cli/costos.py alta linea      --codigo QCR --descripcion "Queso cremoso" --articulo QCREMOSO
python3 cli/costos.py alta proceso    --codigo SAL --descripcion "Salado" --linea QCR --orden 3 --unidad kg
python3 cli/costos.py alta proveedor  --codigo TAMBO --descripcion "Razón social" [--cuit …]
python3 cli/costos.py alta cliente    --codigo SUPOE --descripcion "Razón social" [--cuit …]
python3 cli/costos.py alta categoria  --codigo QUESERO --descripcion "Operario quesero" --costo-hora 9500
python3 cli/costos.py alta concepto   --codigo ENERGIA --descripcion "Energía" --funcion produccion|comercial|administracion --comportamiento fijo|variable [--base horas_mod|partes_iguales|directo]
python3 cli/costos.py alta receta     --proceso SAL --articulo SAL --cantidad 0.036 --precio-estandar 380   (por unidad de producto terminado)
python3 cli/costos.py alta lote       --codigo L-1105 --linea QCR --fecha 2026-11-05 [--cantidad 2000]
python3 cli/costos.py modificar costo-estandar QCREMOSO 5600
python3 cli/costos.py modificar costo-hora QUESERO 9900
python3 cli/costos.py modificar parametro umbral_desvio 0.08        (también mod_comportamiento fijo|variable)
python3 cli/costos.py baja articulo|proveedor|cliente|proceso|linea CODIGO
```

## Movimientos del mes
```
python3 cli/costos.py periodo abrir 2026-12
python3 cli/costos.py compra  --proveedor TAMBO --fecha 2026-11-03 --comprobante "FA A 0003-00001234" [--iva 21] --item LECHE:42000:510 [--item …]
python3 cli/costos.py consumo --proceso REC --fecha 2026-11-03 --item LECHE:42000 [--item …] [--lote L-1105]
python3 cli/costos.py parte   --proceso MAD --fecha 2026-11-29 --recibidas 10900 --terminadas 8100 [--merma-normal 540] [--merma-anormal 0] [--lote …] [--obs "…"]
python3 cli/costos.py horas   --proceso ELA --fecha 2026-11-28 --categoria QUESERO --horas 352
python3 cli/costos.py gasto   --concepto ENERGIA --fecha 2026-11-28 --importe 2350000 [--proceso REC] [--proveedor ENERG] [--comprobante "…"]
python3 cli/costos.py venta   --cliente SUPOE --fecha 2026-11-29 --comprobante "FA A 0002-…" [--iva 21] --item QCREMOSO:4200:7350 [--item …]
python3 cli/costos.py anular  compra|consumo|parte|horas|gasto|venta NUMERO --motivo "…" [--fecha 2026-11-30]
```
- `parte`: en el **primer** proceso de la línea, `recibidas` = lo que se puso en producción. En los
  siguientes, lo recibido del proceso anterior, medido en la unidad del proceso (por ejemplo, litros de
  leche que pasan a elaboración se reciben como kg de cuajada).
- Cuando un parte del **último** proceso declara terminadas, el producto entra al depósito a costo
  estándar. El cierre lo ajusta al costo real.
- `gasto` de producción con `--proceso` se imputa directo; sin proceso se prorratea al cierre según la
  base del concepto. Los comerciales y administrativos van a resultados.

## Cierre del mes
```
python3 cli/costos.py inventario-proceso --proceso MAD --periodo 2026-11 --unidades 2500 --avance-mp 1 --avance-conv 0.5
python3 cli/costos.py cierre --periodo 2026-11            (simula: muestra el informe de costo de producción)
python3 cli/costos.py cierre --periodo 2026-11 --aplicar  (graba y BLOQUEA el período para siempre)
```
Requisitos: el mes anterior cerrado, y en cada proceso inicial + recibidas = terminadas + en proceso +
mermas. Si no cuadra, `ALTO` dice qué proceso y por cuánto (casi siempre falta el recuento de
`inventario-proceso`).

## Informes (solo lectura)
```
python3 cli/costos.py informe resumen      [--periodo P]   tablero: costo unitario, resultado, stock, alertas
python3 cli/costos.py informe costo-proceso --periodo P    informe de costo de producción (provisorio si el mes está abierto)
python3 cli/costos.py informe stock                         stock valuado a precio promedio ponderado
python3 cli/costos.py informe kardex --articulo LECHE [--periodo P]
python3 cli/costos.py informe margenes   --periodo P        margen bruto por producto y por cliente
python3 cli/costos.py informe resultados --periodo P        estado de resultados
python3 cli/costos.py informe equilibrio --periodo P        punto de equilibrio con la mezcla del mes (mes cerrado)
python3 cli/costos.py informe desvios    --periodo P        materia prima real contra receta (precio y cantidad)
python3 cli/costos.py informe evolucion [--articulo QCREMOSO] [--meses 6]
```
Agregar `--xlsx` guarda el informe en `salida/` (formato argentino). `--json` (antes del subcomando:
`python3 cli/costos.py --json informe resumen`) devuelve los datos crudos.

## Consultas
```
python3 cli/costos.py consulta comprobantes --tipo compra|venta|consumo|parte|horas|gasto [--periodo P] [--ultimos 20]
python3 cli/costos.py consulta saldo --articulo SAL
python3 cli/costos.py consulta auditoria [--ultimos 20]
python3 cli/costos.py respaldo [--dias 30]
python3 cli/verificar.py [--corto]
```

## Método
- Costeo por procesos, **promedio ponderado**, transferencia secuencial entre procesos.
- Unidades equivalentes por separado para materia prima y conversión (MOD + CIF).
- Merma normal: la absorben las unidades buenas. Merma anormal: 100 % de avance, va a pérdida del período.
- Stock a precio promedio ponderado. La diferencia entre costo estándar y real del producto terminado se
  reparte entre CMV y stock en proporción a lo vendido y a lo que queda.
