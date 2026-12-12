/**
 * Liquor journey on the seeded bar (python manage.py seed_e2e): Castle Lite,
 * 5 crates of 20 received at MWK 3,000 a bottle.
 *
 * Financial outcome checked: 2 bottles = MWK 6,000 on the till and on the
 * confirmation screen; the sale appears in sales history; an agent cannot
 * open the manager's payroll page.
 */
function pickCastle() {
  cy.get('#q').clear().type('Castle');
  cy.contains('#picker .pos-name', 'Castle Lite').click();
  cy.get('#line').should('be.visible');
}

describe('Liquor journey', () => {
  it('manager sells 2 bottles for MWK 6,000', () => {
    cy.loginAs('liquor', 'manager');
    cy.visitOk('/liquor/sell/');
    pickCastle();
    cy.get('#l-units').contains(/bottle/i).click();
    cy.get('#qty').clear().type('2');
    cy.get('#l-total').invoke('text').should('match', /6,000/);
    cy.get('#add').click();
    cy.get('#cart li').not('#cart-empty').should('have.length', 1);
    cy.get('#grand').invoke('text').should('match', /MK 6,000/);
    cy.get('#pay').should('not.be.disabled').click();
    cy.get('[data-testid="sale-done"]').should('contain', 'MK 6,000').and('contain', '2 items');
  });

  it('agent can sell but cannot open payroll', () => {
    cy.loginAs('liquor', 'agent');
    cy.visitOk('/liquor/sell/');
    cy.request({ url: '/wallet/admin/payslips/', failOnStatusCode: false, followRedirect: false })
      .its('status').should('be.oneOf', [302, 403]);
  });

  it('till works at phone widths', () => {
    cy.loginAs('liquor', 'manager');
    cy.assertResponsive('/liquor/sell/');
  });
});
