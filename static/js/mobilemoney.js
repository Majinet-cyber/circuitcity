/* Previews read the same movement map used for posting. The server owns every saved amount. */
(() => {
  const page = document.querySelector("[data-mm-page]");
  if (!page) return;

  const currency = new Intl.NumberFormat("en-MW", { maximumFractionDigits: 2 });
  const money = (value) => "K " + currency.format(value / 100);
  const cents = (input) => {
    const value = String(input ?? "").trim();
    if (!/^-?\d+(\.\d{1,2})?$/.test(value)) return null;
    const [whole, fraction = ""] = value.replace("-", "").split(".");
    const minor = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
    return Number.isSafeInteger(minor)
      ? minor * (value.startsWith("-") ? -1 : 1)
      : null;
  };
  const readData = (id) => JSON.parse(document.getElementById(id).textContent);
  const tx = page.querySelector("#mm-transaction");
  if (tx) {
    const directions = readData("mm-movements");
    const amount = tx.elements.amount;
    const preview = () => {
      const principal = cents(amount.value);
      const signs = directions[tx.elements.tx_type.value];
      ["cash", "float"].forEach((name, index) => {
        const sign = signs[index];
        const caption =
          sign === 0 ? "No movement" : sign > 0 ? "Increase" : "Decrease";
        document.getElementById("mm-" + name + "-effect").textContent =
          sign && principal > 0
            ? (sign > 0 ? "+" : "−") + money(principal)
            : caption;
      });
    };
    tx.addEventListener("input", preview);
    tx.querySelectorAll("[data-amount]").forEach((button) => {
      button.addEventListener("click", () => {
        amount.value = button.dataset.amount;
        preview();
      });
    });
    preview();
  }

  const close = page.querySelector("#mm-close");
  if (close) {
    const moves = readData("mm-close-movements");
    const expectedWallets = readData("mm-expected-wallets");
    const differenceLabel = (delta) => delta === 0
      ? "Balanced"
      : money(Math.abs(delta)) + (delta < 0 ? " short" : " over");
    const compare = () => {
      close.querySelectorAll("[data-wallet-difference]").forEach((node) => {
        const key = node.dataset.walletDifference;
        const expected = cents(expectedWallets[key]);
        const counted = cents(close.elements["wallet_" + key].value);
        node.textContent = "Expected " + money(expected);
        node.className = "em-help";
        if (counted !== null) {
          node.textContent += " · " + differenceLabel(counted - expected);
          node.className = counted === expected ? "mm-good" : "mm-warn";
        }
      });
      ["cash", "float"].forEach((kind) => {
        const start = cents(close.elements["opening_" + kind].value);
        let counted = cents(close.elements["actual_closing_" + kind].value);
        if (kind === "float" && counted === null) {
          const wallets = Array.from(
            close.querySelectorAll('[name^="wallet_"]'),
            (input) => cents(input.value),
          );
          if (wallets.every((value) => value !== null))
            counted = wallets.reduce((a, b) => a + b, 0);
        }
        const expected = start === null ? null : start + cents(moves[kind]);
        const node = document.getElementById("mm-" + kind + "-diff");
        if (counted === null || expected === null) {
          node.textContent = "Awaiting count";
          return;
        }
        const diff = counted - expected;
        node.textContent = differenceLabel(diff);
        node.className = diff === 0 ? "mm-good" : "mm-warn";
      });
    };
    close.addEventListener("input", compare);
    compare();
  }

  const rule = page.querySelector('select[name="rule_type"]');
  if (rule) {
    const show = () =>
      page.querySelectorAll("[data-rule-field]").forEach((label) => {
        label.hidden = !label.dataset.ruleField.split(" ").includes(rule.value);
        label.querySelector("input").disabled = label.hidden;
      });
    rule.addEventListener("change", show);
    show();
  }

  page.querySelectorAll('form[method="post"]').forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (form.dataset.pending) {
        event.preventDefault();
        return;
      }
      form.dataset.pending = "true";
      const button = event.submitter;
      if (button) {
        button.dataset.original = button.textContent;
        button.disabled = true;
        button.textContent = "Saving…";
      }
    });
  });
  window.addEventListener("pageshow", () => {
    page.querySelectorAll("form[data-pending]").forEach((form) => {
      delete form.dataset.pending;
      const button = form.querySelector("button[data-original]");
      if (button) {
        button.disabled = false;
        button.textContent = button.dataset.original;
      }
    });
  });

  const canvas = page.querySelector("#mm-trend");
  if (canvas && window.Chart) {
    const { labels, amounts } = readData("mm-chart-data");
    new window.Chart(canvas, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Recorded commission",
            data: amounts.map(Number),
            backgroundColor: "#b96532",
            borderRadius: 3,
          },
        ],
      },
      options: {
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => "K " + currency.format(ctx.parsed.y),
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              maxTicksLimit: 5,
              callback: function (value) {
                return this.getLabelForValue(value).slice(5);
              },
            },
          },
          y: { beginAtZero: true, ticks: { maxTicksLimit: 4 } },
        },
      },
    });
  }
})();
