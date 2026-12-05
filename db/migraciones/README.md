# Migraciones

Cada cambio de esquema posterior a la v1 va en un archivo `NNN_descripcion.sql`
(NNN = número de versión, empezando en 002). `db/conexion.py` aplica en orden las
que falten y registra cada una en `schema_version`. Una migración aplicada no se
edita nunca: si hay que corregirla, se escribe otra.
