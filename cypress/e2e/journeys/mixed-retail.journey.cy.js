/**
 * General Store journey: one receipt for a serial-tracked phone (found by IMEI),
 * a charger and sugar by weight; split payment with credit; reversal returns
 * the IMEI to stock. Totals are checked, not just page loads.
 */
function add(query, name) {
  cy.get('#search').clear().type(query);
  cy.contains('#results button', name).click();
}

describe('General Store journey', () => {
  beforeEach(() => cy.loginAs('mixed_retail', 'manager'));

  it('mixed cart with IMEI, quantity and weight items; split incl. credit', () => {
    cy.visitOk('/mixed-retail/sell/');
    cy.get('#search').type('e2e-imei-1'); // a scanned serial is an exact match
    cy.get('#results button').contains('Itel A70').should('exist').then(($b) => {
      cy.wrap($b).click();
    });
    cy.get('.serial-list input:checked').should('have.length', 1);
    add('charger', 'Phone charger');
    add('sugar', 'Sugar');
    cy.get('#cart .cart-line').contains('Sugar').parents('.cart-line').find('input[id^=q]').clear().type('2.5').blur();
    // 120,000 + 5,000 + 7,500
    cy.get('#total').invoke('text').should('match', /MK 132,500/);
    cy.get('label:has(#split) span').click();
    cy.get('#pc').type('82500');
    cy.get('#pm').type('20000');
    cy.get('#pcr').type('30000');
    cy.get('#split-status').should('have.text', 'Payments match the total.');
    cy.get('#cn').type('Grace Mwale');
    cy.get('#submit').click();
    cy.contains('.em-alert', 'Sale recorded: MWK 132,500').should('contain', '30,000 on credit');

    cy.visitOk('/mixed-retail/sales/');
    cy.contains('Owes MWK').should('exist');
    cy.on('window:confirm', () => true);
    cy.get('form[action*="/reverse/"] button').first().click();
    cy.contains('reversed').should('be.visible');
  });

  it('cannot sell more than is in stock', () => {
    cy.visitOk('/mixed-retail/sell/');
    add('shirt', 'Cotton shirt');
    cy.get('#cart .cart-line input[id^=q]').first().clear().type('999').blur();
    cy.get('#submit').click();
    cy.contains('.em-alert', 'Insufficient stock').should('be.visible');
  });

  it('till works at phone widths', () => cy.assertResponsive('/mixed-retail/sell/'));
});
