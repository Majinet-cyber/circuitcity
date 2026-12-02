/**
 * Clothing journey: normal selling without a barcode (search by size/colour)
 * and scan selling (typed barcode, same path), discount, split payment and
 * stock checks.
 */
const stockIn = (label) => cy.contains('#results button', label).find('small').invoke('text')
  .then((t) => parseInt(t, 10));

describe('Clothing journey', () => {
  beforeEach(() => cy.loginAs('clothing', 'manager'));

  it('sells a size/colour by search and a belt by barcode with a discount', () => {
    cy.visitOk('/verticals/clothing/sell/');
    cy.get('[data-testid=search-input]').type('t-shirt m black');
    stockIn('Plain T-shirt (M / Black)').then((tees) => {
      cy.contains('#results button', 'Plain T-shirt (M / Black)').click();
      cy.get('[data-testid=scan-input]').type('E2EBELT001{enter}');
      cy.get('[data-testid=cart-line]').should('have.length', 2);
      cy.get('[data-testid=cart-line]').contains('Leather belt').parents('[data-testid=cart-line]')
        .find('input[id^=p]').type('8000').blur();
      cy.get('[data-testid=cart-total]').should('have.text', 'MK 15,000'); // 7,000 + 8,000
      cy.contains('#discount-note', 'MK 1,000 discount');
      cy.get('label:has(#split) span').click();
      cy.get('#pc').type('10000');
      cy.get('#pa').type('5000');
      cy.get('[data-testid=record-sale]').click();
      cy.contains('.em-alert', 'Sale recorded: MWK 15,000').should('be.visible');
      cy.get('[data-testid=search-input]').type('t-shirt m black');
      stockIn('Plain T-shirt (M / Black)').should('eq', tees - 1);
    });
  });

  it('unknown barcode is reported, not sold', () => {
    cy.visitOk('/verticals/clothing/sell/');
    cy.get('[data-testid=scan-input]').type('NOT-A-CODE{enter}');
    cy.get('#sell-error').should('contain', 'No product');
    cy.get('[data-testid=cart-line]').should('have.length', 0);
  });

  it('till works at phone widths', () => cy.assertResponsive('/verticals/clothing/sell/'));
});
