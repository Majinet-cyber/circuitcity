/**
 * hardware: manager reaches the dashboard and the Sell / Stock / Products screens from
 * the sidebar (Sell is a CSRF-protected form); the agent is refused payroll.
 * See cypress/support/verticalJourney.js.
 */
import { verticalJourney } from '../../support/verticalJourney';

verticalJourney('hardware');
