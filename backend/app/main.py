from __future__ import annotations

import base64
import hmac
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
import threading
from typing import Dict, List, Tuple

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .helpers.json_store import JsonStore

def repo_root() -> Path:
    # backend/app/main.py -> backend/app -> backend -> repo
    return Path(__file__).resolve().parents[2]


ROOT = repo_root()
PUBLIC_DIR = ROOT / "frontend" / "public"
FRONT_PRODUCTS_FILE = PUBLIC_DIR / "assets" / "data" / "products.json"
FRONT_VARIANTS_FILE = PUBLIC_DIR / "assets" / "data" / "product_variants.json"
BACKEND_DATA_DIR = ROOT / "backend" / "app" / "data"
DATA_FILE = Path(os.environ.get("ROMIX_PRODUCTS_FILE", BACKEND_DATA_DIR / "products.json"))
VARIANTS_FILE = BACKEND_DATA_DIR / "product_variants.json"
ORDERS_FILE = BACKEND_DATA_DIR / "orders.json"
templates = Jinja2Templates(directory=str(PUBLIC_DIR))

# Cache en memoria para evitar leer/parsing del JSON en cada request bajo carga
_products_cache: list[dict] | None = None
_products_mtime: float | None = None
_products_json_cache: str | None = None
_products_lock = RLock()

# Variantes en memoria
_variants: Dict[Tuple[str, str, str], dict] = {}
_variants_lock = threading.RLock()
_orders_lock = threading.Lock()

_products_store = JsonStore(DATA_FILE, default=[])
_variants_store = JsonStore(VARIANTS_FILE, default=[])
_orders_store = JsonStore(ORDERS_FILE, default=[])

# // ROMIX ADMIN
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "admin")
ADMIN_JWT_SECRET = os.environ.get("ADMIN_JWT_SECRET", "romix-admin-secret")
ADMIN_TOKEN_TTL = int(os.environ.get("ADMIN_TOKEN_TTL", "43200"))
_bearer = HTTPBearer(auto_error=False)


def slugify(text: str) -> str:
    if not text:
        return ""
    try:
        text = unicodedata.normalize("NFKD", text)
        text = "".join([c for c in text if not unicodedata.combining(c)])
    except Exception:
        pass
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def load_products() -> list[dict]:
    """Carga el listado de productos, reutilizando cache si el archivo no cambia."""
    global _products_cache, _products_mtime, _products_json_cache

    with _products_lock:
        # // ROMIX ADMIN
        if _products_cache is not None and _products_mtime == 0:
            return _products_cache
        if not DATA_FILE.exists():
            _products_cache = []
            _products_mtime = None
            _products_json_cache = "[]"
            return _products_cache

        mtime = DATA_FILE.stat().st_mtime
        if (
            _products_cache is not None
            and _products_mtime == mtime
            and _products_json_cache is not None
        ):
            return _products_cache

        data = _products_store.read() or []

        _products_cache = data
        _products_mtime = mtime
        _products_json_cache = json.dumps(_products_cache, ensure_ascii=False)
        return _products_cache


def products_json() -> str:
    """Devuelve la version en JSON pre-renderizada para inyectar en templates."""
    global _products_json_cache
    # // ROMIX ADMIN
    products = [p for p in load_products() if is_active_product(p)]
    with _products_lock:
        if _products_json_cache is None or _products_cache != products:
            _products_json_cache = json.dumps(products or [], ensure_ascii=False)
        return _products_json_cache


def normalize_text(value: str) -> str:
    if value is None:
        return ""
    txt = str(value).strip()
    if not txt:
        return ""
    try:
        txt = unicodedata.normalize("NFD", txt)
        txt = "".join([c for c in txt if not unicodedata.combining(c)])
    except Exception:
        pass
    return txt.lower()


# // ROMIX ADMIN
def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def encode_jwt(payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    signature = base64.urlsafe_b64encode(
        hmac.new(ADMIN_JWT_SECRET.encode("utf-8"), signing_input, digestmod="sha256").digest()
    ).decode("utf-8").rstrip("=")
    return f"{header_b64}.{payload_b64}.{signature}"


def decode_jwt(token: str) -> dict | None:
    try:
        header_b64, payload_b64, signature = token.split(".")
        signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
        expected = base64.urlsafe_b64encode(
            hmac.new(ADMIN_JWT_SECRET.encode("utf-8"), signing_input, digestmod="sha256").digest()
        ).decode("utf-8").rstrip("=")
        if not hmac.compare_digest(expected, signature):
            return None
        payload = json.loads(_b64url_decode(payload_b64))
        exp = payload.get("exp")
        if exp and time.time() > float(exp):
            return None
        return payload
    except Exception:
        return None


def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Unauthorized")
    payload = decode_jwt(credentials.credentials)
    if not payload or payload.get("sub") != ADMIN_USER:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return payload


def variants_file() -> Path:
    VARIANTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    return VARIANTS_FILE


def orders_file() -> Path:
    ORDERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    return ORDERS_FILE


def ensure_data_files() -> None:
    # // ROMIX ADMIN
    BACKEND_DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        if FRONT_PRODUCTS_FILE.exists():
            try:
                seed = json.loads(FRONT_PRODUCTS_FILE.read_text(encoding="utf-8") or "[]")
            except Exception:
                seed = []
        else:
            seed = []
        _products_store.write(seed)
    if not VARIANTS_FILE.exists():
        if FRONT_VARIANTS_FILE.exists():
            try:
                seed_variants = json.loads(
                    FRONT_VARIANTS_FILE.read_text(encoding="utf-8") or "[]"
                )
            except Exception:
                seed_variants = []
        else:
            seed_variants = build_variants_from_products(load_products())
        _variants_store.write(seed_variants)
    _orders_store.ensure_exists([])


def build_variants_from_products(products: list[dict]) -> list[dict]:
    variants: list[dict] = []
    for p in products:
        pid = p.get("id") or slugify(p.get("name", ""))
        colors = p.get("colors") or []
        sizes = p.get("sizes") or []
        if not colors:
            colors = [{"name": "Unico"}]
        if not sizes:
            sizes = [{"size": "U", "status": "available"}]
        for color in colors:
            color_name = color["name"] if isinstance(color, dict) else str(color)
            for size in sizes:
                size_name = size.get("size") if isinstance(size, dict) else str(size)
                status = str(size.get("status", "")).lower() if isinstance(size, dict) else ""
                if "out" in status or "unavail" in status:
                    stock = 0
                elif "low" in status:
                    stock = 2
                else:
                    stock = 5
                variants.append(
                    {
                        "id": f"{pid}-{slugify(color_name)}-{slugify(size_name)}",
                        "product_id": pid,
                        "color": color_name,
                        "size": size_name,
                        "stock": stock,
                    }
                )
    return variants


def load_variants(force: bool = False) -> dict:
    global _variants
    with _variants_lock:
        if _variants and not force:
            return _variants
        data = _variants_store.read() or []
        if not data:
            data = build_variants_from_products(load_products())
            _variants_store.write(data)
        _variants = {}
        for v in data:
            key = (
                str(v.get("product_id") or "").strip(),
                normalize_text(v.get("color", "")),
                normalize_text(v.get("size", "")),
            )
            if not key[0]:
                continue
            _variants[key] = {
                "product_id": v.get("product_id"),
                "color": v.get("color"),
                "size": v.get("size"),
                "stock": int(v.get("stock") or 0),
                "id": v.get("id") or "-".join(key),
            }
        return _variants


def persist_variants() -> None:
    payload = list(_variants.values())
    _variants_store.write(payload)


def persist_products(products: list[dict]) -> None:
    # // ROMIX ADMIN
    global _products_cache, _products_mtime, _products_json_cache
    _products_store.write(products)
    _products_cache = products
    _products_mtime = DATA_FILE.stat().st_mtime if DATA_FILE.exists() else None
    _products_json_cache = json.dumps(_products_cache or [], ensure_ascii=False)


def get_variant(product_id: str, color: str, size: str) -> dict | None:
    key = (str(product_id).strip(), normalize_text(color), normalize_text(size))
    return load_variants().get(key)


def is_active_product(p: dict) -> bool:
    if p is None:
        return False
    if "active" not in p:
        return True
    return bool(p.get("active"))


app = FastAPI(title="ROMIX API", version="1.0.0")

# Permitir consumir desde el mismo host y uso local
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # para desarrollo; ajustar en prod
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.on_event("startup")
def warm_products_cache():
    # Precalentamos cache para evitar latencia en las primeras peticiones
    ensure_data_files()
    load_products()
    load_variants(force=True)


@app.get("/api/products")
def get_products(section: str | None = None):
    products = load_products()
    products = [p for p in products if is_active_product(p)]
    if section:
        section = section.strip().lower()
        products = [p for p in products if str(p.get("section", "")).lower() == section]
    return products


@app.get("/api/products/{slug}")
def get_product(slug: str):
    products = load_products()
    for p in products:
        if slugify(p.get("name", "")) == slug and is_active_product(p):
            return p
    raise HTTPException(status_code=404, detail="Producto no encontrado")


@app.get("/api/search")
def search(q: str):
    qn = (q or "").strip().lower()
    if not qn:
        return []

    def score(p: dict) -> int:
        name = str(p.get("name", "")).lower()
        type_ = str(p.get("type", "")).lower()
        s = -1
        if name.startswith(qn):
            s = 100 - len(name)
        elif qn in name:
            s = 80 - name.index(qn)
        elif qn in type_:
            s = 60 - type_.index(qn)
        return s

    products = load_products()
    items = sorted(
        [p for p in products if score(p) >= 0], key=lambda p: score(p), reverse=True
    )[:12]
    return [
        {"name": p.get("name", ""), "type": p.get("type", ""), "slug": slugify(p.get("name", ""))}
        for p in items
    ]


# Vistas HTML renderizadas con Jinja (precargan productos en el cliente)
@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str | None = None):
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "products_json": products_json(),
            "query": q or "",
        },
    )


@app.get("/catalogo", response_class=HTMLResponse)
def catalog_page(request: Request, q: str | None = None):
    return templates.TemplateResponse(
        "catalogo.html",
        {
            "request": request,
            "products_json": products_json(),
            "query": q or "",
        },
    )


@app.get("/product/{slug}", response_class=HTMLResponse)
def product_page(request: Request, slug: str):
    products = [p for p in load_products() if is_active_product(p)]
    product = None
    for p in products:
        if slugify(p.get("name", "")) == slug:
            product = p
            break
    if not product:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return templates.TemplateResponse(
        "product.html",
        {
            "request": request,
            "product_json": json.dumps(product, ensure_ascii=False),
            "products_json": products_json(),
            "slug": slug,
        },
    )


def ensure_product_exists(product_id: str, allow_inactive: bool = False) -> dict:
    products = load_products()
    for p in products:
        pid = p.get("id") or slugify(p.get("name", ""))
        if str(pid) == str(product_id):
            if not allow_inactive and not is_active_product(p):
                break
            return p
    raise HTTPException(status_code=400, detail=f"Producto {product_id} inexistente")


def validate_and_reserve(items: List[dict]) -> Tuple[List[dict], List[dict]]:
    """Valida stock y retorna (updates, order_items) sin persistir todavia."""
    updates = []
    order_items = []
    insufficient = []
    with _variants_lock:
        variants = load_variants()
        for it in items:
            pid = str(it.get("productId") or "").strip()
            color = it.get("color") or ""
            size = it.get("size") or ""
            qty = int(it.get("qty") or 0)
            if not pid or not color or not size or qty <= 0:
                raise HTTPException(status_code=400, detail="Item invalido: productId, color, size y qty son obligatorios")
            ensure_product_exists(pid)
            key = (pid, normalize_text(color), normalize_text(size))
            variant = variants.get(key)
            if not variant:
                raise HTTPException(status_code=400, detail=f"No existe variante para productId={pid}, color={color}, talle={size}")
            if variant["stock"] < qty:
                insufficient.append(
                    {
                        "productId": pid,
                        "color": variant["color"],
                        "size": variant["size"],
                        "available": variant["stock"],
                        "requested": qty,
                    }
                )
        if insufficient:
            raise HTTPException(
                status_code=409,
                detail={"message": "Stock insuficiente", "items": insufficient},
            )
        for it in items:
            pid = str(it.get("productId"))
            color = it.get("color")
            size = it.get("size")
            qty = int(it.get("qty"))
            key = (pid, normalize_text(color), normalize_text(size))
            variant = variants[key]
            variant["stock"] -= qty
            if variant["stock"] < 0:
                variant["stock"] = 0
            updates.append(
                {
                    "productId": pid,
                    "color": variant["color"],
                    "size": variant["size"],
                    "stock": variant["stock"],
                }
            )
            order_items.append({"productId": pid, "color": variant["color"], "size": variant["size"], "qty": qty})
        persist_variants()
    return updates, order_items

@app.get("/api/variants")
def list_variants():
    return list(load_variants().values())


@app.post("/api/orders")
def create_order(body: dict):
    items = body.get("items") if isinstance(body, dict) else None
    if not items or not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items es requerido")
    with _orders_lock:
        updates, order_items = validate_and_reserve(items)
        order_id = os.urandom(8).hex()
        order_payload = {
            "id": order_id,
            "status": "created",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "items": order_items,
            "customer": body.get("customer") if isinstance(body, dict) else None,
            "whatsapp": body.get("whatsapp") if isinstance(body, dict) else None,
            "note": body.get("note") if isinstance(body, dict) else None,
        }
        orders = _orders_store.read() or []
        orders.append(order_payload)
        _orders_store.write(orders)
    return {"orderId": order_id, "updatedVariants": updates, "items": order_items}

# // ROMIX ADMIN
@app.get("/admin", response_class=HTMLResponse)
@app.get("/admin/", response_class=HTMLResponse)
def admin_ui():
    admin_path = PUBLIC_DIR / "admin" / "admin.html"
    if not admin_path.exists():
        raise HTTPException(status_code=404, detail="Admin UI no encontrada")
    return FileResponse(admin_path)


@app.post("/api/admin/login")
def admin_login(body: dict):
    username = (body or {}).get("username") or (body or {}).get("user")
    password = (body or {}).get("password") or (body or {}).get("pass")
    if not username or not password:
        raise HTTPException(status_code=400, detail="Credenciales requeridas")
    if str(username) != str(ADMIN_USER) or str(password) != str(ADMIN_PASS):
        raise HTTPException(status_code=401, detail="Credenciales invalidas")
    now = int(time.time())
    token = encode_jwt({"sub": ADMIN_USER, "iat": now, "exp": now + ADMIN_TOKEN_TTL})
    return {"token": token, "user": ADMIN_USER}


@app.get("/api/admin/dashboard")
def admin_dashboard(_: dict = Depends(require_admin)):
    products = load_products()
    variants = list(load_variants().values())
    orders = _orders_store.read() or []
    total_by_product = {}
    for v in variants:
        pid = v.get("product_id")
        total_by_product[pid] = total_by_product.get(pid, 0) + int(v.get("stock") or 0)
    low_stock = [v for v in variants if 0 < int(v.get("stock") or 0) <= 3]
    out_products = [p for p in products if total_by_product.get(p.get("id") or slugify(p.get("name", "")), 0) <= 0]
    recent = sorted(
        orders,
        key=lambda o: o.get("createdAt") or "",
        reverse=True,
    )[:6]
    return {
        "ordersTotal": len(orders),
        "productsTotal": len(products),
        "lowStockVariants": len(low_stock),
        "outOfStockProducts": len(out_products),
        "recentOrders": recent,
    }


@app.get("/api/admin/products")
def admin_products(_: dict = Depends(require_admin)):
    return load_products()


@app.post("/api/admin/products")
def admin_create_product(body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name es requerido")
    products = load_products()
    pid = str(payload.get("id") or slugify(name))
    if any(str(p.get("id") or slugify(p.get("name", ""))) == pid for p in products):
        raise HTTPException(status_code=400, detail="Producto ya existe")
    product = {**payload, "id": pid}
    if "active" not in product:
        product["active"] = True
    product["updatedAt"] = datetime.now(timezone.utc).isoformat()
    products.append(product)
    persist_products(products)
    return product


@app.put("/api/admin/products/{product_id}")
def admin_update_product(product_id: str, body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    products = load_products()
    updated = None
    for idx, p in enumerate(products):
        pid = str(p.get("id") or slugify(p.get("name", "")))
        if pid == product_id:
            merged = {**p, **payload}
            merged["id"] = pid
            merged["updatedAt"] = datetime.now(timezone.utc).isoformat()
            products[idx] = merged
            updated = merged
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    persist_products(products)
    return updated


@app.patch("/api/admin/products/{product_id}/active")
def admin_toggle_product(product_id: str, body: dict | None = None, _: dict = Depends(require_admin)):
    products = load_products()
    updated = None
    for idx, p in enumerate(products):
        pid = str(p.get("id") or slugify(p.get("name", "")))
        if pid == product_id:
            next_active = body.get("active") if isinstance(body, dict) and "active" in body else (not bool(p.get("active", True)))
            p["active"] = bool(next_active)
            p["updatedAt"] = datetime.now(timezone.utc).isoformat()
            products[idx] = p
            updated = p
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    persist_products(products)
    return updated


@app.get("/api/admin/variants")
def admin_variants(_: dict = Depends(require_admin)):
    return list(load_variants().values())


@app.post("/api/admin/variants")
def admin_create_variant(body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    pid = str(payload.get("productId") or payload.get("product_id") or "").strip()
    color = str(payload.get("color") or "").strip()
    size = str(payload.get("size") or "").strip()
    stock = int(payload.get("stock") or 0)
    if not pid or not color or not size:
        raise HTTPException(status_code=400, detail="productId, color y size son requeridos")
    ensure_product_exists(pid, allow_inactive=True)
    key = (pid, normalize_text(color), normalize_text(size))
    with _variants_lock:
        variants = load_variants()
        if key in variants:
            raise HTTPException(status_code=400, detail="Variante ya existe")
        variant_id = payload.get("id") or f"{pid}-{slugify(color)}-{slugify(size)}"
        variants[key] = {
            "id": variant_id,
            "product_id": pid,
            "color": color,
            "size": size,
            "stock": max(0, stock),
        }
        persist_variants()
    return variants[key]


@app.put("/api/admin/variants/bulk")
def admin_update_variants_bulk(body: dict, _: dict = Depends(require_admin)):
    updates = body.get("updates") if isinstance(body, dict) else body
    if not updates or not isinstance(updates, list):
        raise HTTPException(status_code=400, detail="updates es requerido")
    updated = []
    with _variants_lock:
        variants = load_variants()
        for it in updates:
            variant_id = str(it.get("variantId") or it.get("id") or "")
            stock = int(it.get("stock") or 0)
            for key, v in variants.items():
                if str(v.get("id")) == variant_id:
                    v["stock"] = max(0, stock)
                    variants[key] = v
                    updated.append(v)
                    break
        persist_variants()
    return {"updated": updated}

@app.put("/api/admin/variants/{variant_id}")
def admin_update_variant(variant_id: str, body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    with _variants_lock:
        variants = load_variants()
        target_key = None
        for key, v in variants.items():
            if str(v.get("id")) == variant_id:
                target_key = key
                break
        if not target_key:
            raise HTTPException(status_code=404, detail="Variante no encontrada")
        current = variants[target_key]
        pid = str(payload.get("product_id") or payload.get("productId") or current.get("product_id"))
        color = str(payload.get("color") or current.get("color"))
        size = str(payload.get("size") or current.get("size"))
        stock = int(payload.get("stock", current.get("stock") or 0))
        new_key = (pid, normalize_text(color), normalize_text(size))
        if new_key != target_key:
            variants.pop(target_key, None)
        variants[new_key] = {
            "id": current.get("id"),
            "product_id": pid,
            "color": color,
            "size": size,
            "stock": max(0, stock),
        }
        persist_variants()
        return variants[new_key]


@app.patch("/api/admin/variants/{variant_id}/stock")
def admin_update_variant_stock(variant_id: str, body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    stock = int(payload.get("stock") or 0)
    with _variants_lock:
        variants = load_variants()
        for key, v in variants.items():
            if str(v.get("id")) == variant_id:
                v["stock"] = max(0, stock)
                variants[key] = v
                persist_variants()
                return v
    raise HTTPException(status_code=404, detail="Variante no encontrada")



@app.get("/api/admin/orders")
def admin_orders(_: dict = Depends(require_admin)):
    orders = _orders_store.read() or []
    orders = sorted(orders, key=lambda o: o.get("createdAt") or "", reverse=True)
    return orders


@app.get("/api/admin/orders/{order_id}")
def admin_order_detail(order_id: str, _: dict = Depends(require_admin)):
    orders = _orders_store.read() or []
    for order in orders:
        if str(order.get("id")) == order_id:
            return order
    raise HTTPException(status_code=404, detail="Pedido no encontrado")


@app.patch("/api/admin/orders/{order_id}")
def admin_update_order(order_id: str, body: dict, _: dict = Depends(require_admin)):
    payload = body if isinstance(body, dict) else {}
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"confirmed", "cancelled"}:
        raise HTTPException(status_code=400, detail="status invalido")
    with _orders_lock:
        orders = _orders_store.read() or []
        updated = None
        for order in orders:
            if str(order.get("id")) == order_id:
                previous = order.get("status")
                order["status"] = status
                order["updatedAt"] = datetime.now(timezone.utc).isoformat()
                if status == "cancelled" and not order.get("stockReturned") and previous != "cancelled":
                    with _variants_lock:
                        variants = load_variants()
                        for item in order.get("items", []):
                            pid = str(item.get("productId") or "")
                            color = item.get("color") or ""
                            size = item.get("size") or ""
                            qty = int(item.get("qty") or 0)
                            key = (pid, normalize_text(color), normalize_text(size))
                            variant = variants.get(key)
                            if not variant:
                                continue
                            variant["stock"] = max(0, int(variant.get("stock") or 0) + qty)
                            variants[key] = variant
                        persist_variants()
                    order["stockReturned"] = True
                updated = order
                break
        if not updated:
            raise HTTPException(status_code=404, detail="Pedido no encontrado")
        _orders_store.write(orders)
    return updated

# Servir estaticos desde el frontend publico
app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="static")







