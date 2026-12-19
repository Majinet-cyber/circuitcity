/**
 * Emajinet Cypress support.
 *
 * Application exceptions are NOT suppressed: an uncaught JavaScript error in
 * the app fails the test (it used to be swallowed globally, hiding real bugs).
 * Data comes from `python manage.py seed_e2e` (local / CI test database only),
 * which writes cypress/fixtures/e2e-users.json.
 */
import './commands';
