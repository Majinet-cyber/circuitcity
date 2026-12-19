/** Financial values must not be clipped on small merchant screens. */
describe('Dashboard money and livestock preset readability', () => {
  it('welding KPIs keep full signed money amounts at every phone width', () => {
    cy.loginAs('welding', 'manager');
    cy.visit('/verticals/welding/dashboard/');
    cy.get('[data-testid="welding-dashboard-kpis"] .kpi-money').should('have.length', 4);
    // Stress the layout only in the test DOM, never by writing financial records.
    const examples = ['20,123,456', '0', '-20,123,456', '260,123,456,789'];
    cy.get('.kpi-money .money-amount').each(($el, index) => {
      expect($el.text().trim()).not.to.equal('');
      $el.text(examples[index]);
    });
    [320, 360, 390, 414, 768, 1440].forEach(width => {
      cy.viewport(width, 900);
      cy.get('.kpi-money').each(($el, index) => {
        const el = $el[0];
        const digits = el.querySelector('.money-amount');
        expect(digits.textContent).to.equal(examples[index]);
        expect(getComputedStyle(el).textOverflow).not.to.equal('ellipsis');
        expect(getComputedStyle(el).whiteSpace).to.equal('normal');
        expect(digits.scrollWidth).to.be.lte(digits.clientWidth + 1);
        expect(el.scrollWidth).to.be.lte(el.clientWidth + 1);
      });
    });
  });
  it('farm presets display registered SVG animals, separate titles and hints, and still prefill', () => {
    cy.loginAs('farm', 'manager');
    cy.visit('/verticals/farm/livestock/create/');
    [320, 360, 390, 414, 768, 1440].forEach(width => {
      cy.viewport(width, 900);
      cy.get('#presets-pigs .preset-card').each(($el) => {
        const el = $el[0];
        const label = el.querySelector('.label').getBoundingClientRect();
        const hint = el.querySelector('.hint').getBoundingClientRect();
        expect(label.bottom).to.be.lte(hint.top + 1);
        expect(el.scrollWidth).to.be.lte(el.clientWidth + 1);
        expect(el.querySelector('img').getAttribute('src')).to.include('fluent-emoji/');
      });
    });
    cy.viewport(390, 844);
    cy.get('[data-testid="preset-piglets"]').click().should('have.attr', 'aria-pressed', 'true');
    cy.get('#name').should('have.value', 'Piglets Batch');
    cy.get('[data-testid="preset-weaners"]').click();
    cy.get('[data-testid="preset-piglets"]').should('have.attr', 'aria-pressed', 'false');
    cy.get('[data-testid="preset-weaners"]').should('have.attr', 'aria-pressed', 'true');
    cy.get('[data-testid="tab-chickens"]').click();
    cy.get('[data-testid="preset-chicks"] img').should('have.attr', 'src').and('include', 'hatching_chick');
  });
});
