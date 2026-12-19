/**
 * mixed_retail: login lands on the dashboard (manager and agent), every navigation
 * link answers without error, no horizontal overflow at phone widths, logout
 * takes effect without a refresh. Data: python manage.py seed_e2e.
 */
import { verticalSmoke } from '../../support/verticalSmoke';

verticalSmoke('mixed_retail');
