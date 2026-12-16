/*
  JavaScript do DragonServiceManeger.
  Mantemos aqui somente interações visuais; regras e valores são sempre
  recalculados e validados no servidor Python antes de salvar no banco.
*/
(function () {
  "use strict";

  // -------------------------------------------------------------------------
  // FORMULÁRIO DE VENDA: selecionar cliente e carregar os veículos dele.
  // -------------------------------------------------------------------------
  const customerSelect = document.getElementById("customer-select");
  const vehicleSelect = document.getElementById("vehicle-select");
  if (customerSelect && vehicleSelect) {
    const vehiclesByCustomer = window.DSM_VEHICLES || {};
    function updateVehicles() {
      const selectedCustomer = customerSelect.value;
      const vehicles = vehiclesByCustomer[selectedCustomer] || [];
      vehicleSelect.innerHTML = "";
      const first = document.createElement("option");
      first.value = "";
      first.textContent = vehicles.length ? "Selecione o veículo" : "Este cliente não possui veículos";
      vehicleSelect.appendChild(first);
      vehicles.forEach(function (vehicle) {
        const option = document.createElement("option");
        option.value = vehicle.id;
        option.textContent = vehicle.label;
        vehicleSelect.appendChild(option);
      });
    }
    customerSelect.addEventListener("change", updateVehicles);
    updateVehicles();
  }

  // -------------------------------------------------------------------------
  // FORMULÁRIO DE VENDA: adicionar serviços e mostrar uma prévia dos valores.
  // O servidor não confia nesses valores de prévia: consulta o catálogo e
  // refaz todos os cálculos antes de gravar a venda.
  // -------------------------------------------------------------------------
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

    function formatBRL(value) {
      return value.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
    }

    function recalculate() {
      let subtotal = 0;
      let itemDiscounts = 0;
      serviceRows.querySelectorAll(".service-row").forEach(function (row) {
        const serviceSelect = row.querySelector('select[name="service_id[]"]');
        const qtyInput = row.querySelector('input[name="quantity[]"]');
        const discountInput = row.querySelector('input[name="item_discount[]"]');
        const selectedOption = serviceSelect && serviceSelect.selectedOptions[0];
        const unitPrice = selectedOption ? numberValue({ value: selectedOption.dataset.price }) : 0;
        const quantity = Math.max(1, Math.min(100, numberValue(qtyInput)));
        const gross = unitPrice * quantity;
        const discount = Math.max(0, Math.min(gross, numberValue(discountInput)));
        const lineTotal = Math.max(0, gross - discount);
        subtotal += gross;
        itemDiscounts += discount;
        const lineLabel = row.querySelector(".line-preview strong");
        if (lineLabel) lineLabel.textContent = formatBRL(lineTotal);
        if (discountInput) discountInput.max = gross.toFixed(2);
      });
      const beforeGeneralDiscount = Math.max(0, subtotal - itemDiscounts);
      const globalDiscount = Math.max(0, Math.min(beforeGeneralDiscount, numberValue(globalDiscountInput)));
      if (globalDiscountInput) globalDiscountInput.max = beforeGeneralDiscount.toFixed(2);
      subtotalPreview.textContent = formatBRL(subtotal);
      totalPreview.textContent = formatBRL(Math.max(0, beforeGeneralDiscount - globalDiscount));
    }

    function addRow() {
      const fragment = rowTemplate.content.cloneNode(true);
      const row = fragment.querySelector(".service-row");
      row.querySelectorAll("input, select").forEach(function (field) {
        field.addEventListener("input", recalculate);
        field.addEventListener("change", recalculate);
      });
      row.querySelector(".remove-row").addEventListener("click", function () {
        row.remove();
        recalculate();
      });
      serviceRows.appendChild(fragment);
      recalculate();
    }

    addRowButton.addEventListener("click", addRow);
    if (globalDiscountInput) globalDiscountInput.addEventListener("input", recalculate);
    addRow();
  }

  // Exibe quantidade de parcelas somente quando Crédito estiver selecionado.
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
  configureCreditField("payment-status", "payment-method", "installments-field");
  configureCreditField("detail-payment-status", "detail-payment-method", "detail-installments");
})();
