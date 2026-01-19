# ROMIX Admin

## Login admin
- Definir `ADMIN_USER` y `ADMIN_PASS` en el entorno del backend.
- Opcional: `ADMIN_JWT_SECRET` y `ADMIN_TOKEN_TTL` (segundos).
- Acceder a `/admin` en el backend y autenticarse.

## Productos
- En la pestana "Productos", usar "Agregar producto" o "Editar".
- Cambios guardan en `backend/app/data/products.json`.
- La activacion/desactivacion oculta productos en el catalogo publico.

## Stock
- En la pestana "Stock", usar "Editar" por producto.
- Guardado en `backend/app/data/product_variants.json` (bulk update).

## Pedidos
- En la pestana "Pedidos", abrir un pedido y Confirmar/Cancelar.
- Cancelar devuelve el stock solo una vez.
- Pedidos se guardan en `backend/app/data/orders.json`.

## Bugfix home Agregar
- En `index.html`, el boton "Agregar" usa `data-add-product`.
- Verificar: abrir el home, click "Agregar" en un producto.
- Debe sumar 1 item, del producto correcto, sin duplicar.
