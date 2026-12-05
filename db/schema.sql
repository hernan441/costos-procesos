-- Sistema de Costos por Procesos — esquema v1
-- SQLite (SQL estándar en lo posible, para poder migrar a PostgreSQL).
--
-- Cuatro grupos de tablas, como en un ERP:
--   1. Maestros            datos que cambian poco
--   2. Movimientos         solo se agregan filas; un error se corrige con una anulación
--   3. Resultados cierre   los calcula el motor; quedan bloqueados al cerrar el período
--   4. Control             auditoría, numeradores, versión del esquema
--
-- Importes en pesos (REAL, redondeados a 2 decimales por el motor).
-- Fechas ISO (AAAA-MM-DD); períodos 'AAAA-MM'.

PRAGMA foreign_keys = ON;

-- ───────────────────────── 4. Control ─────────────────────────
CREATE TABLE schema_version (
    version   INTEGER PRIMARY KEY,
    aplicada  TEXT NOT NULL
);

CREATE TABLE numeradores (
    tipo    TEXT PRIMARY KEY,          -- COMPRA, CONSUMO, PARTE, HORAS, GASTO, VENTA, INVPROC
    ultimo  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE auditoria (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    usuario      TEXT NOT NULL,
    accion       TEXT NOT NULL,          -- alta, compra, anulacion, cierre, ...
    tabla        TEXT NOT NULL,
    registro_id  TEXT,
    detalle      TEXT                    -- JSON
);

-- ───────────────────────── 1. Maestros ─────────────────────────
CREATE TABLE empresa (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    razon_social  TEXT NOT NULL,
    cuit          TEXT,
    rubro         TEXT,
    moneda        TEXT NOT NULL DEFAULT 'ARS'
);

CREATE TABLE parametros (
    clave        TEXT PRIMARY KEY,
    valor        TEXT NOT NULL,
    descripcion  TEXT
);

CREATE TABLE periodos (
    id          TEXT PRIMARY KEY CHECK (id GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
    desde       TEXT NOT NULL,
    hasta       TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'cerrado')),
    cerrado_en  TEXT
);

CREATE TABLE unidades (
    codigo       TEXT PRIMARY KEY,
    descripcion  TEXT NOT NULL
);

CREATE TABLE articulos (
    codigo          TEXT PRIMARY KEY,
    descripcion     TEXT NOT NULL,
    tipo            TEXT NOT NULL CHECK (tipo IN ('insumo', 'terminado')),
    unidad          TEXT NOT NULL REFERENCES unidades(codigo),
    stock_minimo    REAL NOT NULL DEFAULT 0,
    costo_estandar  REAL NOT NULL DEFAULT 0,   -- terminados: valor de ingreso provisorio hasta el cierre
    activo          INTEGER NOT NULL DEFAULT 1
);

-- Una línea de producción = una secuencia de procesos que termina en un producto.
CREATE TABLE lineas (
    codigo              TEXT PRIMARY KEY,
    nombre              TEXT NOT NULL,
    articulo_terminado  TEXT NOT NULL UNIQUE REFERENCES articulos(codigo),
    activo              INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE procesos (
    codigo   TEXT PRIMARY KEY,
    nombre   TEXT NOT NULL,
    linea    TEXT NOT NULL REFERENCES lineas(codigo),
    orden    INTEGER NOT NULL,
    unidad   TEXT NOT NULL REFERENCES unidades(codigo),   -- unidad física en la que se mide el proceso
    activo   INTEGER NOT NULL DEFAULT 1,
    UNIQUE (linea, orden)
);

CREATE TABLE proveedores (
    codigo        TEXT PRIMARY KEY,
    razon_social  TEXT NOT NULL,
    cuit          TEXT,
    activo        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE clientes (
    codigo        TEXT PRIMARY KEY,
    razon_social  TEXT NOT NULL,
    cuit          TEXT,
    activo        INTEGER NOT NULL DEFAULT 1
);

-- Receta estándar: cuánto insumo consume cada proceso por unidad de producto terminado.
CREATE TABLE receta_lineas (
    id                  INTEGER PRIMARY KEY,
    linea               TEXT NOT NULL REFERENCES lineas(codigo),
    proceso             TEXT NOT NULL REFERENCES procesos(codigo),
    articulo            TEXT NOT NULL REFERENCES articulos(codigo),
    cantidad_por_unidad REAL NOT NULL CHECK (cantidad_por_unidad > 0),
    precio_estandar     REAL NOT NULL DEFAULT 0,
    UNIQUE (proceso, articulo)
);

CREATE TABLE categorias_mod (
    codigo       TEXT PRIMARY KEY,
    descripcion  TEXT NOT NULL,
    costo_hora   REAL NOT NULL CHECK (costo_hora >= 0)    -- con cargas sociales incluidas
);

CREATE TABLE bases_prorrateo (
    codigo       TEXT PRIMARY KEY,       -- horas_mod, partes_iguales, directo
    descripcion  TEXT NOT NULL
);

CREATE TABLE conceptos_gasto (
    codigo         TEXT PRIMARY KEY,
    descripcion    TEXT NOT NULL,
    funcion        TEXT NOT NULL CHECK (funcion IN ('produccion', 'comercial', 'administracion')),
    comportamiento TEXT NOT NULL CHECK (comportamiento IN ('fijo', 'variable')),
    base           TEXT NOT NULL DEFAULT 'horas_mod' REFERENCES bases_prorrateo(codigo)
);

-- ───────────────────────── 2. Movimientos ─────────────────────────
-- Todas las tablas de movimientos tienen `anula`: una anulación es una fila nueva
-- con cantidades e importes con el signo contrario, que apunta a la original.

CREATE TABLE lotes (
    codigo                TEXT PRIMARY KEY,
    linea                 TEXT NOT NULL REFERENCES lineas(codigo),
    fecha_inicio          TEXT NOT NULL,
    cantidad_planificada  REAL,
    observaciones         TEXT
);

CREATE TABLE compras (
    id               INTEGER PRIMARY KEY,
    numero           INTEGER NOT NULL,
    fecha            TEXT NOT NULL,
    periodo          TEXT NOT NULL REFERENCES periodos(id),
    proveedor        TEXT NOT NULL REFERENCES proveedores(codigo),
    comprobante      TEXT,
    neto             REAL NOT NULL,
    iva              REAL NOT NULL DEFAULT 0,
    total            REAL NOT NULL,
    anula            INTEGER REFERENCES compras(id),
    creado_en        TEXT NOT NULL
);

CREATE TABLE compra_lineas (
    id               INTEGER PRIMARY KEY,
    compra           INTEGER NOT NULL REFERENCES compras(id),
    articulo         TEXT NOT NULL REFERENCES articulos(codigo),
    cantidad         REAL NOT NULL,
    precio_unitario  REAL NOT NULL,
    importe          REAL NOT NULL
);

CREATE TABLE movimientos_stock (
    id              INTEGER PRIMARY KEY,
    fecha           TEXT NOT NULL,
    periodo         TEXT NOT NULL REFERENCES periodos(id),
    articulo        TEXT NOT NULL REFERENCES articulos(codigo),
    tipo            TEXT NOT NULL CHECK (tipo IN ('compra', 'consumo', 'produccion', 'venta',
                                                  'ajuste_costo', 'anulacion')),
    cantidad        REAL NOT NULL,       -- + ingreso, − egreso
    costo_unitario  REAL NOT NULL,
    importe         REAL NOT NULL,       -- + ingreso, − egreso
    saldo_cantidad  REAL NOT NULL,
    saldo_importe   REAL NOT NULL,
    costo_promedio  REAL NOT NULL,
    doc_tipo        TEXT NOT NULL,
    doc_id          INTEGER,
    creado_en       TEXT NOT NULL
);
CREATE INDEX ix_mov_articulo ON movimientos_stock(articulo, id);

CREATE TABLE consumos (
    id              INTEGER PRIMARY KEY,
    numero          INTEGER NOT NULL,
    fecha           TEXT NOT NULL,
    periodo         TEXT NOT NULL REFERENCES periodos(id),
    proceso         TEXT NOT NULL REFERENCES procesos(codigo),
    lote            TEXT REFERENCES lotes(codigo),
    articulo        TEXT NOT NULL REFERENCES articulos(codigo),
    cantidad        REAL NOT NULL,
    costo_unitario  REAL NOT NULL,
    importe         REAL NOT NULL,
    anula           INTEGER REFERENCES consumos(id),
    creado_en       TEXT NOT NULL
);

CREATE TABLE partes_proceso (
    id             INTEGER PRIMARY KEY,
    numero         INTEGER NOT NULL,
    fecha          TEXT NOT NULL,
    periodo        TEXT NOT NULL REFERENCES periodos(id),
    proceso        TEXT NOT NULL REFERENCES procesos(codigo),
    lote           TEXT REFERENCES lotes(codigo),
    recibidas      REAL NOT NULL DEFAULT 0,   -- puestas en proceso (o recibidas del proceso anterior)
    terminadas     REAL NOT NULL DEFAULT 0,   -- terminadas y transferidas (al siguiente o al depósito)
    merma_normal   REAL NOT NULL DEFAULT 0,
    merma_anormal  REAL NOT NULL DEFAULT 0,
    observaciones  TEXT,
    anula          INTEGER REFERENCES partes_proceso(id),
    creado_en      TEXT NOT NULL
);

-- Producción en proceso al cierre (toma de inventario): una por proceso y período.
CREATE TABLE inventario_proceso (
    id           INTEGER PRIMARY KEY,
    periodo      TEXT NOT NULL REFERENCES periodos(id),
    proceso      TEXT NOT NULL REFERENCES procesos(codigo),
    unidades     REAL NOT NULL CHECK (unidades >= 0),
    avance_mp    REAL NOT NULL CHECK (avance_mp BETWEEN 0 AND 1),
    avance_conv  REAL NOT NULL CHECK (avance_conv BETWEEN 0 AND 1),
    fecha        TEXT NOT NULL,
    creado_en    TEXT NOT NULL,
    reemplaza    INTEGER REFERENCES inventario_proceso(id)   -- recuento corregido
);

CREATE TABLE horas_mod (
    id          INTEGER PRIMARY KEY,
    numero      INTEGER NOT NULL,
    fecha       TEXT NOT NULL,
    periodo     TEXT NOT NULL REFERENCES periodos(id),
    proceso     TEXT NOT NULL REFERENCES procesos(codigo),
    categoria   TEXT NOT NULL REFERENCES categorias_mod(codigo),
    horas       REAL NOT NULL,
    costo_hora  REAL NOT NULL,
    importe     REAL NOT NULL,
    anula       INTEGER REFERENCES horas_mod(id),
    creado_en   TEXT NOT NULL
);

CREATE TABLE gastos (
    id           INTEGER PRIMARY KEY,
    numero       INTEGER NOT NULL,
    fecha        TEXT NOT NULL,
    periodo      TEXT NOT NULL REFERENCES periodos(id),
    concepto     TEXT NOT NULL REFERENCES conceptos_gasto(codigo),
    proceso      TEXT REFERENCES procesos(codigo),      -- si se conoce el proceso, se imputa directo
    proveedor    TEXT REFERENCES proveedores(codigo),
    comprobante  TEXT,
    importe      REAL NOT NULL,
    anula        INTEGER REFERENCES gastos(id),
    creado_en    TEXT NOT NULL
);

CREATE TABLE ventas (
    id           INTEGER PRIMARY KEY,
    numero       INTEGER NOT NULL,
    fecha        TEXT NOT NULL,
    periodo      TEXT NOT NULL REFERENCES periodos(id),
    cliente      TEXT NOT NULL REFERENCES clientes(codigo),
    comprobante  TEXT,
    neto         REAL NOT NULL,
    iva          REAL NOT NULL DEFAULT 0,
    total        REAL NOT NULL,
    anula        INTEGER REFERENCES ventas(id),
    creado_en    TEXT NOT NULL
);

CREATE TABLE venta_lineas (
    id               INTEGER PRIMARY KEY,
    venta            INTEGER NOT NULL REFERENCES ventas(id),
    articulo         TEXT NOT NULL REFERENCES articulos(codigo),
    cantidad         REAL NOT NULL,
    precio_unitario  REAL NOT NULL,
    importe          REAL NOT NULL,
    costo_unitario   REAL NOT NULL,
    costo_total      REAL NOT NULL
);

-- Costo de la mercadería vendida: una fila por línea de venta, más el ajuste de cierre.
CREATE TABLE cmv (
    id           INTEGER PRIMARY KEY,
    periodo      TEXT NOT NULL REFERENCES periodos(id),
    articulo     TEXT NOT NULL REFERENCES articulos(codigo),
    tipo         TEXT NOT NULL CHECK (tipo IN ('venta', 'anulacion', 'ajuste_cierre')),
    venta_linea  INTEGER REFERENCES venta_lineas(id),
    cantidad     REAL NOT NULL,
    importe      REAL NOT NULL,
    creado_en    TEXT NOT NULL
);

-- ───────────────────────── 3. Resultados del cierre ─────────────────────────
CREATE TABLE cierres (
    periodo     TEXT PRIMARY KEY REFERENCES periodos(id),
    cerrado_en  TEXT NOT NULL,
    usuario     TEXT NOT NULL,
    resumen     TEXT NOT NULL            -- JSON con los totales del cierre
);

-- Informe de costo de producción: una fila por proceso y período (promedio ponderado).
CREATE TABLE costo_proceso_periodo (
    periodo         TEXT NOT NULL REFERENCES periodos(id),
    proceso         TEXT NOT NULL REFERENCES procesos(codigo),
    -- unidades físicas
    ini_unidades    REAL NOT NULL, recibidas REAL NOT NULL, terminadas REAL NOT NULL,
    fin_unidades    REAL NOT NULL, merma_normal REAL NOT NULL, merma_anormal REAL NOT NULL,
    avance_mp       REAL NOT NULL, avance_conv REAL NOT NULL,
    -- costos del inventario inicial (vienen del cierre anterior)
    ini_tp REAL NOT NULL, ini_mp REAL NOT NULL, ini_conv REAL NOT NULL,
    -- costos del período
    per_tp REAL NOT NULL, per_mp REAL NOT NULL, per_mod REAL NOT NULL,
    per_cif REAL NOT NULL, per_cif_variable REAL NOT NULL,
    -- unidades equivalentes y costos unitarios
    ue_tp REAL NOT NULL, ue_mp REAL NOT NULL, ue_conv REAL NOT NULL,
    cu_tp REAL NOT NULL, cu_mp REAL NOT NULL, cu_conv REAL NOT NULL, cu_total REAL NOT NULL,
    -- destino del costo
    costo_terminadas REAL NOT NULL,
    fin_tp REAL NOT NULL, fin_mp REAL NOT NULL, fin_conv REAL NOT NULL,
    costo_merma_anormal REAL NOT NULL,
    PRIMARY KEY (periodo, proceso)
);

CREATE TABLE cif_prorrateo (
    periodo     TEXT NOT NULL REFERENCES periodos(id),
    concepto    TEXT NOT NULL REFERENCES conceptos_gasto(codigo),
    proceso     TEXT NOT NULL REFERENCES procesos(codigo),
    base_valor  REAL NOT NULL,
    importe     REAL NOT NULL,
    PRIMARY KEY (periodo, concepto, proceso)
);

CREATE TABLE costo_lote (
    periodo      TEXT NOT NULL REFERENCES periodos(id),
    lote         TEXT NOT NULL REFERENCES lotes(codigo),
    terminadas   REAL NOT NULL,
    costo_total  REAL NOT NULL,
    PRIMARY KEY (periodo, lote)
);

CREATE TABLE valuacion_stock (
    periodo         TEXT NOT NULL REFERENCES periodos(id),
    articulo        TEXT NOT NULL REFERENCES articulos(codigo),
    cantidad        REAL NOT NULL,
    costo_promedio  REAL NOT NULL,
    importe         REAL NOT NULL,
    PRIMARY KEY (periodo, articulo)
);

-- ───────────────────────── Reglas que la base hace cumplir sola ─────────────────────────
-- Los movimientos no se modifican ni se borran nunca.
CREATE TRIGGER compras_sin_update BEFORE UPDATE ON compras BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER compras_sin_delete BEFORE DELETE ON compras BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER compra_lineas_sin_update BEFORE UPDATE ON compra_lineas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER compra_lineas_sin_delete BEFORE DELETE ON compra_lineas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER mov_sin_update BEFORE UPDATE ON movimientos_stock BEGIN SELECT RAISE(ABORT, 'El kardex no se modifica.'); END;
CREATE TRIGGER mov_sin_delete BEFORE DELETE ON movimientos_stock BEGIN SELECT RAISE(ABORT, 'El kardex no se borra.'); END;
CREATE TRIGGER consumos_sin_update BEFORE UPDATE ON consumos BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER consumos_sin_delete BEFORE DELETE ON consumos BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER partes_sin_update BEFORE UPDATE ON partes_proceso BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER partes_sin_delete BEFORE DELETE ON partes_proceso BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER invproc_sin_update BEFORE UPDATE ON inventario_proceso BEGIN SELECT RAISE(ABORT, 'Un recuento no se modifica: se carga uno nuevo que lo reemplaza.'); END;
CREATE TRIGGER invproc_sin_delete BEFORE DELETE ON inventario_proceso BEGIN SELECT RAISE(ABORT, 'Un recuento no se borra.'); END;
CREATE TRIGGER horas_sin_update BEFORE UPDATE ON horas_mod BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER horas_sin_delete BEFORE DELETE ON horas_mod BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER gastos_sin_update BEFORE UPDATE ON gastos BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER gastos_sin_delete BEFORE DELETE ON gastos BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER ventas_sin_update BEFORE UPDATE ON ventas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER ventas_sin_delete BEFORE DELETE ON ventas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER venta_lineas_sin_update BEFORE UPDATE ON venta_lineas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se modifican: se anulan.'); END;
CREATE TRIGGER venta_lineas_sin_delete BEFORE DELETE ON venta_lineas BEGIN SELECT RAISE(ABORT, 'Los comprobantes no se borran: se anulan.'); END;
CREATE TRIGGER cmv_sin_update BEFORE UPDATE ON cmv BEGIN SELECT RAISE(ABORT, 'El CMV no se modifica.'); END;
CREATE TRIGGER cmv_sin_delete BEFORE DELETE ON cmv BEGIN SELECT RAISE(ABORT, 'El CMV no se borra.'); END;
CREATE TRIGGER auditoria_sin_update BEFORE UPDATE ON auditoria BEGIN SELECT RAISE(ABORT, 'La auditoría no se modifica.'); END;
CREATE TRIGGER auditoria_sin_delete BEFORE DELETE ON auditoria BEGIN SELECT RAISE(ABORT, 'La auditoría no se borra.'); END;
CREATE TRIGGER cierres_sin_delete BEFORE DELETE ON cierres BEGIN SELECT RAISE(ABORT, 'Un cierre no se borra.'); END;
CREATE TRIGGER periodo_no_se_reabre BEFORE UPDATE OF estado ON periodos
    WHEN OLD.estado = 'cerrado' BEGIN SELECT RAISE(ABORT, 'Un período cerrado no se reabre.'); END;

-- Nada entra en un período que no esté abierto.
CREATE TRIGGER compras_periodo BEFORE INSERT ON compras WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER mov_periodo BEFORE INSERT ON movimientos_stock WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER consumos_periodo BEFORE INSERT ON consumos WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER partes_periodo BEFORE INSERT ON partes_proceso WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER invproc_periodo BEFORE INSERT ON inventario_proceso WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER horas_periodo BEFORE INSERT ON horas_mod WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER gastos_periodo BEFORE INSERT ON gastos WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER ventas_periodo BEFORE INSERT ON ventas WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
CREATE TRIGGER cmv_periodo BEFORE INSERT ON cmv WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período no está abierto.'); END;
-- Los resultados de un período cerrado quedan congelados.
CREATE TRIGGER cpp_cerrado_ins BEFORE INSERT ON costo_proceso_periodo WHEN (SELECT estado FROM periodos WHERE id = NEW.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período está cerrado.'); END;
CREATE TRIGGER cpp_cerrado_del BEFORE DELETE ON costo_proceso_periodo WHEN (SELECT estado FROM periodos WHERE id = OLD.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período está cerrado.'); END;
CREATE TRIGGER cpp_sin_update BEFORE UPDATE ON costo_proceso_periodo BEGIN SELECT RAISE(ABORT, 'Los resultados se recalculan, no se editan.'); END;
CREATE TRIGGER cif_cerrado_del BEFORE DELETE ON cif_prorrateo WHEN (SELECT estado FROM periodos WHERE id = OLD.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período está cerrado.'); END;
CREATE TRIGGER val_cerrado_del BEFORE DELETE ON valuacion_stock WHEN (SELECT estado FROM periodos WHERE id = OLD.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período está cerrado.'); END;
CREATE TRIGGER lote_cerrado_del BEFORE DELETE ON costo_lote WHEN (SELECT estado FROM periodos WHERE id = OLD.periodo) IS NOT 'abierto' BEGIN SELECT RAISE(ABORT, 'El período está cerrado.'); END;

-- ───────────────────────── Datos fijos ─────────────────────────
INSERT INTO bases_prorrateo (codigo, descripcion) VALUES
    ('horas_mod',      'En proporción a las horas de mano de obra directa de cada proceso'),
    ('partes_iguales', 'En partes iguales entre los procesos con actividad'),
    ('directo',        'Imputado directamente al proceso indicado en el gasto');

INSERT INTO parametros (clave, valor, descripcion) VALUES
    ('metodo_costeo',       'promedio_ponderado', 'Costeo por procesos con promedio ponderado'),
    ('metodo_valuacion',    'ppp',                'Stock valuado a precio promedio ponderado'),
    ('mod_comportamiento',  'fijo',               'La mano de obra se trata como costo fijo en el punto de equilibrio'),
    ('umbral_desvio',       '0.10',               'Desvío real contra estándar que dispara una alerta (10 %)'),
    ('tolerancia_unidades', '0.001',              'Diferencia admitida al cuadrar unidades físicas de un proceso');

INSERT INTO numeradores (tipo) VALUES ('COMPRA'), ('CONSUMO'), ('PARTE'), ('HORAS'), ('GASTO'), ('VENTA');

INSERT INTO schema_version (version, aplicada) VALUES (1, datetime('now'));
