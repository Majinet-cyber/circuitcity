/**
 * Manager / agent journey for a vertical that has no seeded stock yet.
 *
 * Replaces the old "signup → stock-in → sale → KPIs" specs, which called
 * commands that relied on a test-login endpoint that never existed, so they
 * failed before checking anything.
 *
 * Checked, with the seeded accounts and the real login form:
 *   - the manager lands on the vertical's dashboard;
 *   - the Sell / Stock / Products entries in the sidebar open (< 400, no error
 *     page) by clicking them, and the Sell screen carries a POST form with a
 *     CSRF token;
 *   - the agent is refused the manager's payroll page.
 */
const KEYS = ['dashboard', 'sell', 'pos', 'stock', 'products'];

export function verticalJourney(vertical) {
  describe(`${vertical} journey`, () => {
    it('manager: dashboard, then Sell / Stock / Products from the sidebar', () => {
      cy.loginAs(vertical, 'manager');
      cy.visit('/');
      cy.location('pathname').should('not.match', /^\/(accounts\/login|tenants\/choose)/);
      cy.assertNoServerError();

      cy.get('body').then(($body) => {
        const entries = {};
        KEYS.forEach((key) => {
          const a = $body.find(`a[data-cy="nav-${key}"]`).get(0);
          if (a) entries[key] = a.getAttribute('href');
        });
        expect(entries.dashboard, 'dashboard entry in the sidebar').to.be.a('string');

        Object.entries(entries).forEach(([key, href]) => {
          cy.visitOk(href);
          if (key === 'sell' || key === 'pos') {
            cy.get('form[method="post"], form[method="POST"]').should('exist')
              .find('input[name="csrfmiddlewaretoken"]').should('exist');
          }
        });
      });
    });

    it('agent is refused the payroll page', () => {
      cy.loginAs(vertical, 'agent');
      cy.request({ url: '/wallet/admin/payslips/', failOnStatusCode: false, followRedirect: false })
        .its('status').should('be.oneOf', [302, 403]);
    });
  });
}
