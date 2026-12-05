/**
 * E2E tests for Welding Quotation Creation Flow (Feb 2026)
 * 
 * CRITICAL FIX: End-to-end testing of "Add Material" and "Add Labour" buttons
 * 
 * ROOT CAUSE OF BUG:
 * - Modal trigger buttons missing type="button"
 * - Bootstrap.Modal race condition
 * - No error handling when modal fails to open
 * 
 * SOLUTION IMPLEMENTED:
 * - All modal buttons now have type="button"
 * - Bulletproof Bootstrap wait mechanism (10s timeout)
 * - Event delegation for robustness
 * - Comprehensive error logging
 * 
 * These tests verify:
 * - User can create a quotation
 * - "Add Material" button opens modal and adds item
 * - "Add Labour" button (via "Add Cost") opens modal and adds cost
 * - Totals are calculated correctly
 * - No page refresh or blink behavior
 */

describe('Welding Quotation Creation Flow', () => {
  beforeEach(() => {
    // Seeded welding shop (python manage.py seed_e2e) with two materials:
    // ROD_6013 "Welding Rod 6013" MWK 5,000/kg and STEEL_10MM "Steel Bar 10mm" MWK 3,000/m;
    // the business slug is e2e-welding.
    cy.loginAs('welding', 'manager');
  });

  it('should create quotation and add materials via modal', () => {
    // Navigate to welding quotes page
    cy.visitOk('/verticals/welding/quotes/');
    cy.location('pathname').should('eq', '/verticals/welding/quotes/');
    
    // Click "Create Quote" button
    cy.contains('Create Quote').click();
    
    // Fill out quote creation form
    cy.get('[name="customer_name"]').type('John Doe E2E Test');
    cy.get('[name="customer_phone"]').type('+265991234567');
    cy.get('[name="customer_email"]').type('john@example.com');
    
    // Submit form
    cy.contains('Create Quote & Add Materials').click();
    
    // Should redirect to quote detail page
    cy.url().should('include', '/verticals/welding/quotes/');
    cy.location('pathname').should('match', /\/verticals\/welding\/quotes\/\d+\/$/);
    // The customer's name is shown in the editable customer form on the detail page.
    cy.get('input[name="customer_name"]').should('have.value', 'John Doe E2E Test');
    
    // ========================================================================
    // CRITICAL TEST: Add Material Button Opens Modal
    // ========================================================================
    cy.log('Testing Add Material button...');
    
    // Find and click "Add Material" button
    cy.get('[data-testid="welding-add-materials"]').first().click();
    
    // Verify modal opens (should be visible)
    cy.get('#materialPickerModal').should('be.visible');
    cy.contains('Pick Material').should('be.visible');
    
    // Search for material: only the matching card stays visible
    cy.get('#materialSearch').type('Welding Rod');
    cy.get('#materialGrid .material-item:visible').should('have.length', 1);

    // Pick it: the quantity modal opens with the catalogue price filled in
    cy.contains('#materialGrid .pick-material-card', 'Welding Rod 6013').click();
    cy.get('#materialQtyModal').should('be.visible');
    cy.get('#materialQtySummary').should('contain', 'Welding Rod 6013');
    cy.get('#mqPrice').should('have.value', '5000');
    cy.get('#mqQty').clear().type('4');
    cy.get('#mqSubmitBtn').click();

    // The page reloads with the line: 4 x MWK 5,000 = MWK 20,000
    cy.get('#summaryMaterials', { timeout: 20000 }).should('contain', 'MWK 20,000');
    cy.contains('td', 'Welding Rod 6013').should('be.visible');

    cy.log('✓ Add Material button works - modal opened successfully');
  });
  
  it('should add material item via API and verify total calculation', () => {
    // Create quote first
    cy.djangoRunCommand(
      'shell',
      `
      from inventory.models_welding import WeldingQuote
      from tenants.models import Business
      
      business = Business.objects.get(slug='e2e-welding')
      quote = WeldingQuote.objects.create(
        business=business,
        customer_name='API Test Customer',
        status='draft'
      )
      print(quote.id)
      `
    ).then((output) => {
      const quoteId = output.trim().split('\n').pop();
      
      // Visit quote detail page
      cy.visit(`/verticals/welding/quotes/${quoteId}/`);
      
      // Add material through the same endpoint the modal uses (form post with the CSRF cookie).
      cy.djangoRunCommand('shell', `
        from inventory.models_welding import WeldingMaterial
        print(WeldingMaterial.objects.get(business__slug='e2e-welding', code='ROD_6013').id)
      `).then((out) => {
        const materialId = out.trim().split('\n').pop();
        cy.getCookie('cc_csrftoken') // CSRF_COOKIE_NAME in cc/settings.py.then((csrf) => {
          cy.request({
            method: 'POST',
            url: `/verticals/welding/quotes/${quoteId}/add-line-item/`,
            form: true,
            body: { material_id: materialId, quantity: 10, unit_price: 5000 },
            headers: { 'X-CSRFToken': csrf && csrf.value, Referer: `${Cypress.config('baseUrl')}/verticals/welding/quotes/${quoteId}/` },
          }).then((response) => {
            expect(response.status).to.eq(200);
            expect(response.body.success).to.be.true;
            expect(response.body.line_item.material_name).to.include('Welding Rod');
          });
        });
      });

      // Reload page to see changes
      cy.reload();
      
      // Verify material appears in table
      cy.contains('Welding Rod 6013').should('be.visible');
      // Verify materials total: 10 * 5,000
      cy.contains('Materials Subtotal').parents('tr').should('contain', 'MWK 50,000');
      cy.get('#summaryMaterials').should('contain', 'MWK 50,000');
    });
  });
  
  it('should add labour cost via "Add Cost" modal', () => {
    // Create quote first
    cy.djangoRunCommand(
      'shell',
      `
      from inventory.models_welding import WeldingQuote
      from tenants.models import Business
      
      business = Business.objects.get(slug='e2e-welding')
      quote = WeldingQuote.objects.create(
        business=business,
        customer_name='Labour Test Customer',
        status='draft'
      )
      print(quote.id)
      `
    ).then((output) => {
      const quoteId = output.trim().split('\n').pop();
      
      // Visit quote detail page
      cy.visit(`/verticals/welding/quotes/${quoteId}/`);
      
      // ========================================================================
      // CRITICAL TEST: Add Cost Button Opens Modal
      // ========================================================================
      cy.log('Testing Add Cost button...');
      
      // Find and click "Add Cost" button
      cy.get('[data-testid="welding-add-cost"]').first().click();
      
      // Verify modal opens
      cy.get('#costPickerModal').should('be.visible');
      cy.contains('Add Cost').should('be.visible');
      
      // Fill form
      cy.get('#costForm [name="cost_type"]').select('labour');
      cy.get('#costForm [name="description"]').type('Welding work - E2E test');
      cy.get('#costForm [name="amount"]').type('25000');
      
      // Submit form
      cy.get('[data-testid="welding-save-cost"]').click();
      
      // Modal should close and page should reload
      cy.get('#costPickerModal', { timeout: 10000 }).should('not.be.visible');
      
      // Verify the cost reaches the summary
      cy.get('#summaryLabour').should('contain', 'MWK 25,000');
      cy.get('#summaryGrandTotal').should('contain', 'MWK 25,000');
      
      cy.log('✓ Add Cost button works - labour added successfully');
    });
  });
  
  it('should calculate grand total correctly with materials and labour', () => {
    // Create quote with materials and labour
    cy.djangoRunCommand(
      'shell',
      `
      from inventory.models_welding import WeldingQuote, WeldingQuoteLineItem, WeldingQuoteCost, WeldingMaterial
      from tenants.models import Business
      from decimal import Decimal
      
      business = Business.objects.get(slug='e2e-welding')
      
      # Create quote
      quote = WeldingQuote.objects.create(
        business=business,
        customer_name='Total Calc Test',
        status='draft'
      )
      
      # Get materials
      rod = WeldingMaterial.objects.filter(business=business, code='ROD_6013').first()
      steel = WeldingMaterial.objects.filter(business=business, code='STEEL_10MM').first()
      
      # Add materials
      WeldingQuoteLineItem.objects.create(
        quote=quote,
        material=rod,
        material_name=rod.name,
        material_unit=rod.unit,
        quantity=Decimal('10'),
        unit_price=Decimal('5000')
      )
      
      WeldingQuoteLineItem.objects.create(
        quote=quote,
        material=steel,
        material_name=steel.name,
        material_unit=steel.unit,
        quantity=Decimal('20'),
        unit_price=Decimal('3000')
      )
      
      # Add labour
      WeldingQuoteCost.objects.create(
        quote=quote,
        cost_type='labour',
        description='Welding work',
        amount=Decimal('25000')
      )
      
      print(quote.id)
      `
    ).then((output) => {
      const quoteId = output.trim().split('\n').pop();
      
      // Visit quote detail page
      cy.visit(`/verticals/welding/quotes/${quoteId}/`);
      
      // Verify materials total: (10 * 5000) + (20 * 3000) = 110,000
      cy.get('#summaryMaterials').should('contain', 'MWK 110,000');
      
      // Verify labour total: 25,000
      cy.get('#summaryLabour').should('contain', 'MWK 25,000');
      
      // Verify grand total: 110,000 + 25,000 = 135,000
      cy.get('#summaryGrandTotal').should('contain', 'MWK 135,000');
      
      cy.log('✓ Grand total calculated correctly');
    });
  });
  
  it('should NOT show "Add Material" or "Add Cost" buttons for non-draft quotes', () => {
    // Create accepted quote
    cy.djangoRunCommand(
      'shell',
      `
      from inventory.models_welding import WeldingQuote, WeldingQuoteStatus
      from tenants.models import Business
      
      business = Business.objects.get(slug='e2e-welding')
      quote = WeldingQuote.objects.create(
        business=business,
        customer_name='Locked Quote Test',
        status=WeldingQuoteStatus.ACCEPTED
      )
      print(quote.id)
      `
    ).then((output) => {
      const quoteId = output.trim().split('\n').pop();
      
      // Visit quote detail page
      cy.visit(`/verticals/welding/quotes/${quoteId}/`);
      
      // Verify quote is locked
      cy.contains('Locked').should('be.visible');
      
      // Verify "Add Material" button does NOT exist
      cy.get('[data-testid="welding-add-materials"]').should('not.exist');
      
      // Verify "Add Cost" button does NOT exist
      cy.get('[data-testid="welding-add-cost"]').should('not.exist');
      
      cy.log('✓ Locked quotes correctly hide edit buttons');
    });
  });
  
  it('should NOT cause page refresh when clicking modal buttons (no blink)', () => {
    // Create quote
    cy.djangoRunCommand(
      'shell',
      `
      from inventory.models_welding import WeldingQuote
      from tenants.models import Business
      
      business = Business.objects.get(slug='e2e-welding')
      quote = WeldingQuote.objects.create(
        business=business,
        customer_name='No Blink Test',
        status='draft'
      )
      print(quote.id)
      `
    ).then((output) => {
      const quoteId = output.trim().split('\n').pop();
      
      // Visit quote detail page
      cy.visit(`/verticals/welding/quotes/${quoteId}/`);
      
      // Mark this window; a reload or navigation would replace it and lose the mark.
      // (window.location.reload cannot be stubbed in Chrome.)
      cy.window().then((win) => { win.__noReloadMarker = true; });
      
      // Click "Add Material" button
      cy.get('[data-testid="welding-add-materials"]').first().click();
      
      // Wait a moment
      cy.wait(500);
      
      // Verify page did NOT reload (the spy was not called)
      cy.window().its('__noReloadMarker').should('eq', true);
      
      // Verify modal opened instead
      cy.get('#materialPickerModal').should('be.visible');
      
      // Close modal
      cy.get('#materialPickerModal .btn-close').click();
      
      // Test "Add Cost" button
      cy.get('[data-testid="welding-add-cost"]').first().click();
      
      // Wait a moment
      cy.wait(500);
      
      // Verify page still did NOT reload
      cy.window().its('__noReloadMarker').should('eq', true);
      
      // Verify modal opened
      cy.get('#costPickerModal').should('be.visible');
      
      cy.log('✓ No page refresh - buttons work correctly');
    });
  });
});


















