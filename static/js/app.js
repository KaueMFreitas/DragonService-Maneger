/*
  JavaScript do DragonServiceManeger.
  A interface apenas ajuda na seleção e na prévia dos valores; o servidor Python
  sempre consulta os dados reais e valida tudo antes de salvar.
*/
(function () {
  "use strict";

  const customerSearch = document.getElementById("customer-search");
  const customerId = document.getElementById("customer-id");
  const customerResults = document.getElementById("customer-results");
  const vehicleSelect = document.getElementById("vehicle-select");
  const customerApi = window.DSM_CUSTOMER_API;
  const vehicleApi = window.DSM_VEHICLE_API;
  const serviceApi = window.DSM_SERVICE_API;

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
        const qty = row.querySelector('input[name="quantity[]"]');
        const discount = row.querySelector('input[name="item_discount[]"]');
        const courtesy = row.querySelector(".courtesy-toggle");
        const price = numberValue({ value: search ? search.dataset.price : "0" });
        const quantity = Math.max(1, Math.min(100, numberValue(qty)));
        const gross = price * quantity;
        const rowDiscount = courtesy && courtesy.checked ? gross : Math.max(0, Math.min(gross, numberValue(discount)));
        subtotal += gross;
        discounts += rowDiscount;
        const lineLabel = row.querySelector(".line-preview strong");
        if (lineLabel) lineLabel.textContent = formatBRL(Math.max(0, gross - rowDiscount));
        if (discount) { discount.max = gross.toFixed(2); discount.readOnly = !!(courtesy && courtesy.checked); if (courtesy && courtesy.checked) discount.value = gross.toFixed(2); }
        const reason = row.querySelector(".courtesy-reason");
        if (reason) { reason.readOnly = !(courtesy && courtesy.checked); reason.required = !!(courtesy && courtesy.checked); }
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
            const response = await fetch(serviceApi + "?q=" + encodeURIComponent(term));
            const services = await response.json();
            showResults(results, services, function (service) {
              search.value = service.name;
              search.dataset.price = service.price;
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
      row.querySelectorAll('input[name="quantity[]"], input[name="item_discount[]"], input[name="courtesy_reason[]"]').forEach(function (field) {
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
          const qty = row.querySelector('input[name="quantity[]"]');
          const discount = row.querySelector('input[name="item_discount[]"]');
          if (discount) discount.value = courtesy.checked ? (numberValue({value: search.dataset.price}) * numberValue(qty)).toFixed(2) : "0";
          recalculate();
        });
      }
      const reason = row.querySelector(".courtesy-reason");
      if (reason) reason.value = initial && initial.courtesy_reason ? initial.courtesy_reason : "";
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
