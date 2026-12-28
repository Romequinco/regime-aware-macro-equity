# S&P 500 histórico (1990-01-02 a 2026-01-30)

Composición diaria del índice y precios de sus 1.289 empresas. Es el fichero original, que viene de un profesor del máster,
partido por años y sin perder nada. Pendiente: tener el permiso por escrito y saber el proveedor, para citarlo.

- `precios/AAAA.parquet`: una fila por empresa y sesión. `close` y compañía van ajustados por splits y dividendos;
  `unadjusted_close` es el cierre que se vio. `in_sp500`: 1 si ese día era miembro.
- `empresas.parquet`: símbolo, nombre y sector de cada `assetid`. **Son los finales**: no los uses en fechas pasadas.

No lo leas directamente: usa las tools o [`sp500_master`](../../src/ingesta/mercados_series/README.md#sp-500-histórico),
que quitan lo que entonces no se sabía.
