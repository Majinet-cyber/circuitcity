const home = "/mobile-money/dashboard/";
const record = "/mobile-money/transactions/";
const close = "/mobile-money/reconciliation/";

// Each journey owns a fresh local test outlet so a completed close never affects another test.
function newOutlet() {
  return cy
    .task(
      "djangoShell",
      `
    import json
    from uuid import uuid4
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from inventory.models import Location
    from tenants.models import Business, Membership
    users = get_user_model().objects
    source = users.get(email="mobile_money.manager@e2e.emajinet.test")
    suffix = uuid4().hex[:12]
    accounts = {}
    for role in ("manager", "agent"):
        email = f"counter-{suffix}-{role}@e2e.emajinet.test"
        accounts[role] = users.create(username=email, email=email, password=source.password)
    business = Business.objects.create(name="Test counter " + suffix, slug="counter-" + suffix,
        business_kind="mobile_money", created_by=accounts["manager"], status="ACTIVE", currency="MWK")
    location = Location.objects.create(business=business, name="Till", is_default=True)
    for role, user in accounts.items():
        Membership.objects.create(user=user, business=business, role=role.upper(), location=location)
        user.groups.add(Group.objects.get_or_create(name=f"biz:{business.pk}:{role.upper()}")[0])
    print(json.dumps({k:u.email for k,u in accounts.items()}))
  `,
    )
    .then((output) => JSON.parse(output.trim().split("\n").pop()));
}

function login(account, password) {
  cy.visit("/accounts/login/");
  cy.get('[data-cy="login-email"]').type(account);
  cy.get('[data-cy="login-password"]').type(password, { log: false });
  cy.get('[data-cy="login-submit"]').click();
  cy.location("pathname").should("eq", home);
}

function opening() {
  cy.contains("a", "Enter opening balances").click();
  const balances = {
    cash: 100000,
    wallet_airtel: 80000,
    wallet_tnm: 30000,
    wallet_bank: 0,
    wallet_other: 0,
  };
  Object.entries(balances).forEach(([field, amount]) =>
    cy.get('[name="' + field + '"]').type(String(amount)),
  );
  cy.contains("button", "Save opening count").click();
  cy.get('[data-cy="cash-balance"]').should("have.text", "K 100,000");
}

function entry(kind, provider, amount, cashEffect, floatEffect) {
  cy.visit(record + "?type=" + kind);
  cy.get('[name="tx_type"]:checked').should("have.value", kind);
  cy.get('input[name="network"][value="' + provider + '"]').check();
  cy.get("#mm-amount").type(String(amount));
  cy.get("#mm-cash-effect").should("have.text", cashEffect);
  cy.get("#mm-float-effect").should("have.text", floatEffect);
  cy.get('[data-cy="record-transaction"]').click();
  cy.get('[data-cy="saved-receipt"]')
    .should("contain", "Transaction recorded")
    .and("contain", "MM-");
}

describe("Mobile money counter", () => {
  let accounts, password;
  beforeEach(() => {
    cy.fixture("e2e-users.json").then((fixture) => {
      password = fixture.password;
    });
    newOutlet().then((result) => {
      accounts = result;
      login(accounts.manager, password);
    });
  });

  it("opens wallets, records both providers and closes a balanced day", () => {
    cy.viewport(390, 844);
    cy.get('[data-cy="cash-balance"]').should("have.text", "—");
    opening();
    cy.get('[data-cy="mobile-nav-sell"]')
      .should("have.attr", "href", record)
      .click();
    cy.get("#mm-amount")
      .type("-5")
      .then((input) => expect(input[0].checkValidity()).to.equal(false));
    cy.visit("/mobile-money/commissions/");
    cy.contains("summary", "Add commission rule").click();
    cy.get('[name="network"]').select("airtel");
    cy.get('[name="tx_type"]').select("cash_in");
    cy.get('[name="rule_type"]').select("fixed");
    cy.get('[name="fixed_amount"]').type("150");
    cy.contains("button", "Save rule").click();
    entry("cash_in", "airtel", 50000, "+K 50,000", "−K 50,000");
    cy.get('[data-cy="saved-receipt"]').should("contain", "K 150");
    entry("cash_out", "tnm", 10000, "−K 10,000", "+K 10,000");
    entry("float_purchase", "tnm", 20000, "−K 20,000", "+K 20,000");
    cy.visit(home);
    cy.get('[data-cy="cash-balance"]').should("have.text", "K 120,000");
    cy.get('[data-cy="float-balance"]').should("have.text", "K 90,000");
    cy.contains(".mm-actions a", "End of day").click();
    cy.get('[name="actual_closing_cash"]').type("120000");
    cy.get('[name="actual_closing_float"]').type("90000");
    cy.get("#mm-float-diff").should("have.text", "Balanced");
    cy.contains("button", "Complete reconciliation").click();
    cy.contains(".mm-entry", "Balanced").should("exist");
    cy.visit(record);
    cy.get("#mm-transaction").should("not.exist");
  });

  it("tracks partial repayments, settles once and preserves a closing shortage", () => {
    opening();
    cy.contains(".mm-actions a", "Record credit").click();
    cy.get('[name="customer_name"]').type("Market customer");
    cy.get('[name="amount_credited"]').type("5000");
    cy.contains("button", "Save credit or debt").click();
    cy.contains("summary", "Repay or see history").click();
    cy.get('[name="amount"]').type("2000");
    cy.contains("button", "Record repayment").click();
    cy.contains(".mm-entry", "Market customer").should(
      "contain",
      "K 3,000 due",
    );
    cy.visit("/mobile-money/settlements/");
    cy.get('[name="agent_name"]').type("Next counter");
    cy.get('[name="amount"]').type("3000");
    cy.contains("button", "Save entry").click();
    cy.contains("button", "Mark settled").click();
    cy.contains("summary", "Settled history").click();
    cy.contains(".mm-list", "Next counter").should("contain", "K 3,000");
    cy.clearCookies();
    login(accounts.agent, password);
    cy.visit("/mobile-money/commissions/");
    cy.contains("summary", "Add commission rule").should("not.exist");
    cy.visit(close);
    cy.get('[name="actual_closing_cash"]').type("99000");
    cy.get('[name="actual_closing_float"]').type("110000");
    cy.get("#mm-cash-diff").should("have.text", "K 1,000 short");
    cy.contains("button", "Complete reconciliation").click();
    cy.contains(".mm-entry", "Difference recorded").should(
      "contain",
      "K -1,000",
    );
  });

  it("shows opposite provider differences even when the cash and total float match", () => {
    opening();
    cy.visit(close);
    cy.get('[name="actual_closing_cash"]').type("100000");
    cy.contains("summary", "Count float by provider").click();
    const counts = { airtel: 79000, tnm: 31000, bank: 0, other: 0 };
    Object.entries(counts).forEach(([key, value]) =>
      cy.get('[name="wallet_' + key + '"]').type(String(value)),
    );
    cy.get('[data-wallet-difference="airtel"]').should("contain", "K 1,000 short");
    cy.get('[data-wallet-difference="tnm"]').should("contain", "K 1,000 over");
    cy.get("#mm-float-diff").should("have.text", "Balanced");
    cy.contains("button", "Complete reconciliation").click();
    cy.contains(".mm-entry", "Difference recorded").within(() => {
      cy.contains("dt", "Airtel Money").next().should("contain", "Difference K -1,000");
      cy.contains("dt", "TNM Mpamba").next().should("contain", "Difference K 1,000");
    });
  });

  it("keeps money controls and mobile navigation inside the viewport", () => {
    [320, 360, 390, 430, 1366].forEach((width) => {
      cy.viewport(width, 850);
      [
        home,
        record,
        "/mobile-money/credits/",
        "/mobile-money/commissions/",
        "/mobile-money/settlements/",
        close,
        "/mobile-money/setup/",
      ].forEach((path) => {
        cy.visit(path);
        cy.get("[data-mm-page]").should("be.visible");
        cy.assertNoHorizontalOverflow();
      });
      if (width < 600) {
        cy.get('[data-cy="mobile-nav-sell"]').should("be.visible").click();
        cy.location("pathname").should("eq", record);
        cy.get("#mm-amount").should("have.attr", "inputmode", "decimal");
      }
    });
  });
});
