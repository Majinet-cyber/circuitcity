// cypress/e2e/smoke/period-filter.smoke.cy.js
/**
 * Period filter on the dashboards that use it (templates/partials/date_filter_unified.html):
 * phones and clothing. Seeded accounts from `python manage.py seed_e2e`.
 *
 * The previous version targeted an older filter (data-period-option,
 * data-period-month-toggle, data-month-form, data-filter-clear-all) that no
 * longer exists, and logged in through commands that were removed.
 */
const DASHBOARDS = [
  ['phones', '/inventory/verticals/phones/'],
  ['clothing', '/verticals/clothing/dashboard/'],
];

const openFilter = () => {
  cy.get('[data-filter-trigger]').should('be.visible').click();
  cy.get('[data-filter-panel]').should('have.class', 'open').and('be.visible');
};

DASHBOARDS.forEach(([vertical, path]) => {
  // Scroll targets to the middle of the viewport: the sticky header bar
  // would otherwise sit on top of anything scrolled to the very top.
  describe(`Period filter: ${vertical} dashboard`, { scrollBehavior: 'center' }, () => {
    beforeEach(() => {
      cy.loginAs(vertical, 'manager');
      cy.visitOk(path);
    });

    it('Filter button opens the panel with every period option', () => {
      cy.get('[data-filter-trigger]').should('contain.text', 'Filter');
      openFilter();
      ['all', 'month', 'mtd', 'last7', 'custom'].forEach((mode) => {
        cy.get(`[data-testid="date-filter-mode-${mode}"]`).should('be.visible');
      });
    });

    it('closes from the close button, the backdrop and Escape', () => {
      openFilter();
      cy.get('[data-filter-close]').click();
      cy.get('[data-filter-panel]').should('not.have.class', 'open');

      openFilter();
      cy.get('[data-filter-backdrop]').click({ force: true }); // the backdrop sits under the panel edge
      cy.get('[data-filter-panel]').should('not.have.class', 'open');

      openFilter();
      cy.get('body').type('{esc}');
      cy.get('[data-filter-panel]').should('not.have.class', 'open');
    });

    it('All time reloads the dashboard with period=all', () => {
      openFilter();
      cy.get('[data-testid="date-filter-mode-all"]').click();
      cy.location('search').should('include', 'period=all');
      cy.assertNoServerError();
    });

    it('Month shows the month picker and applies period=month', () => {
      openFilter();
      cy.get('[data-testid="date-filter-mode-month"]').click();
      cy.get('[data-form="month"]').should('be.visible');
      cy.get('#filterMonth').find('option').its('length').should('be.greaterThan', 0);
      cy.get('#filterMonth').select('1'); // the select is required; "Choose..." is empty
      cy.get('[data-form="month"] [data-testid="date-filter-apply"]').click();
      cy.location('search').should('include', 'period=month').and('include', 'month=');
      cy.assertNoServerError();
      // The chosen period survives a refresh.
      cy.reload();
      cy.location('search').should('include', 'period=month');
    });

    it('Reset returns to All time', () => {
      cy.visitOk(`${path}?range=last7`);
      openFilter();
      cy.get('[data-filter-reset]').click();
      cy.location('search').should('eq', '?period=all');
    });


    if (vertical === 'clothing') {
      [[1440, 900], [390, 900]].forEach(([width, height]) => {
        it(`More menu is fully visible and above dashboard cards at ${width}px`, () => {
          cy.viewport(width, height);
          cy.visitOk(path);
          cy.get('#verticalMoreDropdown').should('be.visible').click();
          cy.get('#verticalMoreDropdown').should('have.attr', 'aria-expanded', 'true');
          cy.get('.vertical-hero .dropdown-menu.show').should('be.visible');
          cy.get('.vertical-hero .dropdown-menu.show .dropdown-item')
            .should('have.length.greaterThan', 1)
            .each(($item) => {
              cy.wrap($item).should('be.visible').should(($link) => {
                const el = $link[0];
                const { x, y, width, height } = el.getBoundingClientRect();
                const hit = el.ownerDocument.elementFromPoint(x + width / 2, y + height / 2);
                expect(el.contains(hit), 'menu item not clipped or covered').to.equal(true);
              });
            });
          cy.get('#verticalMoreDropdown').click();
          cy.get('.vertical-hero .dropdown-menu').should('not.be.visible');
          cy.assertNoHorizontalOverflow();
        });
      });
    }

    it('works at phone width', () => {
      cy.viewport(375, 812);
      cy.visitOk(path);
      openFilter();
      cy.assertNoHorizontalOverflow();
    });
  });
});
