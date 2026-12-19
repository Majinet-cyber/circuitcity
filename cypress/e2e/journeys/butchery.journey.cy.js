/**
 * Butchery journey: grams at the till, split payment with credit, reversal.
 * Financial outcome checked: 750 g of beef at MWK 12,000/kg = MWK 9,000 and
 * stock falls by exactly 0.75 kg; a reversal puts it back.
 */
const stockOf = (text) => parseFloat((text.match(/\(([\d.,]+) kg\)/) || [])[1].replace(/,/g, ''));

function pickBeef(row = 0) {
  cy.get('#rows tr').eq(row).find('select[name=product_id] option').contains('Beef steak').then(($o) => {
    cy.get('#rows tr').eq(row).find('select[name=product_id]').select($o.val());
  });
}

describe('Butchery journey', () => {
  beforeEach(() => cy.loginAs('butchery', 'manager'));

  it('sells 750 g for MWK 9,000 and deducts exactly 0.75 kg', () => {
    cy.visitOk('/butchery/sell/');
    cy.get('#rows tr select[name=product_id] option').contains('Beef steak').invoke('text').then((before) => {
      const start = stockOf(before);
      pickBeef();
      cy.get('#rows tr').eq(0).find('input[name=quantity]').type('750');
      cy.get('#rows tr').eq(0).find('select[name=qty_unit]').select('g');
      cy.get('#total').should('have.text', 'MK 9,000');
      cy.get('#submit').click();
      cy.contains('.em-alert', 'Sale recorded: MWK 9,000').should('be.visible');
      cy.get('#rows tr select[name=product_id] option').contains('Beef steak').invoke('text').then((after) => {
        expect(stockOf(after)).to.be.closeTo(start - 0.75, 0.0005);
      });
    });
  });

  it('refuses a split that does not add up, accepts cash + Airtel + credit', () => {
    cy.visitOk('/butchery/sell/');
    pickBeef();
    cy.get('#rows tr').eq(0).find('input[name=quantity]').type('1');
    cy.get('label:has(#split) span').click();
    cy.get('#pc').type('5000');
    cy.get('#submit').click();
    cy.get('#sell-error').should('contain', 'must add up to MK 12,000');
    cy.get('#pa').type('3000');
    cy.get('#pcr').type('4000');
    cy.get('#split-status').should('have.text', 'Payments match the total.');
    cy.get('#submit').click();
    cy.get('#sell-error').should('contain', 'customer name');
    cy.get('#cn').type('Chikondi Phiri');
    cy.get('#submit').click();
    cy.contains('.em-alert', 'Sale recorded: MWK 12,000').should('be.visible');
  });

  it('manager reversal returns the stock', () => {
    cy.visitOk('/butchery/sell/');
    cy.get('#rows tr select[name=product_id] option').contains('Beef steak').invoke('text').then((before) => {
      const start = stockOf(before);
      pickBeef();
      cy.get('#rows tr').eq(0).find('input[name=quantity]').type('2');
      cy.get('#submit').click();
      cy.contains('.em-alert', 'Sale recorded').invoke('text').then((msg) => {
        const ref = msg.match(/Receipt (\w+)/)[1];
        cy.visitOk('/butchery/sales/');
        cy.on('window:confirm', () => true);
        cy.get(`form[action*="/sales/${ref}/reverse/"] button`).click();
        cy.contains(`Sale ${ref} reversed`).should('be.visible');
        cy.visitOk('/butchery/sell/');
        cy.get('#rows tr select[name=product_id] option').contains('Beef steak').invoke('text')
          .then((after) => expect(stockOf(after)).to.be.closeTo(start, 0.0005));
      });
    });
  });

  it('till works at phone widths', () => cy.assertResponsive('/butchery/sell/'));
});
