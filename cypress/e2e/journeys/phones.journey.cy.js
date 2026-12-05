/**
 * Phones journey on the seeded shop (python manage.py seed_e2e): three Tecno
 * Spark 20 handsets (IMEI 350000000000001..3), cost MWK 150,000, price MWK 200,000.
 *
 * Financial outcome checked: scanning one IMEI puts MWK 200,000 on the till,
 * the confirmation shows the amount, and the same IMEI cannot be sold twice.
 */
const IMEI = '350000000000001';

describe('Phones journey', () => {
  it('manager scans an IMEI and sells it for MWK 200,000; it cannot be sold again', () => {
    cy.loginAs('phones', 'manager');
    cy.visitOk('/inventory/phones/sell/');
    cy.get('#imei').type(IMEI);
    cy.get('#scan-msg').should('contain', 'Added');
    cy.get('#cart li').not('#cart-empty').should('have.length', 1);
    cy.get('#total').invoke('text').should('match', /MK 200,000/);
    cy.get('#pay').should('not.be.disabled').click();
    cy.get('[data-testid="sale-done"]').should('contain', 'MK 200,000');

    cy.get('#imei').type(IMEI);
    cy.get('#scan-msg').should('contain', 'not in stock');
    cy.get('#pay').should('be.disabled');
  });

  it('agent can open the till but not the manager pages', () => {
    cy.loginAs('phones', 'agent');
    cy.visitOk('/inventory/phones/sell/');
    ['/wallet/admin/payslips/', '/tenants/manager/agents/'].forEach((url) => {
      cy.request({ url, failOnStatusCode: false, followRedirect: false })
        .its('status').should('be.oneOf', [302, 403]);
    });
  });

  it('till works at phone widths', () => {
    cy.loginAs('phones', 'manager');
    cy.assertResponsive('/inventory/phones/sell/');
  });
});
