/**
 * Shared smoke check for one business vertical (replaces the old per-vertical
 * "click every sidebar item" specs, which relied on a test-login endpoint that
 * does not exist, forced clicks and only logged missing pages).
 *
 * For manager and agent:
 *   - log in through the real form and land on an authorised page (dashboard-first);
 *   - every navigation link answers < 400 without a traceback;
 *   - the landing page has no horizontal overflow at 320/360/390/414/1440 px;
 *   - logging out returns to the public site without a manual refresh.
 */
export function verticalSmoke(vertical) {
  describe(`${vertical} smoke`, () => {
    ['manager', 'agent'].forEach((role) => {
      it(`${role}: lands on dashboard, every nav link works, no overflow`, () => {
        cy.loginAs(vertical, role);
        cy.visit('/');
        cy.location('pathname').should('not.match', /^\/(accounts\/login|tenants\/choose)/);
        cy.assertNoServerError();
        cy.assertNavigationLinksWork();
        cy.location('pathname').then((landing) => cy.assertResponsive(landing));
      });
    });

    it('logout takes effect immediately (no refresh)', () => {
      cy.loginAs(vertical, 'manager');
      cy.visit('/');
      // Submit the app's own logout form (same as the avatar / sidebar button).
      cy.get('form#logout-form, form[action*="logout"]').first().then(($form) => {
        $form[0].submit();
      });
      cy.location('pathname').should('not.match', /dashboard/);
      cy.request({ url: '/accounts/login/', followRedirect: false }).its('status').should('eq', 200);
    });
  });
}
