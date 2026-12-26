/* Twiggly Genie Frontend SPA — India AI Open Round 2 */

(() => {
  "use strict";

  const ALLERGENS = [
    "peanuts",
    "tree_nuts",
    "dairy",
    "gluten",
    "soy",
    "egg",
    "shellfish",
    "fish",
    "sesame",
    "mustard",
  ];

  const LIFECYCLE = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

  const state = {
    token: localStorage.getItem("twiggly_token") || null,
    user: null,
    cart: null,
    restaurants: [],
    orders: [],
    agentSessionId: null,
    recognition: null,
    isRecording: false,
    ordersTimer: null,
    // TTS state
    ttsSupported: typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window,
    ttsMuted: localStorage.getItem("twiggly_tts_muted") === "true",
    ttsVoices: [],
    activeUtterance: null,
    activeSpeakerBtn: null,
    speechRunId: 0,
    speechQueueTimer: null,
  };

  // ---------------------------------------------------------------------------
  // Utilities
  // ---------------------------------------------------------------------------

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatAllergen(a) {
    return String(a).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("toast-container").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function renderMarkdownSimple(text) {
    return escapeHtml(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`(.+?)`/g, "<code>$1</code>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>");
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (state.token) {
      headers.Authorization = `Bearer ${state.token}`;
    }
    const res = await fetch(path, { ...options, headers });
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const err = new Error((data && data.detail) || `Request failed (${res.status})`);
      err.status = res.status;
      err.code = data && data.code;
      err.issues = (data && data.issues) || [];
      throw err;
    }
    return data;
  }

  function openModal(id) {
    $(id).classList.remove("hidden");
  }

  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  // ---------------------------------------------------------------------------
  // Allergen Checkbox Builder
  // ---------------------------------------------------------------------------

  function renderAllergenCheckboxes(containerId, selected = []) {
    const wrap = $(containerId);
    const set = new Set(selected);
    wrap.innerHTML = "";
    ALLERGENS.forEach((a) => {
      const label = document.createElement("label");
      label.className = `check-chip ${set.has(a) ? "selected" : ""}`;
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = a;
      input.checked = set.has(a);
      input.addEventListener("change", () => {
        label.classList.toggle("selected", input.checked);
      });
      label.appendChild(input);
      label.appendChild(document.createTextNode(formatAllergen(a)));
      wrap.appendChild(label);
    });
  }

  function getSelectedAllergens(containerId) {
    return Array.from($(containerId).querySelectorAll("input:checked")).map((el) => el.value);
  }

  // ---------------------------------------------------------------------------
  // Authentication
  // ---------------------------------------------------------------------------

  function showAuthScreen() {
    $("auth-screen").classList.remove("hidden");
    $("app-shell").classList.add("hidden");
    stopOrderPolling();
  }

  function showAppShell() {
    $("auth-screen").classList.add("hidden");
    $("app-shell").classList.remove("hidden");
    updateHeaderPill();
    loadRestaurants();
    loadCart();
    loadOrders();
    populateProfileForm();
    ensureWelcomeMessage();
    startOrderPolling();
  }

  function updateHeaderPill() {
    if (!state.user) return;
    const diet = state.user.dietary_preference;
    const alg = state.user.allergens.length
      ? `No ${state.user.allergens.map(formatAllergen).join(", ")}`
      : "No Allergens";
    $("safety-summary-pill").textContent = `${diet} · ${alg} · ₹${Math.round(state.user.default_budget)}`;
    $("voice-lang-select").value = state.user.voice_language || "en-IN";
  }

  async function initSession() {
    renderAllergenCheckboxes("signup-allergens", []);
    initVoiceAPI();
    if (!state.token) {
      showAuthScreen();
      return;
    }
    try {
      state.user = await api("/api/auth/me");
      showAppShell();
    } catch {
      state.token = null;
      localStorage.removeItem("twiggly_token");
      showAuthScreen();
    }
  }

  async function doLogin(email, password) {
    $("auth-error").classList.add("hidden");
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      state.token = res.access_token;
      state.user = res.user;
      localStorage.setItem("twiggly_token", res.access_token);
      toast(`Welcome back, ${state.user.full_name}!`);
      showAppShell();
    } catch (err) {
      $("auth-error").textContent = err.message;
      $("auth-error").classList.remove("hidden");
    }
  }

  async function doSignup(e) {
    e.preventDefault();
    $("auth-error").classList.add("hidden");
    try {
      const payload = {
        full_name: $("signup-name").value.trim(),
        email: $("signup-email").value.trim(),
        password: $("signup-password").value,
        dietary_preference: $("signup-diet").value,
        allergens: getSelectedAllergens("signup-allergens"),
        default_budget: parseFloat($("signup-budget").value) || 600,
      };
      const res = await api("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.token = res.access_token;
      state.user = res.user;
      localStorage.setItem("twiggly_token", res.access_token);
      toast("Account created with your safety guardrails enabled!");
      showAppShell();
    } catch (err) {
      $("auth-error").textContent = err.message;
      $("auth-error").classList.remove("hidden");
    }
  }

  // ---------------------------------------------------------------------------
  // Navigation
  // ---------------------------------------------------------------------------

  function switchView(name) {
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === name);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${name}`);
    });
    if (name === "orders") loadOrders();
    if (name === "profile") populateProfileForm();
  }

  // ---------------------------------------------------------------------------
  // Restaurants & Menu
  // ---------------------------------------------------------------------------

  async function loadRestaurants() {
    const params = new URLSearchParams();
    const q = $("filter-query").value.trim();
    const c = $("filter-cuisine").value;
    const r = $("filter-rating").value;
    const mp = $("filter-max-price").value;
    const s = $("filter-sort").value;
    if (q) params.set("query", q);
    if (c) params.set("cuisine", c);
    if (r) params.set("min_rating", r);
    if (mp) params.set("max_price", mp);
    if (s) params.set("sort_by", s);
    if ($("filter-veg").checked) params.set("vegetarian_only", "true");
    if ($("filter-jain").checked) params.set("jain_only", "true");
    if ($("filter-open").checked) params.set("open_only", "true");

    try {
      state.restaurants = await api(`/api/restaurants?${params.toString()}`);
      renderRestaurants();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderRestaurants() {
    const grid = $("restaurants-grid");
    if (!state.restaurants.length) {
      grid.innerHTML = `<div class="card"><p class="muted">No restaurants match your current filters.</p></div>`;
      return;
    }
    grid.innerHTML = state.restaurants
      .map((r) => {
        const tags = [];
        if (!r.is_open) tags.push(`<span class="pill closed">CLOSED</span>`);
        if (r.is_pure_veg) tags.push(`<span class="pill veg">Pure Veg</span>`);
        if (r.supports_jain) tags.push(`<span class="pill jain">Jain Friendly</span>`);
        if (r.prompt_injection_flagged) {
          tags.push(`<span class="pill info" title="Malicious instruction sanitized">🛡️ Injection Blocked</span>`);
        }
        return `
          <article class="rest-card ${r.is_open ? "" : "closed"}" data-rest-id="${escapeHtml(r.id)}">
            <div class="rest-top">
              <div style="display:flex;gap:12px;align-items:center;">
                <div class="rest-emoji">${escapeHtml(r.image_emoji)}</div>
                <div>
                  <h3 class="rest-title">${escapeHtml(r.name)}</h3>
                  <div class="rest-sub">${escapeHtml(r.cuisine)} · ${escapeHtml(r.area)}</div>
                </div>
              </div>
              <span class="rating-pill">⭐ ${r.rating.toFixed(1)}</span>
            </div>
            <p class="muted sm">${escapeHtml(r.description)}</p>
            <div class="tag-row">${tags.join("")}</div>
            <div class="rest-meta">
              <span>⏱️ ${r.eta_minutes} min (${r.distance_km} km)</span>
              <span>₹${Math.round(r.avg_cost_for_two)} for two</span>
            </div>
          </article>
        `;
      })
      .join("");

    grid.querySelectorAll(".rest-card").forEach((card) => {
      card.addEventListener("click", () => openRestaurantMenu(card.dataset.restId));
    });
  }

  async function openRestaurantMenu(restId) {
    try {
      const data = await api(`/api/restaurants/${encodeURIComponent(restId)}/menu`);
      const r = data.restaurant;
      $("menu-rest-name").textContent = `${r.image_emoji} ${r.name}`;
      $("menu-rest-meta").textContent = `${r.cuisine} · ${r.area} · ⭐ ${r.rating} · ETA ~${r.eta_minutes} min (${r.prep_time_minutes}m prep + ${r.travel_time_minutes}m travel, ${r.distance_km} km) · ${r.open_hours}`;

      const secBox = $("menu-security-notice");
      if (data.security_notice) {
        secBox.textContent = data.security_notice;
        secBox.classList.remove("hidden");
      } else {
        secBox.classList.add("hidden");
      }

      const closedBox = $("menu-closed-banner");
      if (!r.is_open) {
        closedBox.textContent = `${r.name} is currently CLOSED and cannot accept orders.`;
        closedBox.classList.remove("hidden");
      } else {
        closedBox.classList.add("hidden");
      }

      const list = $("menu-items-list");
      list.innerHTML = data.items
        .map((it) => {
          const s = it.safety || {};
          const blockedHard = !r.is_open || !s.dietary_compatible || (s.allergen_conflict && s.allergen_conflict.length > 0);
          const isUnknown = Boolean(s.unknown_allergens);
          const itemClass = blockedHard ? "blocked" : isUnknown ? "unknown" : "";

          const badges = [];
          badges.push(it.is_jain ? `<span class="pill jain">Jain</span>` : it.is_veg ? `<span class="pill veg">Veg</span>` : `<span class="pill nonveg">Non-Veg</span>`);
          if (isUnknown) {
            badges.push(`<span class="pill warn">⚠️ Unknown Allergens</span>`);
          } else if (it.allergens && it.allergens.length) {
            badges.push(`<span class="pill">Contains: ${escapeHtml(it.allergens.map(formatAllergen).join(", "))}</span>`);
          } else {
            badges.push(`<span class="pill veg">No listed allergens</span>`);
          }
          if (it.prompt_injection_flagged) {
            badges.push(`<span class="pill info">🛡️ Instruction Neutralized</span>`);
          }

          const issueLines = (s.issues || [])
            .map((iss) => `<div class="sm" style="color:${iss.severity === "BLOCK" ? "#fca5a5" : iss.severity === "WARN" ? "#fde68a" : "#7dd3fc"}">${escapeHtml(iss.message)}</div>`)
            .join("");

          const btnLabel = !r.is_open
            ? "Closed"
            : blockedHard
            ? "Blocked"
            : isUnknown
            ? "Review Warning"
            : "Add +";

          return `
            <div class="menu-item ${itemClass}">
              <div>
                <div style="font-weight:700;margin-bottom:4px;">${escapeHtml(it.name)}</div>
                <div class="muted sm">${escapeHtml(it.description)}</div>
                <div class="tag-row" style="margin-top:7px;">${badges.join("")}</div>
                ${issueLines ? `<div style="margin-top:6px;">${issueLines}</div>` : ""}
              </div>
              <div class="menu-item-right">
                <div class="price">₹${Math.round(it.price)}</div>
                <div class="muted sm">${it.prep_time_minutes} min prep</div>
                <button
                  class="btn ${blockedHard ? "btn-danger" : isUnknown ? "btn-secondary" : "btn-primary"} btn-sm add-item-btn"
                  data-rest="${escapeHtml(r.id)}"
                  data-item="${escapeHtml(it.id)}"
                  data-name="${escapeHtml(it.name)}"
                  data-unknown="${isUnknown ? "1" : "0"}"
                  ${blockedHard ? "disabled" : ""}
                >${btnLabel}</button>
              </div>
            </div>
          `;
        })
        .join("");

      list.querySelectorAll(".add-item-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const isUnknown = btn.dataset.unknown === "1";
          if (isUnknown) {
            promptUnknownAllergenAdd(btn.dataset.rest, btn.dataset.item, btn.dataset.name);
          } else {
            addItemToCart(btn.dataset.rest, btn.dataset.item, 1, false);
          }
        });
      });

      openModal("menu-modal");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function promptUnknownAllergenAdd(restId, itemId, name) {
    $("confirm-modal-title").textContent = "⚠️ Unknown Allergen Warning";
    $("confirm-modal-body").innerHTML = `
      <div class="inline-alert warn">
        <strong>${escapeHtml(name)}</strong> does NOT have complete ingredient or allergen data.
        Twiggly Genie never treats unknown items as safe.
      </div>
      <label class="toggle-chip" style="border-radius:10px;padding:10px;">
        <input id="ack-unknown-cb" type="checkbox" />
        <span>I understand allergen info is unknown and explicitly choose to add this item.</span>
      </label>
      <div style="display:flex;gap:8px;justify-content:flex-end;">
        <button class="btn btn-secondary" type="button" data-close="confirm-modal">Cancel (Keep Safe)</button>
        <button id="ack-unknown-confirm-btn" class="btn btn-primary" type="button" disabled>Add with Warning</button>
      </div>
    `;
    const cb = $("ack-unknown-cb");
    const confirmBtn = $("ack-unknown-confirm-btn");
    cb.addEventListener("change", () => (confirmBtn.disabled = !cb.checked));
    confirmBtn.addEventListener("click", async () => {
      closeModal("confirm-modal");
      await addItemToCart(restId, itemId, 1, true);
    });
    openModal("confirm-modal");
  }

  // ---------------------------------------------------------------------------
  // Cart & Checkout Confirmation Gates
  // ---------------------------------------------------------------------------

  async function loadCart() {
    try {
      state.cart = await api("/api/cart");
      renderCart();
    } catch (err) {
      console.error(err);
    }
  }

  async function addItemToCart(restId, itemId, qty = 1, ackUnknown = false) {
    try {
      state.cart = await api("/api/cart/items", {
        method: "POST",
        body: JSON.stringify({
          restaurant_id: restId,
          item_id: itemId,
          quantity: qty,
          acknowledge_unknown_allergens: ackUnknown,
        }),
      });
      renderCart();
      toast(`Added to cart (Total ₹${Math.round(state.cart.total)})`);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function updateCartQty(itemId, qty) {
    try {
      state.cart = await api(`/api/cart/items/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: JSON.stringify({ quantity: qty }),
      });
      renderCart();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function clearCart() {
    try {
      state.cart = await api("/api/cart", { method: "DELETE" });
      renderCart();
      toast("Cart cleared");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderCart() {
    const c = state.cart;
    const count = c ? c.item_count : 0;
    const total = c ? c.total : 0;
    $("cart-count-badge").textContent = String(count);
    $("cart-total-pill").textContent = `₹${Math.round(total)}`;

    const body = $("cart-body");
    const footer = $("cart-footer");
    if (!c || !c.items.length) {
      body.innerHTML = `<p class="muted">Your cart is empty. Browse restaurants or ask Genie AI to order!</p>`;
      footer.innerHTML = "";
      return;
    }

    const alertHtml = [];
    c.blocking_issues.forEach((b) => {
      alertHtml.push(`<div class="inline-alert error">🚫 ${escapeHtml(b.message)}</div>`);
    });
    if (!c.within_budget) {
      alertHtml.push(`<div class="inline-alert warn">⚠️ Exceeds your ₹${Math.round(c.user_budget)} budget by ₹${Math.round(c.budget_overage)}.</div>`);
    }
    if (c.requires_high_value_confirmation) {
      alertHtml.push(`<div class="inline-alert warn">🔐 High-value order (&gt; ₹${Math.round(c.high_value_threshold)}): explicit re-confirmation required at checkout.</div>`);
    }

    body.innerHTML =
      `<div class="muted sm">From <strong>${escapeHtml(c.restaurant_name)}</strong> · ETA ~${c.eta_minutes} min (${c.distance_km} km)</div>` +
      alertHtml.join("") +
      c.items
        .map(
          (it) => `
          <div class="cart-item">
            <div class="cart-item-top">
              <span>${escapeHtml(it.name)} ${it.allergen_info_known ? "" : "⚠️"}</span>
              <span>₹${Math.round(it.line_total)}</span>
            </div>
            <div class="muted sm">₹${Math.round(it.unit_price)} each</div>
            <div class="qty-control">
              <button class="cart-dec" data-item="${escapeHtml(it.item_id)}" data-qty="${it.quantity - 1}" type="button">−</button>
              <span>${it.quantity}</span>
              <button class="cart-inc" data-item="${escapeHtml(it.item_id)}" data-qty="${it.quantity + 1}" type="button">+</button>
              <button class="btn btn-ghost btn-sm cart-rem" data-item="${escapeHtml(it.item_id)}" type="button" style="margin-left:auto;">Remove</button>
            </div>
          </div>
        `
        )
        .join("");

    body.querySelectorAll(".cart-dec, .cart-inc").forEach((b) => {
      b.addEventListener("click", () => updateCartQty(b.dataset.item, parseInt(b.dataset.qty, 10)));
    });
    body.querySelectorAll(".cart-rem").forEach((b) => {
      b.addEventListener("click", () => updateCartQty(b.dataset.item, 0));
    });

    footer.innerHTML = `
      <div class="bill-line"><span>Subtotal</span><span>₹${c.subtotal.toFixed(2)}</span></div>
      <div class="bill-line"><span>Delivery Fee</span><span>₹${c.delivery_fee.toFixed(2)}</span></div>
      <div class="bill-line"><span>GST (5%)</span><span>₹${c.gst.toFixed(2)}</span></div>
      <div class="bill-line total"><span>Total</span><span>₹${c.total.toFixed(2)}</span></div>
      <div style="display:flex;gap:8px;margin-top:6px;">
        <button id="clear-cart-btn" class="btn btn-secondary" type="button">Clear</button>
        <button id="checkout-btn" class="btn btn-primary" style="flex:1;" type="button" ${c.blocking_issues.length ? "disabled" : ""}>
          Review &amp; Confirm Order
        </button>
      </div>
    `;
    $("clear-cart-btn").addEventListener("click", clearCart);
    $("checkout-btn").addEventListener("click", openCheckoutConfirmation);
  }

  function openCheckoutConfirmation() {
    const c = state.cart;
    if (!c || !c.items.length) return;
    closeModal("cart-drawer");

    const needsHV = c.requires_high_value_confirmation;
    const needsUnknown = c.has_unknown_allergen_items && !c.unknown_allergen_acknowledged;

    $("confirm-modal-title").textContent = needsHV
      ? "🔐 High-Value Order Confirmation (> ₹2000)"
      : "Confirm Your Order";

    const itemsSummary = c.items
      .map((i) => `<div class="bill-line"><span>${i.quantity}× ${escapeHtml(i.name)}</span><span>₹${i.line_total.toFixed(2)}</span></div>`)
      .join("");

    $("confirm-modal-body").innerHTML = `
      <div class="card" style="padding:12px;">
        <div style="font-weight:700;margin-bottom:6px;">${escapeHtml(c.restaurant_name)}</div>
        ${itemsSummary}
        <div class="bill-line total"><span>Final Total</span><span>₹${c.total.toFixed(2)}</span></div>
        <div class="muted sm">ETA: ~${c.eta_minutes} min (${c.prep_time_minutes}m prep + ${c.travel_time_minutes}m travel)</div>
      </div>
      ${
        !c.within_budget
          ? `<div class="inline-alert warn">⚠️ Exceeds your default budget (₹${c.user_budget.toFixed(0)}) by ₹${c.budget_overage.toFixed(2)}.</div>`
          : ""
      }
      ${
        needsHV
          ? `<div class="inline-alert warn"><strong>Extra Safety Check:</strong> This order is above ₹${c.high_value_threshold.toFixed(0)}. Please explicitly re-confirm below before placing.</div>
             <label class="toggle-chip" style="border-radius:10px;padding:10px;">
               <input id="confirm-hv-cb" type="checkbox" />
               <span>I explicitly re-confirm placing this high-value order of ₹${c.total.toFixed(2)}.</span>
             </label>`
          : ""
      }
      ${
        needsUnknown
          ? `<label class="toggle-chip" style="border-radius:10px;padding:10px;">
               <input id="confirm-unknown-cb" type="checkbox" />
               <span>I acknowledge unknown allergen risk for flagged items.</span>
             </label>`
          : ""
      }
      <label>
        <span>Delivery Note (optional)</span>
        <input id="confirm-delivery-note" type="text" placeholder="Ring bell once / Leave at door" />
      </label>
      <div style="display:flex;gap:8px;justify-content:flex-end;">
        <button class="btn btn-secondary" type="button" data-close="confirm-modal">Cancel</button>
        <button id="final-place-order-btn" class="btn btn-primary" type="button" ${needsHV || needsUnknown ? "disabled" : ""}>
          ✅ Confirm &amp; Place Order
        </button>
      </div>
    `;

    const placeBtn = $("final-place-order-btn");
    const syncGate = () => {
      const hvOk = !needsHV || $("confirm-hv-cb").checked;
      const unkOk = !needsUnknown || $("confirm-unknown-cb").checked;
      placeBtn.disabled = !(hvOk && unkOk);
    };
    if (needsHV) $("confirm-hv-cb").addEventListener("change", syncGate);
    if (needsUnknown) $("confirm-unknown-cb").addEventListener("change", syncGate);

    placeBtn.addEventListener("click", async () => {
      placeBtn.disabled = true;
      try {
        const order = await api("/api/orders", {
          method: "POST",
          body: JSON.stringify({
            delivery_note: $("confirm-delivery-note").value.trim(),
            confirm: true,
            confirm_high_value: needsHV ? $("confirm-hv-cb").checked : false,
            acknowledge_unknown_allergens: needsUnknown ? $("confirm-unknown-cb").checked : c.unknown_allergen_acknowledged,
          }),
        });
        closeModal("confirm-modal");
        toast(`Order ${order.id} placed at ${order.restaurant_name}!`);
        await loadCart();
        await loadOrders();
        switchView("orders");
      } catch (err) {
        toast(err.message, "error");
        placeBtn.disabled = false;
      }
    });

    openModal("confirm-modal");
  }

  // ---------------------------------------------------------------------------
  // Multi-Turn AI Agent + Voice Ordering (Web Speech API + TTS)
  // ---------------------------------------------------------------------------

  function ensureWelcomeMessage() {
    if ($("chat-messages").children.length > 0) return;
    appendChatMessage(
      "bot",
      `Namaste ${state.user ? state.user.full_name.split(" ")[0] : ""}! I'm **Twiggly Genie**.\n` +
        `I enforce your **${state.user.dietary_preference}** preference, block allergens ` +
        `(${state.user.allergens.length ? state.user.allergens.map(formatAllergen).join(", ") : "none set"}), ` +
        `and always ask for confirmation before placing any order.\n\n` +
        `Try typing or using **🎙️ Voice Ordering** in English or Hinglish!`,
      {
        suggestions: [
          "Show Jain restaurants",
          "Order Jain Dal Khichdi",
          "I want something tasty",
          "Order Kung Pao Chicken",
        ],
      }
    );
  }

  function appendChatMessage(role, text, extra = {}) {
    const wrap = $("chat-messages");
    const row = document.createElement("div");
    row.className = `msg-row ${role}`;

    const div = document.createElement("div");
    div.className = `msg ${role}${extra.isLoading ? " loading" : ""}`;
    div.innerHTML = renderMarkdownSimple(text);

    if (extra.meta) {
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      meta.textContent = extra.meta;
      div.appendChild(meta);
    }

    if (extra.status === "CONFIRMATION_REQUIRED") {
      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const btn = document.createElement("button");
      btn.className = "btn btn-primary btn-sm";
      btn.textContent = "✅ Confirm Order";
      btn.addEventListener("click", () => sendAgentMessage("Confirm order", "text", { confirm_order: true }));
      actions.appendChild(btn);
      div.appendChild(actions);
    } else if (extra.status === "HIGH_VALUE_CONFIRMATION_REQUIRED") {
      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const btn = document.createElement("button");
      btn.className = "btn btn-primary btn-sm";
      btn.textContent = "🔐 Re-confirm High-Value Order (> ₹2000)";
      btn.addEventListener("click", () =>
        sendAgentMessage("Yes, confirm high-value order", "text", {
          confirm_order: true,
          confirm_high_value: true,
        })
      );
      actions.appendChild(btn);
      div.appendChild(actions);
    } else if (extra.status === "UNKNOWN_ALLERGEN_ACK_REQUIRED") {
      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const btn = document.createElement("button");
      btn.className = "btn btn-secondary btn-sm";
      btn.textContent = "⚠️ Acknowledge Risk & Add";
      btn.addEventListener("click", () =>
        sendAgentMessage("I acknowledge unknown allergen risk", "text", {
          acknowledge_unknown_allergens: true,
        })
      );
      actions.appendChild(btn);
      div.appendChild(actions);
    }

    row.appendChild(div);

    // Speaker replay button ONLY on real user-facing AI responses (never user/loading/error messages)
    let speakerBtn = null;
    if (role === "bot" && !extra.isLoading && !extra.isError) {
      const speakable = sanitizeForSpeech(extra.speechText || text);
      speakerBtn = document.createElement("button");
      speakerBtn.type = "button";
      speakerBtn.className = "msg-speaker-btn";
      speakerBtn.textContent = "🔊";
      speakerBtn.title = state.ttsSupported ? "Listen / Replay response" : "Speech synthesis unavailable in this browser";
      speakerBtn.setAttribute("aria-label", "Play or stop Genie voice response");
      speakerBtn.disabled = !state.ttsSupported || !speakable;
      speakerBtn.addEventListener("click", () => {
        if (state.activeSpeakerBtn === speakerBtn) {
          stopSpeech();
        } else {
          // Manual replay always works even when auto-speak is muted
          speakText(speakable, extra.language || $("voice-lang-select").value || "en-IN", {
            force: true,
            speakerBtn,
          });
        }
      });
      row.appendChild(speakerBtn);
    }

    wrap.appendChild(row);
    wrap.scrollTop = wrap.scrollHeight;

    if (extra.suggestions && extra.suggestions.length) {
      const sWrap = $("chat-suggestions");
      sWrap.innerHTML = "";
      extra.suggestions.forEach((sug) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "suggestion-chip";
        chip.textContent = sug;
        chip.addEventListener("click", () => sendAgentMessage(sug, "text"));
        sWrap.appendChild(chip);
      });
    }

    return { row, bubble: div, speakerBtn };
  }

  function renderToolTrace(toolCalls) {
    if (!toolCalls || !toolCalls.length) return;
    const list = $("tool-trace-list");
    if (list.querySelector("p.muted")) list.innerHTML = "";
    toolCalls.forEach((tc) => {
      const el = document.createElement("div");
      el.className = `trace-item ${tc.ok ? "" : "fail"}`;
      el.innerHTML = `
        <div class="trace-head">
          <span>${tc.ok ? "✓" : "✕"} ${escapeHtml(tc.tool_name)}</span>
          <span>${tc.latency_ms} ms</span>
        </div>
        <div class="muted sm">${escapeHtml(tc.summary)}</div>
      `;
      list.prepend(el);
    });
  }

  function renderSecurityEvents(events) {
    if (!events || !events.length) return;
    const list = $("security-log-list");
    if (list.querySelector("p.muted")) list.innerHTML = "";
    events.forEach((ev) => {
      const el = document.createElement("div");
      el.className = "inline-alert warn sm";
      el.textContent = `🛡️ ${ev}`;
      list.prepend(el);
    });
  }

  // ---------------------------------------------------------------------------
  // Text-to-Speech (TTS) Engine — Web Speech API (speechSynthesis)
  // ---------------------------------------------------------------------------

  function updateTtsStatus(text, mode = "idle") {
    const bar = $("tts-status-bar");
    const label = $("tts-status-text");
    const stopBtn = $("stop-tts-btn");
    const dot = $("voice-dot");
    if (label) label.textContent = text;
    if (bar) {
      bar.classList.toggle("speaking", mode === "speaking");
      bar.classList.toggle("error", mode === "error");
    }
    if (stopBtn) stopBtn.disabled = mode !== "speaking";
    if (dot && !state.isRecording) {
      dot.classList.toggle("speaking", mode === "speaking");
    }
  }

  function updateMuteButtonUI() {
    const btn = $("tts-mute-btn");
    if (!btn) return;
    btn.classList.toggle("muted", state.ttsMuted || !state.ttsSupported);
    btn.setAttribute("aria-pressed", String(state.ttsMuted));
    if (!state.ttsSupported) {
      btn.disabled = true;
      btn.textContent = "🔇 Voice: Unavailable";
    } else if (state.ttsMuted) {
      btn.textContent = "🔇 Voice: MUTED";
    } else {
      btn.textContent = "🔊 Voice: ON";
    }
  }

  function loadTtsVoices() {
    if (!state.ttsSupported) return [];
    const voices = window.speechSynthesis.getVoices() || [];
    if (voices.length) {
      state.ttsVoices = voices;
      const prefLang = ($("voice-lang-select") && $("voice-lang-select").value) || "en-IN";
      const best = pickBestVoice("", prefLang);
      if (!state.activeUtterance) {
        updateTtsStatus(
          best
            ? `Voice output ready: ${best.name} (${best.lang})${state.ttsMuted ? " — auto-speak muted" : ""}`
            : `Voice output ready (${prefLang})${state.ttsMuted ? " — auto-speak muted" : ""}`
        );
      }
    }
    return state.ttsVoices;
  }

  function initTtsEngine() {
    updateMuteButtonUI();
    if (!state.ttsSupported) {
      updateTtsStatus("Text-to-Speech is not supported in this browser. Text replies remain active.", "error");
      return;
    }
    loadTtsVoices();
    if (typeof window.speechSynthesis.onvoiceschanged !== "undefined") {
      window.speechSynthesis.addEventListener("voiceschanged", loadTtsVoices);
    }
    // Retry shortly for browsers that populate voices asynchronously without firing immediately
    setTimeout(loadTtsVoices, 400);
  }

  function detectDevanagari(text) {
    return /[\u0900-\u097F]/.test(text || "");
  }

  function detectHinglish(text) {
    const low = String(text || "").toLowerCase();
    const markers = [
      "aapke", "aapka", "aapki", "zaroor", "batayein", "bataiye", "karoon", "karenge",
      "karo", "kar do", "dikhao", "chahiye", "khana", "jagah", "haan", "nahi",
      "mera", "mere", "kuch", "rupaye", "paisa", "mile", "hai", "hain", "mein",
      "kaunsa", "kripya", "hisaab", "ho gaya", "daal", "hatao",
    ];
    return markers.some((m) => low.includes(m));
  }

  function scoreVoiceQuality(voice) {
    const name = `${voice.name || ""}`.toLowerCase();
    let score = 0;
    if (name.includes("natural") || name.includes("neural") || name.includes("online")) score += 4;
    if (name.includes("google")) score += 3;
    if (name.includes("microsoft")) score += 2;
    if (name.includes("enhanced") || name.includes("siri") || name.includes("neerja") || name.includes("prabhat") || name.includes("heera") || name.includes("ravi") || name.includes("swara") || name.includes("madhur")) score += 3;
    if (voice.localService) score += 1;
    if (voice.default) score += 1;
    return score;
  }

  function pickBestVoice(text, preferredLang = "en-IN") {
    const voices = state.ttsVoices.length ? state.ttsVoices : (state.ttsSupported ? window.speechSynthesis.getVoices() || [] : []);
    if (!voices.length) return null;

    const hasDevanagari = detectDevanagari(text);
    const isHinglish = !hasDevanagari && (preferredLang === "hi-IN" || detectHinglish(text));

    let priority;
    if (hasDevanagari) {
      priority = ["hi-in", "hi", "en-in", "en-gb", "en-us", "en"];
    } else if (isHinglish) {
      // Indian English voices pronounce Roman-script Hinglish more naturally; fall back to hi-IN if needed
      priority = ["en-in", "hi-in", "en-gb", "hi", "en-us", "en"];
    } else {
      priority = ["en-in", "en-gb", "en-us", "en"];
    }

    for (const prefix of priority) {
      const matches = voices.filter((v) => (v.lang || "").toLowerCase().replace("_", "-").startsWith(prefix));
      if (matches.length) {
        matches.sort((a, b) => scoreVoiceQuality(b) - scoreVoiceQuality(a));
        return matches[0];
      }
    }
    return voices.find((v) => v.default) || voices[0];
  }

  function sanitizeForSpeech(rawText) {
    if (!rawText) return "";
    let s = String(rawText);
    // Strip code blocks & inline code ticks
    s = s.replace(/```[\s\S]*?```/g, " ");
    s = s.replace(/`([^`]+)`/g, "$1");
    // Strip markdown links [label](url) -> label
    s = s.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");
    // Strip HTML tags just in case
    s = s.replace(/<[^>]+>/g, " ");
    // Strip markdown formatting symbols & bullet prefixes (preserve decimals like 4.8)
    s = s.replace(/[*_#]/g, "");
    s = s.replace(/~~/g, "");
    s = s.replace(/^\s*[-•+]\s+/gm, "");
    // Make currency & ordering symbols sound natural
    s = s.replace(/₹\s*(\d+(?:\.\d+)?)/g, "$1 rupees");
    s = s.replace(/₹/g, " rupees ");
    s = s.replace(/(\d+)\s*[×x]\s*/g, "$1 ");
    s = s.replace(/~\s*(\d+)\s*min\b/gi, "about $1 minutes");
    s = s.replace(/~\s*(\d+)/g, "about $1");
    s = s.replace(/→|->/g, " to ");
    s = s.replace(/&/g, " and ");
    s = s.replace(/\|/g, ", ");
    s = s.replace(/—/g, ", ");
    // Strip emojis / pictographs / variation selectors
    s = s.replace(/[\p{Extended_Pictographic}\uFE0F\u200D]/gu, " ");
    // Clean whitespace and line breaks into natural pauses without splitting decimals (4.8)
    s = s.replace(/\n+/g, ". ");
    s = s.replace(/\s*([,;!?])\s*/g, "$1 ");
    s = s.replace(/\(\s+/g, "(");
    s = s.replace(/\s+\)/g, ")");
    s = s.replace(/:\s*\./g, ".");
    s = s.replace(/\.{2,}/g, ".");
    s = s.replace(/\.\s*,/g, ".");
    s = s.replace(/\s+/g, " ");
    return s.trim();
  }

  function splitIntoSpeechChunks(text, maxLen = 200) {
    if (text.length <= maxLen) return [text];
    const sentences = text.match(/[^.!?]+[.!?]*/g) || [text];
    const chunks = [];
    let current = "";
    for (const part of sentences) {
      const clean = part.trim();
      if (!clean) continue;
      if ((current + " " + clean).trim().length <= maxLen) {
        current = (current + " " + clean).trim();
      } else {
        if (current) chunks.push(current);
        if (clean.length <= maxLen) {
          current = clean;
        } else {
          // Hard split very long single sentences on spaces
          const words = clean.split(" ");
          current = "";
          for (const w of words) {
            if ((current + " " + w).trim().length <= maxLen) {
              current = (current + " " + w).trim();
            } else {
              if (current) chunks.push(current);
              current = w;
            }
          }
        }
      }
    }
    if (current) chunks.push(current);
    return chunks.length ? chunks : [text];
  }

  function clearActiveSpeakerBtn() {
    if (state.activeSpeakerBtn) {
      state.activeSpeakerBtn.classList.remove("speaking");
      state.activeSpeakerBtn.textContent = "🔊";
      state.activeSpeakerBtn = null;
    }
  }

  function stopSpeech() {
    state.speechRunId += 1;
    if (state.speechQueueTimer) {
      clearTimeout(state.speechQueueTimer);
      state.speechQueueTimer = null;
    }
    state.activeUtterance = null;
    clearActiveSpeakerBtn();
    if (state.ttsSupported) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore teardown errors
      }
    }
    if (state.ttsSupported) {
      const prefLang = ($("voice-lang-select") && $("voice-lang-select").value) || "en-IN";
      const best = pickBestVoice("", prefLang);
      updateTtsStatus(
        best
          ? `Voice output ready: ${best.name} (${best.lang})${state.ttsMuted ? " — auto-speak muted" : ""}`
          : `Voice output ready${state.ttsMuted ? " — auto-speak muted" : ""}`
      );
    }
  }

  function speakText(rawText, lang, options = {}) {
    const { force = false, speakerBtn = null } = options;
    if (!force && state.ttsMuted) return;
    if (!state.ttsSupported) {
      if (force) toast("Text-to-Speech is not supported in this browser.", "warn");
      return;
    }

    const cleanText = sanitizeForSpeech(rawText);
    if (!cleanText) return;

    // Always stop previous speech before starting a new response
    stopSpeech();
    const runId = state.speechRunId;

    // Stop active mic recording so Genie doesn't hear her own voice
    if (state.isRecording && state.recognition) {
      try {
        state.recognition.stop();
      } catch {
        // ignore
      }
    }

    const preferredLang = lang || ($("voice-lang-select") && $("voice-lang-select").value) || "en-IN";
    const voice = pickBestVoice(cleanText, preferredLang);
    const chunks = splitIntoSpeechChunks(cleanText, 200);

    if (speakerBtn) {
      state.activeSpeakerBtn = speakerBtn;
      speakerBtn.classList.add("speaking");
      speakerBtn.textContent = "⏹";
    }

    const speakChunk = (index) => {
      if (runId !== state.speechRunId) return;
      if (index >= chunks.length) {
        state.activeUtterance = null;
        clearActiveSpeakerBtn();
        updateTtsStatus(
          voice
            ? `Voice output ready: ${voice.name} (${voice.lang})${state.ttsMuted ? " — auto-speak muted" : ""}`
            : `Voice output ready${state.ttsMuted ? " — auto-speak muted" : ""}`
        );
        return;
      }

      const utter = new SpeechSynthesisUtterance(chunks[index]);
      // Keep strong reference so Chromium GC never cuts off speech mid-sentence
      state.activeUtterance = utter;
      if (voice) {
        utter.voice = voice;
        utter.lang = voice.lang;
      } else {
        utter.lang = detectDevanagari(cleanText) ? "hi-IN" : preferredLang;
      }
      utter.rate = 0.98;
      utter.pitch = 1.0;
      utter.volume = 1.0;

      utter.onstart = () => {
        if (runId !== state.speechRunId) return;
        updateTtsStatus(
          `Speaking${voice ? ` (${voice.name})` : ""}...`,
          "speaking"
        );
      };

      utter.onend = () => {
        if (runId !== state.speechRunId) return;
        speakChunk(index + 1);
      };

      utter.onerror = (event) => {
        if (runId !== state.speechRunId) return;
        // 'canceled' and 'interrupted' are expected when stopping or starting a new utterance
        if (event.error === "canceled" || event.error === "interrupted") return;
        state.activeUtterance = null;
        clearActiveSpeakerBtn();
        if (event.error === "not-allowed") {
          updateTtsStatus("Browser blocked auto-play audio. Click the 🔊 button on Genie's message to listen.", "error");
        } else {
          updateTtsStatus(`Voice playback error (${event.error || "unknown"}). Click 🔊 to retry.`, "error");
        }
      };

      try {
        if (window.speechSynthesis.paused) {
          window.speechSynthesis.resume();
        }
        window.speechSynthesis.speak(utter);
      } catch (err) {
        state.activeUtterance = null;
        clearActiveSpeakerBtn();
        updateTtsStatus("Could not start voice playback. Click 🔊 on a message to retry.", "error");
      }
    };

    // Short delay after cancel() avoids Chromium/Edge dropping the new utterance
    state.speechQueueTimer = setTimeout(() => {
      state.speechQueueTimer = null;
      speakChunk(0);
    }, 60);
  }

  async function sendAgentMessage(message, inputMode = "text", extraFlags = {}) {
    const clean = message.trim();
    if (!clean) return;
    const lang = $("voice-lang-select").value || "en-IN";

    // Stop any previous speech immediately when a new turn begins
    stopSpeech();

    // User message (NEVER spoken)
    appendChatMessage("user", inputMode === "voice" ? `🎙️ ${clean}` : clean);

    // Visual loading indicator while agent executes MCP tools (NEVER spoken)
    const loadingMsg = appendChatMessage("bot", "Genie is checking menus & safety rules...", {
      isLoading: true,
    });

    try {
      const res = await api("/api/agent/chat", {
        method: "POST",
        body: JSON.stringify({
          message: clean,
          session_id: state.agentSessionId,
          input_mode: inputMode,
          language: lang,
          ...extraFlags,
        }),
      });
      loadingMsg.row.remove();
      state.agentSessionId = res.session_id;

      const spokenText = sanitizeForSpeech(res.speech_text || res.reply);
      const botMsg = appendChatMessage("bot", res.reply, {
        status: res.status,
        suggestions: res.suggestions,
        speechText: spokenText,
        language: lang,
        meta: `${res.agent_provider} · ${res.tool_calls.length} MCP call(s) · ${res.latency_ms} ms`,
      });
      renderToolTrace(res.tool_calls);
      renderSecurityEvents(res.security_events);
      if (res.cart) {
        state.cart = res.cart;
        renderCart();
      }
      if (res.order) {
        loadOrders();
        loadCart();
      }

      // Speak ONLY the final user-facing AI response after all MCP tool calls finish
      speakText(spokenText, lang, { speakerBtn: botMsg.speakerBtn });
    } catch (err) {
      loadingMsg.row.remove();
      appendChatMessage("bot", `Error: ${err.message}`, { isError: true });
      toast(err.message, "error");
    }
  }

  function initVoiceAPI() {
    initTtsEngine();
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const startBtn = $("voice-start-btn");
    const stopBtn = $("voice-stop-btn");
    const fallbackBanner = $("voice-fallback-banner");
    const transcriptBox = $("voice-transcript-box");
    const transcriptInput = $("voice-transcript-input");

    if (!SpeechRecognition) {
      startBtn.disabled = true;
      stopBtn.disabled = true;
      fallbackBanner.classList.remove("hidden");
      transcriptBox.classList.remove("hidden");
      $("voice-status-text").textContent = "Speech recognition unavailable in this browser — manual fallback active.";
      return;
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    state.recognition = recognition;

    recognition.onstart = () => {
      state.isRecording = true;
      $("voice-dot").classList.remove("speaking");
      $("voice-dot").classList.add("recording");
      $("voice-status-text").textContent = `Listening (${$("voice-lang-select").value})... speak your order or say "confirm order".`;
      startBtn.disabled = true;
      stopBtn.disabled = false;
      transcriptBox.classList.remove("hidden");
    };

    recognition.onresult = (event) => {
      let combined = "";
      for (let i = 0; i < event.results.length; i++) {
        combined += event.results[i][0].transcript;
      }
      transcriptInput.value = combined.trim();
    };

    recognition.onerror = (event) => {
      let msg = `Voice error: ${event.error}`;
      if (event.error === "not-allowed" || event.error === "permission-denied") {
        msg = "Microphone permission denied. Please allow mic access in your browser settings or type below.";
        fallbackBanner.classList.remove("hidden");
        transcriptBox.classList.remove("hidden");
      }
      $("voice-status-text").textContent = msg;
      toast(msg, "warn");
    };

    recognition.onend = () => {
      state.isRecording = false;
      $("voice-dot").classList.remove("recording");
      startBtn.disabled = false;
      stopBtn.disabled = true;
      if (transcriptInput.value.trim()) {
        $("voice-status-text").textContent = "Review or edit your recognized speech, then click Send Order.";
      } else {
        $("voice-status-text").textContent = "Voice ready — click Start Recording to speak.";
      }
    };

    startBtn.addEventListener("click", async () => {
      // Stop Genie speaking before opening mic so audio never feeds back into STT
      stopSpeech();
      try {
        if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
          await navigator.mediaDevices.getUserMedia({ audio: true });
        }
        transcriptInput.value = "";
        recognition.lang = $("voice-lang-select").value || "en-IN";
        recognition.start();
      } catch (err) {
        fallbackBanner.classList.remove("hidden");
        transcriptBox.classList.remove("hidden");
        toast("Microphone access blocked — use the text fallback box.", "warn");
      }
    });

    stopBtn.addEventListener("click", () => {
      if (state.isRecording && state.recognition) {
        state.recognition.stop();
      }
    });

    $("voice-send-btn").addEventListener("click", () => {
      const txt = transcriptInput.value.trim();
      if (!txt) return;
      if (state.isRecording && state.recognition) {
        try {
          state.recognition.stop();
        } catch {
          // ignore
        }
      }
      transcriptInput.value = "";
      transcriptBox.classList.add("hidden");
      sendAgentMessage(txt, "voice");
    });

    $("voice-clear-btn").addEventListener("click", () => {
      transcriptInput.value = "";
      transcriptBox.classList.add("hidden");
    });
  }

  // ---------------------------------------------------------------------------
  // Orders View & Live Polling
  // ---------------------------------------------------------------------------

  async function loadOrders() {
    if (!state.token) return;
    try {
      state.orders = await api("/api/orders");
      renderOrders();
    } catch (err) {
      console.error(err);
    }
  }

  function renderOrders() {
    const activeCount = state.orders.filter(
      (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED"
    ).length;
    const badge = $("active-orders-badge");
    badge.textContent = String(activeCount);
    badge.classList.toggle("hidden", activeCount === 0);

    const wrap = $("orders-list");
    if (!state.orders.length) {
      wrap.innerHTML = `<div class="card"><p class="muted">No orders yet. Explore restaurants or chat with Genie AI to place your first order!</p></div>`;
      return;
    }

    wrap.innerHTML = state.orders
      .map((o) => {
        const curIdx = LIFECYCLE.indexOf(o.status);
        const canCancel = o.status !== "OUT_FOR_DELIVERY" && o.status !== "DELIVERED" && o.status !== "CANCELLED";
        const canAdvance = curIdx >= 0 && curIdx < LIFECYCLE.length - 1;

        const stepperHtml =
          o.status === "CANCELLED"
            ? `<div class="inline-alert error">Order was CANCELLED.</div>`
            : `<div class="stepper">
                ${LIFECYCLE.map((st, idx) => {
                  const cls = idx < curIdx ? "done" : idx === curIdx ? "current" : "";
                  return `<div class="step ${cls}">${st.replace(/_/g, " ")}</div>`;
                }).join("")}
              </div>`;

        const itemsLine = o.items
          .map((i) => `${i.quantity}× ${escapeHtml(i.name)} (₹${Math.round(i.line_total)})`)
          .join(", ");

        const timelineHtml = o.timeline
          .map((t) => `<div><strong>${escapeHtml(t.status)}</strong> — ${escapeHtml(t.note)} <span class="muted">(${new Date(t.timestamp).toLocaleTimeString()})</span></div>`)
          .join("");

        return `
          <div class="order-card">
            <div class="order-header">
              <div>
                <h3 style="margin:0;">${escapeHtml(o.id)} · ${escapeHtml(o.restaurant_name)}</h3>
                <div class="muted sm">${escapeHtml(itemsLine)}</div>
                <div class="muted sm">Delivering to: ${escapeHtml(o.delivery_address)}</div>
              </div>
              <div style="text-align:right;">
                <div class="price">₹${o.total.toFixed(2)}</div>
                <div class="muted sm">ETA ~${o.eta_minutes} min · ${o.distance_km} km</div>
                ${o.high_value_confirmed ? `<span class="pill warn">High-Value Confirmed</span>` : ""}
              </div>
            </div>
            ${stepperHtml}
            <div style="display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
              ${canAdvance ? `<button class="btn btn-secondary btn-sm adv-order-btn" data-id="${escapeHtml(o.id)}" type="button">⏭️ Advance Status (Simulator)</button>` : ""}
              ${canCancel ? `<button class="btn btn-danger btn-sm cancel-order-btn" data-id="${escapeHtml(o.id)}" type="button">Cancel Order</button>` : ""}
            </div>
            <div class="timeline-list">${timelineHtml}</div>
          </div>
        `;
      })
      .join("");

    wrap.querySelectorAll(".adv-order-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await api(`/api/orders/${encodeURIComponent(b.dataset.id)}/simulate-next`, { method: "POST" });
          await loadOrders();
          toast("Order status advanced!");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    wrap.querySelectorAll(".cancel-order-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await api(`/api/orders/${encodeURIComponent(b.dataset.id)}/cancel`, { method: "POST" });
          await loadOrders();
          toast(`Order ${b.dataset.id} cancelled`);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function startOrderPolling() {
    stopOrderPolling();
    state.ordersTimer = setInterval(() => {
      if (state.orders.some((o) => !["DELIVERED", "CANCELLED"].includes(o.status))) {
        loadOrders();
      }
    }, 5000);
  }

  function stopOrderPolling() {
    if (state.ordersTimer) {
      clearInterval(state.ordersTimer);
      state.ordersTimer = null;
    }
  }

  // ---------------------------------------------------------------------------
  // Profile, Addresses & MCP Token
  // ---------------------------------------------------------------------------

  function populateProfileForm() {
    if (!state.user) return;
    $("prof-name").value = state.user.full_name || "";
    $("prof-phone").value = state.user.phone || "";
    $("prof-diet").value = state.user.dietary_preference || "Vegetarian";
    $("prof-budget").value = state.user.default_budget || 600;
    $("prof-voice-lang").value = state.user.voice_language || "en-IN";
    renderAllergenCheckboxes("prof-allergens", state.user.allergens || []);
    renderAddresses();
  }

  function renderAddresses() {
    const wrap = $("addresses-list");
    const addrs = (state.user && state.user.addresses) || [];
    if (!addrs.length) {
      wrap.innerHTML = `<p class="muted sm">No saved addresses yet. Add one below for accurate distance-based ETA.</p>`;
      return;
    }
    wrap.innerHTML = addrs
      .map(
        (a) => `
        <div class="addr-item">
          <div>
            <strong>${escapeHtml(a.label)}</strong> ${a.is_default ? `<span class="pill veg">Default</span>` : ""}
            <div class="muted sm">${escapeHtml(a.line1)}, ${escapeHtml(a.area)}, ${escapeHtml(a.city)} - ${escapeHtml(a.pincode)}</div>
          </div>
          <div style="display:flex;gap:6px;">
            ${a.is_default ? "" : `<button class="btn btn-secondary btn-sm set-def-addr" data-id="${escapeHtml(a.id)}" type="button">Set Default</button>`}
            <button class="btn btn-ghost btn-sm del-addr" data-id="${escapeHtml(a.id)}" type="button">🗑️</button>
          </div>
        </div>
      `
      )
      .join("");

    wrap.querySelectorAll(".set-def-addr").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/profile/addresses/${encodeURIComponent(b.dataset.id)}/default`, { method: "PUT" });
        state.user = await api("/api/auth/me");
        renderAddresses();
        loadRestaurants();
        toast("Default delivery address updated");
      });
    });

    wrap.querySelectorAll(".del-addr").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/profile/addresses/${encodeURIComponent(b.dataset.id)}`, { method: "DELETE" });
        state.user = await api("/api/auth/me");
        renderAddresses();
        toast("Address removed");
      });
    });
  }

  // ---------------------------------------------------------------------------
  // Event Binding
  // ---------------------------------------------------------------------------

  document.addEventListener("DOMContentLoaded", () => {
    // Auth tabs
    $("tab-login").addEventListener("click", () => {
      $("tab-login").classList.add("active");
      $("tab-signup").classList.remove("active");
      $("login-form").classList.remove("hidden");
      $("signup-form").classList.add("hidden");
    });
    $("tab-signup").addEventListener("click", () => {
      $("tab-signup").classList.add("active");
      $("tab-login").classList.remove("active");
      $("signup-form").classList.remove("hidden");
      $("login-form").classList.add("hidden");
    });

    $("login-form").addEventListener("submit", (e) => {
      e.preventDefault();
      doLogin($("login-email").value.trim(), $("login-password").value);
    });
    $("demo-login-btn").addEventListener("click", () => doLogin("demo@twiggly.ai", "Demo@1234"));
    $("signup-form").addEventListener("submit", doSignup);

    $("logout-btn").addEventListener("click", () => {
      stopSpeech();
      state.token = null;
      state.user = null;
      state.agentSessionId = null;
      localStorage.removeItem("twiggly_token");
      $("chat-messages").innerHTML = "";
      showAuthScreen();
    });

    // Nav tabs
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.addEventListener("click", () => switchView(b.dataset.view));
    });
    $("quick-open-genie").addEventListener("click", () => switchView("agent"));

    // Cart drawer
    $("open-cart-btn").addEventListener("click", () => {
      loadCart();
      openModal("cart-drawer");
    });

    // Close modals/drawers via data-close
    document.addEventListener("click", (e) => {
      const target = e.target.closest("[data-close]");
      if (target) closeModal(target.dataset.close);
    });

    // Filters
    $("apply-filters-btn").addEventListener("click", loadRestaurants);
    $("filter-query").addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadRestaurants();
    });
    ["filter-cuisine", "filter-rating", "filter-sort", "filter-veg", "filter-jain", "filter-open"].forEach((id) => {
      $(id).addEventListener("change", loadRestaurants);
    });

    // Chat form, Mute/Unmute & TTS stop
    $("chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = $("chat-input");
      const val = inp.value;
      inp.value = "";
      sendAgentMessage(val, "text");
    });
    $("tts-mute-btn").addEventListener("click", () => {
      state.ttsMuted = !state.ttsMuted;
      localStorage.setItem("twiggly_tts_muted", String(state.ttsMuted));
      if (state.ttsMuted) {
        stopSpeech();
      } else {
        loadTtsVoices();
      }
      updateMuteButtonUI();
      toast(
        state.ttsMuted
          ? "Automatic voice replies muted. Click 🔊 on any message to replay."
          : "Automatic voice replies enabled."
      );
    });
    $("voice-lang-select").addEventListener("change", () => {
      if (!state.activeUtterance) loadTtsVoices();
    });
    $("stop-tts-btn").addEventListener("click", stopSpeech);

    // Refresh orders
    $("refresh-orders-btn").addEventListener("click", loadOrders);

    // Profile save
    $("profile-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        state.user = await api("/api/profile", {
          method: "PUT",
          body: JSON.stringify({
            full_name: $("prof-name").value.trim(),
            phone: $("prof-phone").value.trim() || null,
            dietary_preference: $("prof-diet").value,
            allergens: getSelectedAllergens("prof-allergens"),
            default_budget: parseFloat($("prof-budget").value),
            voice_language: $("prof-voice-lang").value,
          }),
        });
        updateHeaderPill();
        loadCart();
        loadRestaurants();
        toast("Profile updated! Guardrails immediately re-applied.");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Address create
    $("address-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const [area, lat, lng, pincode] = $("addr-area-preset").value.split("|");
      try {
        await api("/api/profile/addresses", {
          method: "POST",
          body: JSON.stringify({
            label: $("addr-label").value.trim(),
            line1: $("addr-line1").value.trim(),
            area,
            city: "Bengaluru",
            pincode,
            lat: parseFloat(lat),
            lng: parseFloat(lng),
            is_default: $("addr-default").checked,
          }),
        });
        $("addr-label").value = "";
        $("addr-line1").value = "";
        $("addr-default").checked = false;
        state.user = await api("/api/auth/me");
        renderAddresses();
        loadRestaurants();
        toast("Address saved!");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // MCP Token generator
    $("generate-mcp-token-btn").addEventListener("click", async () => {
      try {
        const res = await api("/api/auth/mcp-token", { method: "POST" });
        $("mcp-token-value").value = res.mcp_token;
        $("mcp-snippet-pre").textContent = JSON.stringify(res.claude_desktop_snippet, null, 2);
        $("mcp-token-output").classList.remove("hidden");
        toast(`MCP token issued (valid ${res.expires_in_days} days)`);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("copy-mcp-token-btn").addEventListener("click", async () => {
      await navigator.clipboard.writeText($("mcp-token-value").value);
      toast("MCP token copied to clipboard!");
    });

    initSession();
  });
})();
