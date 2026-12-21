/*
  JavaScript do DragonServiceManeger.
  A interface apenas ajuda na seleção e na prévia dos valores; o servidor Python
  sempre consulta os dados reais e valida tudo antes de salvar.
*/
(function () {
  "use strict";

  // Modal da lista completa de entregas no painel.
  document.querySelectorAll("[data-open-dialog]").forEach(function (button) {
    button.addEventListener("click", function () {
      const dialog = document.getElementById(button.dataset.openDialog);
      if (dialog && typeof dialog.showModal === "function" && !dialog.open) {
        dialog.showModal();
      }
    });
  });
  document.querySelectorAll("[data-close-dialog]").forEach(function (button) {
    button.addEventListener("click", function () {
      const dialog = button.closest("dialog");
      if (dialog && dialog.open) dialog.close();
    });
  });
  document.querySelectorAll("dialog").forEach(function (dialog) {
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close();
    });
  });


  const customerSearch = document.getElementById("customer-search");
  const customerId = document.getElementById("customer-id");
  const customerResults = document.getElementById("customer-results");
  const vehicleSelect = document.getElementById("vehicle-select");
  const customerApi = window.DSM_CUSTOMER_API;
  const vehicleApi = window.DSM_VEHICLE_API;
  const serviceApi = window.DSM_SERVICE_API;
  const serviceBranchSelect = document.getElementById("order-branch-id");

  function serviceSearchUrl(term) {
    const url = new URL(serviceApi, window.location.origin);
    const branchId = serviceBranchSelect
      ? serviceBranchSelect.value
      : window.DSM_SERVICE_BRANCH_ID;
    if (branchId) url.searchParams.set("branch_id", branchId);
    else url.searchParams.delete("branch_id");
    url.searchParams.set("q", term);
    return url.toString();
  }
  // Atualização centralizada das notificações: novos tipos são exibidos
  // automaticamente desde que sejam gravados em OperationalNotification.
  const liveNotifications = document.getElementById("dsm-live-notifications");
  if (liveNotifications) {
    const api = liveNotifications.dataset.api;
    let lastNotificationId = Number(liveNotifications.dataset.cursor || 0);
    let polling = false;

    function updateBadge(id, value) {
      const badge = document.getElementById(id);
      if (!badge) return;
      const count = Number(value || 0);
      badge.textContent = String(count);
      badge.hidden = count < 1;
    }

    function showNotificationToast(item) {
      const host = document.getElementById("dsm-notification-toasts") || (function () {
        const element = document.createElement("div");
        element.id = "dsm-notification-toasts";
        element.style.cssText = "position:fixed;right:20px;top:20px;z-index:9999;display:flex;flex-direction:column;gap:10px;width:min(360px,calc(100vw - 40px));";
        document.body.appendChild(element);
        return element;
      })();

      const toast = document.createElement("a");
      toast.href = item.url || "#";
      toast.style.cssText = "display:block;padding:14px 16px;border-radius:10px;background:#20252d;color:#fff;text-decoration:none;box-shadow:0 8px 28px rgba(0,0,0,.28);border-left:4px solid #4da3ff;";
      const title = document.createElement("strong");
      title.textContent = item.title || "Nova notificação";
      title.style.cssText = "display:block;margin-bottom:5px;";
      const message = document.createElement("span");
      message.textContent = item.message || "Você recebeu uma nova notificação.";
      message.style.cssText = "display:block;font-size:13px;line-height:1.45;color:#e1e5eb;";
      toast.appendChild(title);
      toast.appendChild(message);
      host.appendChild(toast);
      window.setTimeout(function () {
        toast.style.opacity = "0";
        toast.style.transition = "opacity .25s ease";
        window.setTimeout(function () { toast.remove(); }, 300);
      }, 8000);
    }

    async function pollNotifications() {
      if (polling || document.hidden) return;
      polling = true;
      try {
        const response = await fetch(api + "?after_id=" + encodeURIComponent(lastNotificationId), {
          credentials: "same-origin",
          headers: { "X-Requested-With": "fetch" },
          cache: "no-store"
        });
        if (!response.ok) return;
        const data = await response.json();
        updateBadge("orders-notification-count", data.orders_count);
        updateBadge("finance-notification-count", data.finance_count);
        (data.notifications || []).forEach(function (item) {
          if (Number(item.id) > lastNotificationId) {
            lastNotificationId = Number(item.id);
            showNotificationToast(item);
          }
        });
      } catch (error) {
        // Falhas temporárias de rede não interrompem as próximas consultas.
      } finally {
        polling = false;
      }
    }

    pollNotifications();
    window.setInterval(pollNotifications, 5000);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) pollNotifications();
    });
  }


  function formatBRL(value) {
    return Number(value || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function clearResults(container) {
    if (container) container.innerHTML = "";
  }

  function showResults(container, items, onSelect, formatter) {
    clearResults(container);
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "autocomplete-empty";
      empty.textContent = "Nenhum resultado encontrado.";
      container.appendChild(empty);
      return;
    }
    items.forEach(function (item) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "autocomplete-option";
      button.textContent = formatter(item);
      button.addEventListener("click", function () {
        onSelect(item);
        clearResults(container);
      });
      container.appendChild(button);
    });
  }

  async function loadVehicles(selectedCustomerId, selectedVehicleId) {
    if (!vehicleSelect) return;
    vehicleSelect.innerHTML = "";
    vehicleSelect.disabled = true;
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Carregando veículos...";
    vehicleSelect.appendChild(placeholder);
    try {
      const url = vehicleApi.replace(/\/0\/veiculos$/, "/" + String(selectedCustomerId) + "/veiculos");
      const response = await fetch(url, { headers: { "X-Requested-With": "fetch" } });
      if (!response.ok) throw new Error("Falha ao consultar veículos");
      const vehicles = await response.json();
      vehicleSelect.innerHTML = "";
      const first = document.createElement("option");
      first.value = "";
      first.textContent = vehicles.length ? "Selecione o veículo" : "Este cliente não possui veículos";
      vehicleSelect.appendChild(first);
      vehicles.forEach(function (vehicle) {
        const option = document.createElement("option");
        option.value = vehicle.id;
        option.textContent = vehicle.label;
        if (String(vehicle.id) === String(selectedVehicleId || "")) option.selected = true;
        vehicleSelect.appendChild(option);
      });
      vehicleSelect.disabled = vehicles.length === 0;
    } catch (error) {
      vehicleSelect.innerHTML = "<option value=''>Não foi possível carregar veículos</option>";
    }
  }

  if (customerSearch && customerId && customerResults) {
    let timer;
    customerSearch.addEventListener("input", function () {
      const term = customerSearch.value.trim();
      customerId.value = "";
      if (vehicleSelect) {
        vehicleSelect.innerHTML = "<option value=''>Selecione primeiro o cliente</option>";
        vehicleSelect.disabled = true;
      }
      clearTimeout(timer);
      if (term.length < 2) { clearResults(customerResults); return; }
      timer = setTimeout(async function () {
        try {
          const response = await fetch(customerApi + "?q=" + encodeURIComponent(term));
          const customers = await response.json();
          showResults(customerResults, customers, function (customer) {
            customerSearch.value = customer.name + " · " + customer.phone;
            customerId.value = customer.id;
            loadVehicles(customer.id, null);
          }, function (customer) { return customer.name + " · " + customer.phone; });
        } catch (error) {
          clearResults(customerResults);
        }
      }, 220);
    });
    customerSearch.addEventListener("blur", function () {
      window.setTimeout(function () { clearResults(customerResults); }, 180);
    });
  }

  // Linhas de serviços: busca pelo nome, inclusão, substituição e cálculo de prévia.
  const serviceRows = document.getElementById("service-rows");
  const rowTemplate = document.getElementById("service-row-template");
  const addRowButton = document.getElementById("add-service-row");
  if (serviceRows && rowTemplate && addRowButton) {
    const globalDiscountInput = document.getElementById("global-discount");
    const subtotalPreview = document.getElementById("subtotal-preview");
    const totalPreview = document.getElementById("total-preview");

    function numberValue(input) {
      const parsed = Number.parseFloat(input && input.value ? input.value : "0");
      return Number.isFinite(parsed) ? parsed : 0;
    }

    function recalculate() {
      let subtotal = 0;
      let discounts = 0;
      serviceRows.querySelectorAll(".service-row").forEach(function (row) {
        const search = row.querySelector(".service-search");
        const priceInput = row.querySelector('input[name="unit_price[]"]');
        const discount = row.querySelector('input[name="item_discount[]"]');
        const courtesy = row.querySelector(".courtesy-toggle");
        const price = numberValue(priceInput);
        const quantity = Math.max(1, numberValue(row.querySelector('input[name="quantity[]"]')));
        const gross = price * quantity;
        const rowDiscount = courtesy && courtesy.checked ? gross : Math.max(0, Math.min(gross, numberValue(discount)));
        subtotal += gross;
        discounts += rowDiscount;
        const lineLabel = row.querySelector(".line-preview strong");
        if (lineLabel) lineLabel.textContent = formatBRL(Math.max(0, gross - rowDiscount));
        if (discount) { discount.max = gross.toFixed(2); discount.readOnly = !!(courtesy && courtesy.checked); if (courtesy && courtesy.checked) discount.value = gross.toFixed(2); }
      });
      const beforeGeneral = Math.max(0, subtotal - discounts);
      const globalDiscount = Math.max(0, Math.min(beforeGeneral, numberValue(globalDiscountInput)));
      if (globalDiscountInput) globalDiscountInput.max = beforeGeneral.toFixed(2);
      if (subtotalPreview) subtotalPreview.textContent = formatBRL(subtotal);
      if (totalPreview) totalPreview.textContent = formatBRL(Math.max(0, beforeGeneral - globalDiscount));
    }

    function configureServiceSearch(row, initial) {
      const search = row.querySelector(".service-search");
      const hiddenId = row.querySelector(".service-id");
      const itemId = row.querySelector(".item-id");
      const results = row.querySelector(".service-results");
      let timer;
      let selectedLabel = initial ? initial.service_name : "";

      if (initial) {
        search.value = initial.service_name || "";
        search.dataset.price = initial.unit_price || "0";
        hiddenId.value = initial.service_id || "";
        itemId.value = initial.item_id || "";
        row.querySelector('input[name="unit_price[]"]').value = initial.unit_price || 0;
        row.querySelector('input[name="quantity[]"]').value = initial.quantity || 1;
        row.querySelector('input[name="item_discount[]"]').value = initial.discount_amount || 0;
      }

      search.addEventListener("input", function () {
        const term = search.value.trim();
        if (search.value !== selectedLabel) {
          hiddenId.value = "";
          search.dataset.price = "0";
        }
        clearTimeout(timer);
        if (term.length < 2) { clearResults(results); recalculate(); return; }
        timer = setTimeout(async function () {
          try {
            const response = await fetch(serviceSearchUrl(term));
            const services = await response.json();
            showResults(results, services, function (service) {
              if (String(hiddenId.value || "") !== String(service.id)) {
                row.querySelector('input[name="quantity[]"]').value = 1;
              }
              search.value = service.name;
              search.dataset.price = service.price;
              row.querySelector('input[name="unit_price[]"]').value = service.price;
              selectedLabel = service.name;
              hiddenId.value = service.id;
              recalculate();
            }, function (service) {
              return service.name + " — " + formatBRL(Number(service.price));
            });
          } catch (error) { clearResults(results); }
        }, 220);
        recalculate();
      });
      search.addEventListener("blur", function () {
        window.setTimeout(function () { clearResults(results); }, 180);
      });
      row.querySelectorAll('input[name="unit_price[]"], input[name="item_discount[]"]').forEach(function (field) {
        field.addEventListener("input", recalculate);
        field.addEventListener("change", recalculate);
      });
      const courtesy = row.querySelector(".courtesy-toggle");
      const courtesyValue = row.querySelector(".courtesy-value");
      if (courtesy) {
        courtesy.checked = !!(initial && initial.is_courtesy);
        if (courtesyValue) courtesyValue.value = courtesy.checked ? "1" : "0";
        courtesy.addEventListener("change", function () {
          if (courtesyValue) courtesyValue.value = courtesy.checked ? "1" : "0";
          const search = row.querySelector(".service-search");
          const price = row.querySelector('input[name="unit_price[]"]');
          const discount = row.querySelector('input[name="item_discount[]"]');
          if (discount) discount.value = courtesy.checked ? (numberValue(price) * Math.max(1, numberValue(row.querySelector('input[name="quantity[]"]')))).toFixed(2) : "0";
          recalculate();
        });
      }
    }

    function addRow(initial) {
      const fragment = rowTemplate.content.cloneNode(true);
      const row = fragment.querySelector(".service-row");
      configureServiceSearch(row, initial || null);
      row.querySelector(".remove-row").addEventListener("click", function () {
        row.remove();
        recalculate();
      });
      serviceRows.appendChild(fragment);
      recalculate();
    }

    addRowButton.addEventListener("click", function () { addRow(null); });
    if (serviceBranchSelect) {
      serviceBranchSelect.addEventListener("change", function () {
        serviceRows.innerHTML = "";
        addRow(null);
      });
    }
    if (globalDiscountInput) {
      globalDiscountInput.addEventListener("input", recalculate);
      globalDiscountInput.addEventListener("change", recalculate);
    }

    const initialItems = window.DSM_INITIAL_ITEMS || [];
    if (initialItems.length) initialItems.forEach(addRow);
    else addRow(null);
  }

  // Exibe parcelas somente quando o pagamento estiver marcado como pago no crédito.
  function configureCreditField(statusId, methodId, installmentsId) {
    const status = document.getElementById(statusId);
    const method = document.getElementById(methodId);
    const installments = document.getElementById(installmentsId);
    if (!method || !installments) return;
    function refresh() {
      const paid = !status || status.value === "paid";
      const credit = method.value === "credit";
      installments.classList.toggle("is-hidden", !(paid && credit));
      method.disabled = status && status.value !== "paid";
    }
    method.addEventListener("change", refresh);
    if (status) status.addEventListener("change", refresh);
    refresh();
  }
  configureCreditField("detail-payment-status", "detail-payment-method", "detail-installments");

  // Financeiro: verifica alterações feitas por outros usuários sem interromper formulários.
  const financeLive = document.getElementById("dsm-finance-live");
  if (financeLive) {
    const versionApi = financeLive.dataset.api;
    let currentVersion = financeLive.dataset.version || "";
    let checkingVersion = false;
    let updatePending = false;

    function financePageIsBusy() {
      const active = document.activeElement;
      const editingControl = active && financeLive.contains(active) &&
        /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName);
      const openDialog = Array.from(financeLive.querySelectorAll("dialog")).some(dialog => dialog.open);
      const changedForm = Array.from(financeLive.querySelectorAll("form")).some(form => form.dataset.dsmDirty === "1");
      return editingControl || openDialog || changedForm;
    }

    financeLive.addEventListener("input", function (event) {
      const form = event.target.closest("form");
      if (form) form.dataset.dsmDirty = "1";
    });
    financeLive.addEventListener("change", function (event) {
      const form = event.target.closest("form");
      if (form) form.dataset.dsmDirty = "1";
    });

    async function checkFinanceVersion() {
      if (checkingVersion || document.hidden) return;
      checkingVersion = true;
      try {
        const response = await fetch(versionApi, {
          credentials: "same-origin",
          headers: { "X-Requested-With": "fetch" },
          cache: "no-store"
        });
        if (!response.ok) return;
        const data = await response.json();
        if (data.version && data.version !== currentVersion) updatePending = true;
        const pendingNotice = document.getElementById("dsm-finance-update-pending");
        if (updatePending && financePageIsBusy()) {
          if (pendingNotice) pendingNotice.hidden = false;
        } else if (updatePending) {
          if (pendingNotice) pendingNotice.hidden = true;
          window.location.reload();
        }
      } catch (error) {
        // Uma falha temporária não interrompe as próximas verificações.
      } finally {
        checkingVersion = false;
      }
    }

    window.setInterval(checkFinanceVersion, 15000);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) checkFinanceVersion();
    });
  }

  // Financeiro: calcula o total das comissões marcadas para baixa em lote.
  const commissionForm = document.getElementById("commission-payment-form");
  if (commissionForm) {
    const totalLabel = document.getElementById("selected-commission-total");
    const selectedCount = document.getElementById("selected-commission-count");
    const boxes = commissionForm.querySelectorAll('input[name="sale_ids[]"]');
    function updateCommissionTotal() {
      let total = 0;
      let count = 0;
      boxes.forEach(function (box) {
        if (box.checked) { total += Number(box.dataset.amount || 0); count += 1; }
      });
      if (totalLabel) totalLabel.textContent = formatBRL(total);
      if (selectedCount) selectedCount.textContent = String(count);
    }
    boxes.forEach(function (box) { box.addEventListener("change", updateCommissionTotal); });
    updateCommissionTotal();
  }
})();
