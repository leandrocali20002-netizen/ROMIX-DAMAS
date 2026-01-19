(() => {
  const TOKEN_KEY = 'romixAdminToken';
  const state = {
    token: localStorage.getItem(TOKEN_KEY),
    products: [],
    variants: [],
    orders: [],
    dashboard: {},
  };

  const dom = {
    app: document.getElementById('admin-app'),
    loginPanel: document.getElementById('login-panel'),
    loginForm: document.getElementById('login-form'),
    loginUser: document.getElementById('login-user'),
    loginPass: document.getElementById('login-pass'),
    loginError: document.getElementById('login-error'),
    tabs: Array.from(document.querySelectorAll('.tab')),
    panels: Array.from(document.querySelectorAll('.tab-panel')),
    logoutBtn: document.getElementById('logout-btn'),
    adminUser: document.getElementById('admin-user'),
    statOrders: document.getElementById('stat-orders'),
    statProducts: document.getElementById('stat-products'),
    statLow: document.getElementById('stat-low'),
    statOut: document.getElementById('stat-out'),
    recentOrders: document.getElementById('recent-orders'),
    recentCount: document.getElementById('recent-count'),
    addProductBtn: document.getElementById('add-product-btn'),
    productSearch: document.getElementById('product-search'),
    productSectionFilter: document.getElementById('product-section-filter'),
    productTypeFilter: document.getElementById('product-type-filter'),
    productsList: document.getElementById('products-list'),
    stockTable: document.getElementById('stock-table'),
    orderSearch: document.getElementById('order-search'),
    orderStatusFilter: document.getElementById('order-status-filter'),
    ordersTable: document.getElementById('orders-table'),
    modalOverlay: document.getElementById('modal-overlay'),
    modalHost: document.getElementById('modal-host'),
  };

  function slugify(text) {
    return String(text || '')
      .toLowerCase()
      .normalize('NFD')
      .replace(/\p{Diacritic}+/gu, '')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  function productId(product) {
    return product && (product.id || slugify(product.name || ''));
  }

  function formatDate(value) {
    if (!value) return '—';
    const dt = new Date(value);
    if (Number.isNaN(dt.getTime())) return '—';
    return dt.toLocaleString('es-AR');
  }

  async function apiFetch(path, options = {}) {
    const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    const resp = await fetch(path, { ...options, headers });
    if (resp.status === 401) {
      setAuth(null);
      throw new Error('unauthorized');
    }
    return resp;
  }

  function setAuth(token) {
    state.token = token;
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
      dom.loginPanel.style.display = 'none';
      dom.app.style.display = 'grid';
      if (!dom.adminUser.textContent) dom.adminUser.textContent = 'admin';
    } else {
      localStorage.removeItem(TOKEN_KEY);
      dom.loginPanel.style.display = 'grid';
      dom.app.style.display = 'none';
    }
  }

  async function login(username, password) {
    dom.loginError.textContent = '';
    const resp = await fetch('/api/admin/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    if (!resp.ok) {
      dom.loginError.textContent = 'Credenciales invalidas.';
      return;
    }
    const data = await resp.json();
    dom.adminUser.textContent = data.user || 'admin';
    setAuth(data.token);
    await refreshAll();
  }

  async function fetchDashboard() {
    const resp = await apiFetch('/api/admin/dashboard');
    state.dashboard = resp.ok ? await resp.json() : {};
    renderDashboard();
  }

  async function fetchProducts() {
    const resp = await apiFetch('/api/admin/products');
    state.products = resp.ok ? await resp.json() : [];
  }

  async function fetchVariants() {
    const resp = await apiFetch('/api/admin/variants');
    state.variants = resp.ok ? await resp.json() : [];
  }

  async function fetchOrders() {
    const resp = await apiFetch('/api/admin/orders');
    state.orders = resp.ok ? await resp.json() : [];
  }

  async function refreshAll() {
    await Promise.all([fetchProducts(), fetchVariants(), fetchOrders(), fetchDashboard()]);
    renderFilters();
    renderProducts();
    renderStock();
    renderOrders();
  }

  function renderDashboard() {
    const metrics = state.dashboard || {};
    dom.statOrders.textContent = metrics.ordersTotal ?? 0;
    dom.statProducts.textContent = metrics.productsTotal ?? 0;
    dom.statLow.textContent = metrics.lowStockVariants ?? 0;
    dom.statOut.textContent = metrics.outOfStockProducts ?? 0;
    const recent = Array.isArray(metrics.recentOrders) ? metrics.recentOrders : [];
    dom.recentCount.textContent = recent.length;
    if (!recent.length) {
      dom.recentOrders.className = 'panel-body empty-state';
      dom.recentOrders.innerHTML = '<p>No hay ordenes recientes.</p>';
      return;
    }
    dom.recentOrders.className = 'panel-body';
    dom.recentOrders.innerHTML = recent
      .map((order) => {
        const items = Array.isArray(order.items) ? order.items.length : 0;
        return `
          <div class="product-row">
            <div>
              <strong>#${order.id || '—'}</strong>
              <div><small>${formatDate(order.createdAt)}</small></div>
            </div>
            <div>
              <small>Items: ${items}</small>
            </div>
            <span class="badge ${statusBadgeClass(order.status)}">${order.status || 'created'}</span>
          </div>
        `;
      })
      .join('');
  }

  function renderFilters() {
    const sections = new Set();
    const types = new Set();
    state.products.forEach((p) => {
      if (p.section) sections.add(p.section);
      if (p.type) types.add(p.type);
    });
    dom.productSectionFilter.innerHTML = `<option value="">Seccion</option>${[...sections]
      .sort()
      .map((s) => `<option value="${s}">${s}</option>`)
      .join('')}`;
    dom.productTypeFilter.innerHTML = `<option value="">Tipo</option>${[...types]
      .sort()
      .map((s) => `<option value="${s}">${s}</option>`)
      .join('')}`;
  }

  function totalStock(pid) {
    return state.variants
      .filter((v) => String(v.product_id) === String(pid))
      .reduce((acc, v) => acc + Number(v.stock || 0), 0);
  }

  function stockStatus(total) {
    if (total <= 0) return { label: 'Agotado', cls: 'danger' };
    if (total <= 3) return { label: 'Por agotarse', cls: 'warn' };
    return { label: 'Disponible', cls: 'success' };
  }

  function renderProducts() {
    const query = (dom.productSearch.value || '').toLowerCase();
    const section = dom.productSectionFilter.value;
    const type = dom.productTypeFilter.value;
    const filtered = state.products.filter((p) => {
      const matchesQuery = !query || String(p.name || '').toLowerCase().includes(query) || String(p.type || '').toLowerCase().includes(query);
      const matchesSection = !section || String(p.section || '') === section;
      const matchesType = !type || String(p.type || '') === type;
      return matchesQuery && matchesSection && matchesType;
    });
    dom.productsList.innerHTML = filtered
      .map((p) => {
        const pid = productId(p);
        const total = totalStock(pid);
        const status = stockStatus(total);
        const img = p.image || (p.images && Object.values(p.images)[0]) || '/images/placeholder.jpg';
        const updated = p.updatedAt ? formatDate(p.updatedAt) : '—';
        return `
          <div class="product-row">
            <div class="product-thumb"><img src="${img}" alt="${p.name || ''}" /></div>
            <div class="product-meta">
              <h3>${p.name || 'Sin nombre'}</h3>
              <small>${p.section || '—'} · ${p.type || '—'}</small>
              <div><small>Stock: ${total} · ${status.label} · Actualizado: ${updated}</small></div>
            </div>
            <div class="product-actions">
              <button class="btn secondary" data-action="edit" data-id="${pid}">Editar</button>
              <button class="btn secondary" data-action="duplicate" data-id="${pid}">Duplicar</button>
              <button class="btn ghost" data-action="toggle" data-id="${pid}">${p.active === false ? 'Activar' : 'Desactivar'}</button>
            </div>
          </div>
        `;
      })
      .join('');
  }

  function renderStock() {
    const tbody = dom.stockTable.querySelector('tbody');
    tbody.innerHTML = state.products
      .map((p) => {
        const pid = productId(p);
        const total = totalStock(pid);
        const status = stockStatus(total);
        const updated = p.updatedAt ? formatDate(p.updatedAt) : '—';
        return `
          <tr>
            <td>${p.name || '—'}</td>
            <td>${p.section || '—'}</td>
            <td>${total}</td>
            <td><span class="badge ${status.cls}">${status.label}</span></td>
            <td>${updated}</td>
            <td><button class="btn ghost" data-action="stock" data-id="${pid}">Editar</button></td>
          </tr>
        `;
      })
      .join('');
  }

  function renderOrders() {
    const query = (dom.orderSearch.value || '').toLowerCase();
    const statusFilter = dom.orderStatusFilter.value;
    const tbody = dom.ordersTable.querySelector('tbody');
    const orders = state.orders.filter((order) => {
      const id = String(order.id || '').toLowerCase();
      const customer = String(order.customer || order.name || '').toLowerCase();
      const whatsapp = String(order.whatsapp || '').toLowerCase();
      const matchesQuery = !query || id.includes(query) || customer.includes(query) || whatsapp.includes(query);
      const matchesStatus = !statusFilter || String(order.status || '') === statusFilter;
      return matchesQuery && matchesStatus;
    });
    tbody.innerHTML = orders
      .map((order) => {
        const items = Array.isArray(order.items) ? order.items.reduce((acc, it) => acc + Number(it.qty || 0), 0) : 0;
        const customer = order.customer || order.whatsapp || '—';
        return `
          <tr>
            <td>#${order.id || '—'}</td>
            <td>${customer}</td>
            <td>${items}</td>
            <td><span class="badge ${statusBadgeClass(order.status)}">${order.status || 'created'}</span></td>
            <td>${formatDate(order.createdAt)}</td>
            <td><button class="btn ghost" data-action="detail" data-id="${order.id}">Ver</button></td>
          </tr>
        `;
      })
      .join('');
  }

  function statusBadgeClass(status) {
    if (status === 'confirmed') return 'success';
    if (status === 'cancelled') return 'danger';
    return 'warn';
  }

  function openModal(content) {
    dom.modalHost.innerHTML = '';
    dom.modalHost.appendChild(content);
    dom.modalOverlay.classList.remove('hidden');
  }

  function closeModal() {
    dom.modalOverlay.classList.add('hidden');
    dom.modalHost.innerHTML = '';
  }

  function buildProductModal(product) {
    const isNew = !product;
    const base = product ? { ...product } : { colors: [], images: {}, active: true };
    const modal = document.createElement('div');
    modal.className = 'modal';
    modal.innerHTML = `
      <div class="modal-header">
        <h2>${isNew ? 'Nuevo producto' : 'Editar producto'}</h2>
        <button class="btn ghost" data-action="close">Cerrar</button>
      </div>
      <div class="modal-body">
        <div class="form-grid">
          <label>Nombre<input id="prod-name" type="text" value="${base.name || ''}" /></label>
          <label>Seccion<input id="prod-section" type="text" value="${base.section || ''}" /></label>
          <label>Tipo<input id="prod-type" type="text" value="${base.type || ''}" /></label>
          <label>Badge<input id="prod-badge" type="text" value="${base.badge || ''}" /></label>
          <label>Precio<input id="prod-price" type="number" value="${base.price || 0}" /></label>
          <label>Precio grupo (common)<input id="prod-price-common" type="number" value="${(base.priceByGroup || {}).common || ''}" /></label>
          <label>Precio grupo (special)<input id="prod-price-special" type="number" value="${(base.priceByGroup || {}).special || ''}" /></label>
          <label>Imagen principal<input id="prod-image" type="text" value="${base.image || ''}" /></label>
          <label>Activo<select id="prod-active"><option value="true">Si</option><option value="false">No</option></select></label>
        </div>
        <label>Descripcion<textarea id="prod-desc" rows="4">${base.description || ''}</textarea></label>
        <div>
          <h3>Imagenes por color</h3>
          <div id="color-rows"></div>
          <button class="btn secondary" type="button" id="add-color-row">Agregar color</button>
        </div>
        <div>
          <h3>Colores</h3>
          <div class="chips" id="color-chips"></div>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn secondary" data-action="close">Cancelar</button>
        <button class="btn primary" data-action="save">Guardar cambios</button>
      </div>
    `;
    const activeSelect = modal.querySelector('#prod-active');
    activeSelect.value = String(base.active !== false);

    const colorRows = modal.querySelector('#color-rows');
    const colorChips = modal.querySelector('#color-chips');

    function renderColors() {
      const colors = Array.isArray(base.colors) ? base.colors : [];
      colorRows.innerHTML = colors
        .map((c, idx) => {
          const name = c.name || '';
          const hex = c.hex || '';
          const image = (base.images || {})[name] || '';
          return `
            <div class="color-row" data-index="${idx}">
              <input type="text" placeholder="Color" value="${name}" data-field="name" />
              <input type="text" placeholder="#000000" value="${hex}" data-field="hex" />
              <input type="text" placeholder="URL imagen" value="${image}" data-field="image" />
              <div>
                <button class="btn secondary" data-action="variant" data-index="${idx}">Variante</button>
                <button class="btn ghost" data-action="remove-color" data-index="${idx}">Quitar</button>
              </div>
            </div>
          `;
        })
        .join('');
      colorChips.innerHTML = colors
        .map((c) => `<button class="chip" data-action="chip" data-color="${c.name || ''}"><span style="background:${c.hex || '#fff'}"></span>${c.name || 'Color'}</button>`)
        .join('');
    }

    function syncColorsFromDom() {
      const rows = Array.from(colorRows.querySelectorAll('.color-row'));
      const colors = [];
      const images = { ...(base.images || {}) };
      rows.forEach((row) => {
        const name = row.querySelector('[data-field="name"]').value.trim();
        const hex = row.querySelector('[data-field="hex"]').value.trim();
        const image = row.querySelector('[data-field="image"]').value.trim();
        if (!name) return;
        colors.push({ name, hex });
        if (image) images[name] = image;
      });
      base.colors = colors;
      base.images = images;
    }

    renderColors();

    modal.addEventListener('click', (event) => {
      const action = event.target.dataset.action;
      if (action === 'close') {
        closeModal();
        return;
      }
      if (action === 'remove-color') {
        const idx = Number(event.target.dataset.index);
        base.colors.splice(idx, 1);
        renderColors();
        return;
      }
      if (action === 'variant') {
        syncColorsFromDom();
        const idx = Number(event.target.dataset.index);
        const color = base.colors[idx];
        openVariantModal(base, color);
        return;
      }
      if (action === 'save') {
        syncColorsFromDom();
        const payload = {
          ...base,
          name: modal.querySelector('#prod-name').value.trim(),
          section: modal.querySelector('#prod-section').value.trim(),
          type: modal.querySelector('#prod-type').value.trim(),
          badge: modal.querySelector('#prod-badge').value.trim(),
          description: modal.querySelector('#prod-desc').value.trim(),
          image: modal.querySelector('#prod-image').value.trim(),
          active: modal.querySelector('#prod-active').value === 'true',
        };
        payload.price = Number(modal.querySelector('#prod-price').value || 0);
        const common = modal.querySelector('#prod-price-common').value;
        const special = modal.querySelector('#prod-price-special').value;
        if (common || special) {
          payload.priceByGroup = { ...(payload.priceByGroup || {}) };
          if (common) payload.priceByGroup.common = Number(common);
          if (special) payload.priceByGroup.special = Number(special);
        }
        saveProduct(payload, isNew).then(() => {
          closeModal();
        });
      }
      if (action === 'chip') {
        const colorName = event.target.dataset.color;
        const color = (base.colors || []).find((c) => c.name === colorName);
        if (color) openVariantModal(base, color);
      }
    });

    modal.querySelector('#add-color-row').addEventListener('click', () => {
      base.colors = Array.isArray(base.colors) ? base.colors : [];
      base.colors.push({ name: '', hex: '#ffffff' });
      renderColors();
    });

    return modal;
  }

  async function saveProduct(payload, isNew) {
    const url = isNew ? '/api/admin/products' : `/api/admin/products/${productId(payload)}`;
    const method = isNew ? 'POST' : 'PUT';
    const resp = await apiFetch(url, { method, body: JSON.stringify(payload) });
    if (!resp.ok) return;
    await fetchProducts();
    await fetchVariants();
    renderProducts();
    renderStock();
    fetchDashboard();
  }

  function openVariantModal(product, color) {
    const modal = document.createElement('div');
    modal.className = 'modal';
    const pid = productId(product);
    const colorName = color.name || 'Color';
    const variants = state.variants.filter((v) => String(v.product_id) === String(pid) && String(v.color) === String(colorName));
    const imageValue = (product.images || {})[colorName] || '';
    modal.innerHTML = `
      <div class="modal-header">
        <h2>Variante: ${colorName}</h2>
        <button class="btn ghost" data-action="close">Cerrar</button>
      </div>
      <div class="modal-body">
        <label>Imagen del color<input id="variant-image" type="text" value="${imageValue}" /></label>
        <div>
          <h3>Talles y stock</h3>
          <div id="variant-rows"></div>
          <button class="btn secondary" type="button" id="add-size">Agregar talle</button>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn secondary" data-action="close">Cancelar</button>
        <button class="btn primary" data-action="save">Guardar</button>
      </div>
    `;

    const rowsHost = modal.querySelector('#variant-rows');
    function renderRows() {
      rowsHost.innerHTML = variants
        .map((v) => {
          return `
            <div class="color-row" data-variant-id="${v.id}">
              <input type="text" value="${v.size}" disabled />
              <input type="number" value="${v.stock || 0}" data-field="stock" />
              <div></div>
              <div></div>
            </div>
          `;
        })
        .join('');
    }
    renderRows();

    modal.querySelector('#add-size').addEventListener('click', () => {
      const row = document.createElement('div');
      row.className = 'color-row';
      row.innerHTML = `
        <input type="text" placeholder="Talle" data-field="size" />
        <input type="number" value="0" data-field="stock" />
        <div></div>
        <div></div>
      `;
      rowsHost.appendChild(row);
    });

    modal.addEventListener('click', (event) => {
      const action = event.target.dataset.action;
      if (action === 'close') {
        closeModal();
        return;
      }
      if (action === 'save') {
        const image = modal.querySelector('#variant-image').value.trim();
        const updates = [];
        const creates = [];
        Array.from(rowsHost.children).forEach((row) => {
          const variantId = row.dataset.variantId;
          const stock = Number(row.querySelector('[data-field="stock"]').value || 0);
          if (variantId) {
            updates.push({ variantId, stock });
          } else {
            const size = row.querySelector('[data-field="size"]').value.trim();
            if (size) creates.push({ productId: pid, color: colorName, size, stock });
          }
        });
        const productPayload = { ...product, images: { ...(product.images || {}) } };
        if (image) productPayload.images[colorName] = image;
        saveVariantChanges(productPayload, updates, creates).then(() => closeModal());
      }
    });

    openModal(modal);
  }

  async function saveVariantChanges(productPayload, updates, creates) {
    if (creates.length) {
      for (const item of creates) {
        await apiFetch('/api/admin/variants', { method: 'POST', body: JSON.stringify(item) });
      }
    }
    if (updates.length) {
      await apiFetch('/api/admin/variants/bulk', { method: 'PUT', body: JSON.stringify({ updates }) });
    }
    await apiFetch(`/api/admin/products/${productId(productPayload)}`, {
      method: 'PUT',
      body: JSON.stringify(productPayload),
    });
    await fetchProducts();
    await fetchVariants();
    renderProducts();
    renderStock();
  }

  function openStockModal(product) {
    const pid = productId(product);
    const list = state.variants.filter((v) => String(v.product_id) === String(pid));
    const modal = document.createElement('div');
    modal.className = 'modal';
    modal.innerHTML = `
      <div class="modal-header">
        <h2>Editar inventario: ${product.name || 'Producto'}</h2>
        <button class="btn ghost" data-action="close">Cerrar</button>
      </div>
      <div class="modal-body">
        <input id="stock-search" type="search" placeholder="Buscar por color o talle" />
        <div id="stock-rows"></div>
      </div>
      <div class="modal-footer">
        <button class="btn secondary" data-action="close">Cancelar</button>
        <button class="btn primary" data-action="save">Guardar</button>
      </div>
    `;
    const rowsHost = modal.querySelector('#stock-rows');
    function renderRows(filter = '') {
      const q = filter.toLowerCase();
      rowsHost.innerHTML = list
        .filter((v) => !q || String(v.color).toLowerCase().includes(q) || String(v.size).toLowerCase().includes(q))
        .map((v) => `
          <div class="color-row" data-variant-id="${v.id}" data-original="${v.stock || 0}">
            <input type="text" value="${v.color}" disabled />
            <input type="text" value="${v.size}" disabled />
            <input type="number" value="${v.stock || 0}" data-field="stock" />
            <div></div>
          </div>
        `)
        .join('');
    }
    renderRows();

    modal.querySelector('#stock-search').addEventListener('input', (event) => {
      renderRows(event.target.value || '');
    });

    modal.addEventListener('click', (event) => {
      const action = event.target.dataset.action;
      if (action === 'close') {
        closeModal();
        return;
      }
      if (action === 'save') {
        const updates = [];
        Array.from(rowsHost.children).forEach((row) => {
          const variantId = row.dataset.variantId;
          const stock = Number(row.querySelector('[data-field="stock"]').value || 0);
          const original = Number(row.dataset.original || 0);
          if (stock !== original) updates.push({ variantId, stock });
        });
        if (updates.length) {
          apiFetch('/api/admin/variants/bulk', { method: 'PUT', body: JSON.stringify({ updates }) }).then(async () => {
            await fetchVariants();
            renderStock();
            renderProducts();
            closeModal();
          });
        } else {
          closeModal();
        }
      }
    });
    openModal(modal);
  }

  function openOrderModal(order) {
    const modal = document.createElement('div');
    modal.className = 'modal';
    const items = Array.isArray(order.items) ? order.items : [];
    const disabled = order.status === 'confirmed' || order.status === 'cancelled';
    modal.innerHTML = `
      <div class="modal-header">
        <h2>Pedido #${order.id || ''}</h2>
        <button class="btn ghost" data-action="close">Cerrar</button>
      </div>
      <div class="modal-body">
        <div><strong>Estado:</strong> ${order.status || 'created'}</div>
        <div><strong>Fecha:</strong> ${formatDate(order.createdAt)}</div>
        <div><strong>Cliente:</strong> ${order.customer || order.whatsapp || '—'}</div>
        <div>
          <h3>Items</h3>
          ${items
            .map((it) => `<div class="color-row"><span>${it.productId}</span><span>${it.color} / ${it.size}</span><span>${it.qty}</span><span></span></div>`)
            .join('')}
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn secondary" data-action="close">Cerrar</button>
        <button class="btn primary" data-action="confirm" ${disabled ? 'disabled' : ''}>Confirmar</button>
        <button class="btn ghost" data-action="cancel" ${disabled ? 'disabled' : ''}>Cancelar</button>
      </div>
    `;
    modal.addEventListener('click', (event) => {
      const action = event.target.dataset.action;
      if (action === 'close') {
        closeModal();
        return;
      }
      if (action === 'confirm' || action === 'cancel') {
        const status = action === 'confirm' ? 'confirmed' : 'cancelled';
        apiFetch(`/api/admin/orders/${order.id}`, { method: 'PATCH', body: JSON.stringify({ status }) })
          .then(async () => {
            await fetchOrders();
            await fetchVariants();
            renderOrders();
            renderStock();
            fetchDashboard();
            closeModal();
          });
      }
    });
    openModal(modal);
  }

  function bindEvents() {
    dom.tabs.forEach((tab) => {
      tab.addEventListener('click', () => {
        dom.tabs.forEach((t) => t.classList.remove('is-active'));
        dom.panels.forEach((p) => p.classList.remove('is-active'));
        tab.classList.add('is-active');
        const panel = document.getElementById(`tab-${tab.dataset.tab}`);
        if (panel) panel.classList.add('is-active');
      });
    });

    dom.loginForm.addEventListener('submit', (event) => {
      event.preventDefault();
      login(dom.loginUser.value, dom.loginPass.value);
    });

    dom.logoutBtn.addEventListener('click', () => setAuth(null));

    dom.addProductBtn.addEventListener('click', () => openModal(buildProductModal(null)));

    dom.productSearch.addEventListener('input', renderProducts);
    dom.productSectionFilter.addEventListener('change', renderProducts);
    dom.productTypeFilter.addEventListener('change', renderProducts);

    dom.productsList.addEventListener('click', (event) => {
      const btn = event.target.closest('button[data-action]');
      if (!btn) return;
      const id = btn.dataset.id;
      const product = state.products.find((p) => productId(p) === id);
      if (!product) return;
      if (btn.dataset.action === 'edit') openModal(buildProductModal(product));
      if (btn.dataset.action === 'duplicate') {
        const clone = { ...product, active: true };
        delete clone.id;
        clone.name = `${product.name || 'Producto'} (copia)`;
        saveProduct(clone, true);
      }
      if (btn.dataset.action === 'toggle') {
        apiFetch(`/api/admin/products/${id}/active`, { method: 'PATCH', body: JSON.stringify({ active: product.active === false }) })
          .then(async () => {
            await fetchProducts();
            renderProducts();
            renderStock();
          });
      }
    });

    dom.stockTable.addEventListener('click', (event) => {
      const btn = event.target.closest('button[data-action="stock"]');
      if (!btn) return;
      const product = state.products.find((p) => productId(p) === btn.dataset.id);
      if (product) openStockModal(product);
    });

    dom.orderSearch.addEventListener('input', renderOrders);
    dom.orderStatusFilter.addEventListener('change', renderOrders);

    dom.ordersTable.addEventListener('click', (event) => {
      const btn = event.target.closest('button[data-action="detail"]');
      if (!btn) return;
      const order = state.orders.find((o) => String(o.id) === String(btn.dataset.id));
      if (order) openOrderModal(order);
    });

    dom.modalOverlay.addEventListener('click', (event) => {
      if (event.target === dom.modalOverlay) closeModal();
    });
  }

  bindEvents();
  setAuth(state.token);
  if (state.token) {
    refreshAll();
  }
})();
