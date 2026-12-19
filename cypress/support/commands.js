/**
 * Emajinet Cypress commands.
 *
 * Accounts come from `python manage.py seed_e2e` (cypress/fixtures/e2e-users.json).
 * Login goes through the real login form (cached per account with cy.session).
 * No arbitrary waits: every step waits on a page condition.
 */

const MOBILE_WIDTHS = [320, 360, 390, 414];

function account(vertical, role) {
  return cy.fixture('e2e-users.json').then((data) => {
    const row = data.verticals[vertical];
    if (!row) throw new Error(`No seeded account for vertical "${vertical}". Run: python manage.py seed_e2e`);
    return { email: row[role === 'agent' ? 'agent' : 'manager'], password: data.password, row };
  });
}

/** Log in through the login form; lands on the authorised dashboard. */
Cypress.Commands.add('loginAs', (vertical = 'phones', role = 'manager') => {
  account(vertical, role).then(({ email, password }) => {
    cy.session([vertical, role], () => {
      cy.visit('/accounts/login/');
      cy.get('[data-cy="login-email"]').clear().type(email);
      cy.get('input[name="password"]').clear().type(password, { log: false });
      cy.get('[data-cy="login-submit"]').click();
      cy.location('pathname').should('not.include', '/accounts/login');
    }, {
      validate() {
        cy.request({ url: '/accounts/login/', followRedirect: false }).its('status').should('eq', 302);
      },
    });
  });
});

/** Visit a page and fail on any 4xx/5xx or Django error page. */
Cypress.Commands.add('visitOk', (url) => {
  cy.request({ url, failOnStatusCode: false }).then((resp) => {
    expect(resp.status, `${url} status`).to.be.lessThan(400);
  });
  cy.visit(url);
  cy.assertNoServerError();
});

Cypress.Commands.add('assertNoServerError', () => {
  const patterns = ['Server Error (500)', 'Traceback (most recent call last)', 'TemplateDoesNotExist',
    'OperationalError', 'IntegrityError', 'ProgrammingError'];
  cy.get('body').invoke('text').then((text) => {
    patterns.forEach((p) => expect(text, `page shows "${p}"`).not.to.include(p));
  });
});

/** No unintended horizontal page scroll at the current viewport. */
Cypress.Commands.add('assertNoHorizontalOverflow', () => {
  cy.document().then((doc) => {
    const overflow = doc.documentElement.scrollWidth - doc.documentElement.clientWidth;
    expect(overflow, `horizontal overflow at ${doc.documentElement.clientWidth}px`).to.be.at.most(0);
  });
});

/** Check a page at every phone width plus desktop. */
Cypress.Commands.add('assertResponsive', (url) => {
  [...MOBILE_WIDTHS, 1440].forEach((w) => {
    cy.viewport(w, 900);
    cy.visit(url);
    cy.assertNoServerError();
    cy.assertNoHorizontalOverflow();
  });
});

/** Every same-site link in the app navigation answers below 400. */
Cypress.Commands.add('assertNavigationLinksWork', () => {
  cy.get('body').then(($body) => {
    const hrefs = new Set();
    $body.find('nav a[href^="/"], aside a[href^="/"], [data-testid^="sidebar"] a[href^="/"], a[data-testid^="sidebar-"]')
      .each((_, a) => {
        const href = a.getAttribute('href');
        if (href && !href.startsWith('/accounts/logout') && !href.includes('logout') && !href.startsWith('/static/')) {
          hrefs.add(href.split('#')[0]);
        }
      });
    expect(hrefs.size, 'navigation links found').to.be.greaterThan(0);
    [...hrefs].forEach((href) => {
      cy.request({ url: href, failOnStatusCode: false }).then((resp) => {
        expect(resp.status, `${href}`).to.be.lessThan(400);
        expect(resp.body || '', `${href} body`).not.to.include('Traceback (most recent call last)');
      });
    });
  });
});

/** A Chart.js chart on the page has been created and has at least one data point. */
Cypress.Commands.add('assertChartRendered', (selector = 'canvas') => {
  cy.get(selector).should('exist').first().then(($c) => {
    cy.window().then((win) => {
      const Chart = win.Chart;
      expect(Chart, 'Chart.js loaded').to.exist;
      const chart = Chart.getChart($c[0]);
      expect(chart, 'chart instance').to.exist;
      const points = chart.data.datasets.reduce((n, d) => n + (d.data || []).length, 0);
      expect(points, 'chart data points').to.be.greaterThan(0);
    });
  });
});

/** Seeded business id / slug for a vertical. */
Cypress.Commands.add('seeded', (vertical) => account(vertical, 'manager').then(({ row }) => row));

/** Run Python in `manage.py shell` on the (local) test database; yields stdout. */
Cypress.Commands.add('djangoRunCommand', (command, code) => {
  if (command !== 'shell') throw new Error(`djangoRunCommand supports "shell" only, got "${command}"`);
  return cy.task('djangoShell', code, { log: false });
});
