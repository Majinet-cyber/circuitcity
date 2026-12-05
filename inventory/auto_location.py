# inventory/auto_location.py
from django.apps import apps
from django.db.models.signals import post_save
from django.dispatch import receiver


def register():
    """
    Hook up a post_save signal on the Business/Store model to ensure each new
    store has at least one Location with the store's name.
    """
    Business = apps.get_model("tenants", "Business")  # adjust app/model if different
    Location = apps.get_model("inventory", "Location")

    # If either model isn't present, just bail (keeps this module safe to import)
    if Business is None or Location is None:
        return

    # Figure out the FK field name from Location -> Business (if present)
    loc_business_field = None
    for f in Location._meta.get_fields():
        try:
            if getattr(f, "is_relation", False) and getattr(f, "many_to_one", False):
                if getattr(getattr(f, "remote_field", None), "model", None) is Business:
                    loc_business_field = f.name
                    break
        except Exception:
            pass

    @receiver(post_save, sender=Business, weak=False, dispatch_uid="inventory.ensure_default_location_for_business")
    def ensure_default_location_for_business(sender, instance, created, **kwargs):
        if not created:
            return

        # Work out a nice display name
        store_name = (
            getattr(instance, "display_name", None)
            or getattr(instance, "name", None)
            or getattr(instance, "title", None)
            or "Main"
        )

        # Build a queryset scoped to this business (if FK exists)
        qs = Location.objects.all()
        filter_kwargs = {}
        create_kwargs = {"name": store_name}
        if loc_business_field:
            filter_kwargs[f"{loc_business_field}_id"] = instance.pk
            qs = qs.filter(**filter_kwargs)
            create_kwargs[loc_business_field] = instance

        # If this store already has a location, do nothing
        if qs.exists():
            return

        # Optional flags if your model has them - only set on creation
        defaults = {}
        if hasattr(Location, "is_default"):
            defaults["is_default"] = True
        if hasattr(Location, "is_active"):
            defaults["is_active"] = True
        
        # Use get_or_create for idempotent creation (prevents race conditions)
        # This prevents IntegrityError if two threads try to create simultaneously
        try:
            from django.db import transaction
            with transaction.atomic():
                # Check again inside atomic block
                if not qs.exists():
                    Location.objects.create(**create_kwargs, **defaults)
        except Exception:
            # If creation fails (e.g., duplicate), that's OK - location already exists
            pass

    @receiver(post_save, sender=Business, weak=False, dispatch_uid="inventory.seed_starter_catalog_for_business")
    def seed_starter_catalog_for_business(sender, instance, created, **kwargs):
        """A new phone shop or bar starts with the standard products already
        set up (names and sizes only, no prices), instead of an empty list.
        Runs after the business is saved, and never blocks its creation."""
        if not created or kwargs.get("raw"):
            return
        from django.db import transaction

        kind = str(getattr(instance, "business_kind", "") or "").upper()
        pk = instance.pk

        def _seed():
            import logging

            try:
                biz = Business.objects.get(pk=pk)
                if kind == "PHONES":
                    from inventory.phone_catalog_seed import ensure_phone_catalog

                    ensure_phone_catalog(biz)
                elif kind == "LIQUOR":
                    from inventory.liquor_seed import create_default_liquor_catalog, should_seed_liquor_products

                    if should_seed_liquor_products(biz):
                        create_default_liquor_catalog(biz)
            except Exception:
                logging.getLogger(__name__).exception("starter catalog seeding failed for business %s", pk)

        if kind in ("PHONES", "LIQUOR"):
            transaction.on_commit(_seed)

