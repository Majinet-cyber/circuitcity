// Shared by the two store stock pages. The server validates prices and stock.
(() => {
  const workspace = document.querySelector('.retail-workspace');
  if (!workspace) return;
  const search = workspace.querySelector('[data-filter]');
  const rows = Array.from(workspace.querySelectorAll('[data-search]'));
  if (search) {
    const filter = () => {
      const text = search.value.trim().toLowerCase();
      let hits = 0;
      rows.forEach(row => {
        row.hidden = !row.dataset.search.toLowerCase().includes(text);
        if (!row.hidden) hits++;
      });
      workspace.querySelector('[data-no-match]').hidden = hits !== 0;
    };
    search.addEventListener('input', filter);
    filter();
  }

  const form = workspace.querySelector('[data-delivery]');
  if (!form) return;
  const fields = form.elements;
  const picker = fields.product_id;
  const grocery = !!fields.product_name;
  const preview = form.querySelector('.rt-preview');
  const formatter = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 3 });
  const money = n => 'MK ' + n.toLocaleString('en-GB', { maximumFractionDigits: 2 });
  const amount = field => Number(field.value.replace(/,/g, ''));

  function update() {
    const chosen = picker?.selectedOptions[0]?.dataset || {};
    const serial = chosen.serial === '1';
    const units = serial ? fields.serials.value.split(/[,;\n]/).filter(s => s.trim()).length : amount(fields.quantity);
    const stock = Number(chosen.stock || 0);
    const cost = grocery ? fields.cost_price : fields.new_cost_price;
    const current = cost.value ? amount(cost) : Number(chosen.cost || 0);
    preview.hidden = !grocery && !picker.value;
    const valid = Number.isFinite(units) && units >= 0;
    const unit = chosen.unit || fields.unit?.value || '';
    preview.querySelector('[data-balance]').textContent = valid ? formatter.format(stock + units) + ' ' + unit : '—';
    const hasCost = cost.value !== '' || (!grocery && chosen.cost);
    preview.querySelector('[data-amount]').textContent = valid && units && hasCost && Number.isFinite(current) ?
      money(current * units) : '—';
    const marginRow = preview.querySelector('[data-margin-row]');
    marginRow.hidden = !grocery || !cost.value || !fields.selling_price.value;
    if (!marginRow.hidden) {
      const profit = amount(fields.selling_price) - current;
      const value = preview.querySelector('[data-margin]');
      value.textContent = money(profit);
      value.classList.toggle('loss', profit < 0);
    }
  }

  function select(restore = false) {
    const option = picker?.selectedOptions[0];
    const data = option?.dataset || {};
    const serial = data.serial === '1';
    if (grocery) {
      const custom = !picker?.value;
      form.querySelector('[data-custom]').hidden = !custom;
      fields.product_name.required = custom;
      if (!restore || !form.querySelector('.rt-error')) {
        fields.cost_price.value = data.cost || '';
        fields.selling_price.value = data.price || '';
      }
    } else {
      form.querySelector('#si-serials').hidden = !serial;
      form.querySelector('#si-qty').hidden = serial;
      fields.serials.required = serial;
      fields.quantity.required = !serial;
      form.querySelector('#si-selection').textContent = picker.value ? option.textContent : '';
    }
    if (!restore) {
      // Never carry a previous product's serials, quantity or cost into a delivery.
      fields.quantity.value = '';
      if (!grocery) {
        fields.serials.value = '';
        fields.new_cost_price.value = '';
      }
    }
    rows.forEach(row => row.setAttribute('aria-pressed', String(row.dataset.product === picker?.value)));
    update();
  }

  workspace.querySelectorAll('[data-product]').forEach(row => {
    row.addEventListener('click', () => {
      if (picker.value !== row.dataset.product) {
        picker.value = row.dataset.product;
        select();
      }
      const target = !picker.value ? fields.product_name : picker.selectedOptions[0].dataset.serial === '1' ?
        fields.serials : fields.quantity;
      target.focus({preventScroll: true});
      form.scrollIntoView({block: 'nearest'});
    });
  });
  picker?.addEventListener('change', () => select());
  form.addEventListener('input', update);
  form.addEventListener('submit', () => { form.querySelector('[type=submit]').disabled = true; });
  window.addEventListener('pageshow', () => { form.querySelector('[type=submit]').disabled = false; });
  select(true);
})();
