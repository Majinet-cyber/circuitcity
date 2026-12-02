# inventory/services_liquor_stockin.py
"""
Category-aware stock-in adapters for Liquor products.
These adapters convert user-friendly inputs into standardized inventory transactions.

PART C: Backend architecture - one consistent save path with category-specific adapters.
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, Tuple
from django.db import transaction


def quantize_2dp(value: Decimal) -> Decimal:
    """Quantize decimal to 2 decimal places (standard for currency)."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class StockInAdapter:
    """Base adapter for category-specific stock-in calculations."""
    
    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert user inputs to standardized transaction format.
        
        Returns:
            {
                'quantity_units_added': int,      # sellable units to add
                'unit_cost': Decimal,              # cost per sellable unit
                'total_cost': Decimal,             # derived total
                'notes': str,                      # optional notes
                'metadata': dict,                  # category-specific metadata
            }
        """
        raise NotImplementedError("Subclasses must implement adapt()")


class BeerStockInAdapter(StockInAdapter):
    """
    Adapter for Beer stock-in (sold by bottle, purchased by crate).
    
    Inputs:
        - number_of_crates (required)
        - cost_per_crate (required)
        - loose_bottles (optional, default 0)
        - date_received, notes (optional)
    
    System computes:
        - total_bottles = crates * 20 + loose
        - total_cost = crates * cost_per_crate
        - cost_per_bottle = total_cost / total_bottles (quantize 2dp)
    """
    
    BOTTLES_PER_CRATE = 20
    
    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        number_of_crates = int(user_inputs.get('number_of_crates', 0))
        cost_per_crate = Decimal(str(user_inputs.get('cost_per_crate', 0)))
        loose_bottles = int(user_inputs.get('loose_bottles', 0))
        
        if number_of_crates < 0:
            raise ValueError("Number of crates cannot be negative")
        if cost_per_crate <= 0:
            raise ValueError("Cost per crate must be greater than 0")
        if loose_bottles < 0:
            raise ValueError("Loose bottles cannot be negative")
        
        # Calculate total bottles using the product's configured crate size
        # (injected by the caller as _bottles_per_crate); 20 is only the
        # fallback for products without a configured pack size.
        bottles_per_crate = int(user_inputs.get('_bottles_per_crate') or BeerStockInAdapter.BOTTLES_PER_CRATE)
        if bottles_per_crate <= 0:
            raise ValueError("Bottles per crate must be greater than 0")
        total_bottles = number_of_crates * bottles_per_crate + loose_bottles
        
        if total_bottles == 0:
            raise ValueError("Total bottles must be greater than 0")
        
        # Calculate total cost (only for crates, loose bottles cost is implicit)
        total_cost = cost_per_crate * Decimal(number_of_crates)
        
        # Calculate cost per bottle
        cost_per_bottle = quantize_2dp(total_cost / Decimal(total_bottles))
        
        return {
            'quantity_units_added': total_bottles,
            'unit_cost': cost_per_bottle,
            'total_cost': total_cost,
            'notes': user_inputs.get('notes', ''),
            'metadata': {
                'category': 'beer',
                'number_of_crates': number_of_crates,
                'loose_bottles': loose_bottles,
                'cost_per_crate': float(cost_per_crate),
            }
        }


class CiderStockInAdapter(StockInAdapter):
    """
    Adapter for Cider stock-in (sold by bottle, purchased by bottle or pack).

    Inputs (bottle mode):
        - quantity_bottles (required if no pack fields)
        - cost_per_bottle (required)

    Inputs (pack mode):
        - number_of_packs (required)
        - pack_size (e.g. 6, required for pack mode)
        - cost_per_pack (required)
        - selling_price_per_bottle (optional)

    System computes:
        - total_bottles = packs * pack_size
        - cost_per_bottle = cost_per_pack / pack_size
        - total_cost
        - packs equivalent remaining (for display)
    """

    DEFAULT_PACK_SIZE = 6

    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        # Detect pack vs bottle mode
        number_of_packs = user_inputs.get('number_of_packs')
        pack_size_raw = user_inputs.get('pack_size')

        if number_of_packs is not None and pack_size_raw is not None:
            # Pack mode
            number_of_packs = int(number_of_packs)
            pack_size = int(pack_size_raw)
            cost_per_pack = Decimal(str(user_inputs.get('cost_per_pack', 0)))

            if number_of_packs <= 0:
                raise ValueError("Number of packs must be greater than 0")
            if pack_size <= 0:
                raise ValueError("Pack size must be greater than 0")
            if cost_per_pack <= 0:
                raise ValueError("Cost per pack must be greater than 0")

            quantity_bottles = number_of_packs * pack_size
            cost_per_bottle = quantize_2dp(cost_per_pack / Decimal(pack_size))
            total_cost = cost_per_pack * Decimal(number_of_packs)

            return {
                'quantity_units_added': quantity_bottles,
                'unit_cost': cost_per_bottle,
                'total_cost': quantize_2dp(total_cost),
                'notes': user_inputs.get('notes', ''),
                'metadata': {
                    'category': 'cider',
                    'mode': 'pack',
                    'number_of_packs': number_of_packs,
                    'pack_size': pack_size,
                    'quantity_bottles': quantity_bottles,
                    'cost_per_pack': float(cost_per_pack),
                    'packs_equivalent': number_of_packs,
                }
            }
        else:
            # Bottle mode (backwards-compatible)
            quantity_bottles = int(user_inputs.get('quantity_bottles', 0))
            cost_per_bottle = Decimal(str(user_inputs.get('cost_per_bottle', 0)))

            if quantity_bottles <= 0:
                raise ValueError("Quantity must be greater than 0")
            if cost_per_bottle <= 0:
                raise ValueError("Cost per bottle must be greater than 0")

            total_cost = cost_per_bottle * Decimal(quantity_bottles)

            return {
                'quantity_units_added': quantity_bottles,
                'unit_cost': cost_per_bottle,
                'total_cost': quantize_2dp(total_cost),
                'notes': user_inputs.get('notes', ''),
                'metadata': {
                    'category': 'cider',
                    'mode': 'bottle',
                    'quantity_bottles': quantity_bottles,
                }
            }


class WineStockInAdapter(StockInAdapter):
    """
    Adapter for Wine stock-in (sold by glass and/or bottle, purchased by bottle).

    Inputs:
        - number_of_bottles (required)
        - cost_per_bottle (required)
        - glasses_per_bottle (optional, default 5 — configurable per product)
        - selling_price_per_bottle (optional)
        - selling_price_per_glass (optional)

    System computes:
        - total_glasses = bottles * glasses_per_bottle
        - cost_per_glass = cost_per_bottle / glasses_per_bottle
        - gross_profit_per_glass = selling_price_per_glass - cost_per_glass
        - margin_pct = gross_profit_per_glass / cost_per_glass * 100
        - revenue_per_bottle_by_glass = selling_price_per_glass * glasses_per_bottle
        - total_cost = bottles * cost_per_bottle

    Note: Stock is tracked in glasses (sellable unit) when has_glasses=True.
    """

    DEFAULT_GLASSES_PER_BOTTLE = 5

    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        number_of_bottles = int(user_inputs.get('number_of_bottles', 0))
        cost_per_bottle = Decimal(str(user_inputs.get('cost_per_bottle', 0)))
        glasses_per_bottle = int(
            user_inputs.get('glasses_per_bottle', WineStockInAdapter.DEFAULT_GLASSES_PER_BOTTLE)
        )

        if number_of_bottles <= 0:
            raise ValueError("Number of bottles must be greater than 0")
        if cost_per_bottle <= 0:
            raise ValueError("Cost per bottle must be greater than 0")
        if glasses_per_bottle <= 0:
            raise ValueError("Glasses per bottle must be greater than 0")

        total_glasses = number_of_bottles * glasses_per_bottle
        cost_per_glass = quantize_2dp(cost_per_bottle / Decimal(glasses_per_bottle))
        total_cost = cost_per_bottle * Decimal(number_of_bottles)

        metadata: Dict[str, Any] = {
            'category': 'wine',
            'number_of_bottles': number_of_bottles,
            'glasses_per_bottle': glasses_per_bottle,
            'total_glasses': total_glasses,
            'cost_per_bottle': float(cost_per_bottle),
            'cost_per_glass': float(cost_per_glass),
        }

        # Optional selling price per glass — calculate margin breakdown
        selling_price_per_glass = user_inputs.get('selling_price_per_glass')
        if selling_price_per_glass is not None:
            spg = Decimal(str(selling_price_per_glass))
            if spg > 0:
                gross_profit_per_glass = quantize_2dp(spg - cost_per_glass)
                margin_pct = (
                    quantize_2dp(gross_profit_per_glass / cost_per_glass * 100)
                    if cost_per_glass > 0
                    else Decimal('0.00')
                )
                revenue_per_bottle_by_glass = quantize_2dp(spg * Decimal(glasses_per_bottle))
                profit_per_bottle_by_glass = quantize_2dp(revenue_per_bottle_by_glass - cost_per_bottle)
                metadata['selling_price_per_glass'] = float(spg)
                metadata['gross_profit_per_glass'] = float(gross_profit_per_glass)
                metadata['glass_margin_pct'] = float(margin_pct)
                metadata['revenue_per_bottle_by_glass'] = float(revenue_per_bottle_by_glass)
                metadata['profit_per_bottle_by_glass'] = float(profit_per_bottle_by_glass)

        # Optional selling price per bottle
        selling_price_per_bottle = user_inputs.get('selling_price_per_bottle')
        if selling_price_per_bottle is not None:
            spb = Decimal(str(selling_price_per_bottle))
            if spb > 0:
                metadata['selling_price_per_bottle'] = float(spb)

        return {
            'quantity_units_added': total_glasses,
            'unit_cost': cost_per_glass,
            'total_cost': quantize_2dp(total_cost),
            'notes': user_inputs.get('notes', ''),
            'metadata': metadata,
        }


class SpiritsStockInAdapter(StockInAdapter):
    """
    Adapter for Spirits stock-in.

    Supports two modes:

    Bottle-first mode (preferred):
        - number_of_bottles (required)
        - cost_per_bottle (required)
        - shots_per_bottle (required, > 0)
        - price_per_shot (required, > 0)
        - reserved_barman_shots (optional per bottle total, default 0)

    System computes:
        - total_shots = bottles * shots_per_bottle
        - cost_per_shot = cost_per_bottle / shots_per_bottle
        - gross_profit_per_shot = price_per_shot - cost_per_shot
        - expected_revenue_per_bottle = shots_per_bottle * price_per_shot
        - sellable_shots = total_shots - reserved_barman_shots

    Legacy shot mode (backwards-compatible):
        - quantity_of_shots_added (required)
        - cost_per_shot (required)
        - reserved_barman_shots (optional, default 0)
    """

    SHOTS_PER_BOTTLE = 30

    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        # Bottle-first mode detection
        number_of_bottles = user_inputs.get('number_of_bottles')
        shots_per_bottle_input = user_inputs.get('shots_per_bottle')

        if number_of_bottles is not None and shots_per_bottle_input is not None:
            # Bottle-first mode
            number_of_bottles = int(number_of_bottles)
            shots_per_bottle = int(shots_per_bottle_input)
            cost_per_bottle = Decimal(str(user_inputs.get('cost_per_bottle', 0)))
            price_per_shot = Decimal(str(user_inputs.get('price_per_shot', 0)))
            reserved_barman_shots = int(user_inputs.get('reserved_barman_shots', 0))

            if number_of_bottles <= 0:
                raise ValueError("Number of bottles must be greater than 0")
            if shots_per_bottle <= 0:
                raise ValueError("Shots per bottle must be greater than 0 for spirits sold by shot")
            if cost_per_bottle <= 0:
                raise ValueError("Cost per bottle must be greater than 0")
            if price_per_shot < 0:
                raise ValueError("Selling price per shot cannot be negative")
            if reserved_barman_shots < 0:
                raise ValueError("Reserved shots cannot be negative")

            total_shots = number_of_bottles * shots_per_bottle
            if reserved_barman_shots >= total_shots and total_shots > 0:
                raise ValueError("Reserved shots cannot exceed total shots")

            cost_per_shot = quantize_2dp(cost_per_bottle / Decimal(shots_per_bottle))
            sellable_shots = total_shots - reserved_barman_shots
            total_cost = cost_per_bottle * Decimal(number_of_bottles)
            gross_profit_per_shot = quantize_2dp(price_per_shot - cost_per_shot)
            expected_revenue_per_bottle = quantize_2dp(Decimal(shots_per_bottle) * price_per_shot)

            return {
                'quantity_units_added': sellable_shots,
                'unit_cost': cost_per_shot,
                'total_cost': quantize_2dp(total_cost),
                'reserved_shots': reserved_barman_shots,
                'notes': user_inputs.get('notes', ''),
                'metadata': {
                    'category': 'spirits',
                    'mode': 'bottle_first',
                    'number_of_bottles': number_of_bottles,
                    'shots_per_bottle': shots_per_bottle,
                    'total_shots': total_shots,
                    'sellable_shots': sellable_shots,
                    'reserved_shots': reserved_barman_shots,
                    'cost_per_bottle': float(cost_per_bottle),
                    'cost_per_shot': float(cost_per_shot),
                    'price_per_shot': float(price_per_shot),
                    'gross_profit_per_shot': float(gross_profit_per_shot),
                    'expected_revenue_per_bottle': float(expected_revenue_per_bottle),
                    'equivalent_bottles': number_of_bottles,
                }
            }
        else:
            # Legacy shot mode (backwards-compatible)
            quantity_of_shots_added = int(user_inputs.get('quantity_of_shots_added', 0))
            cost_per_shot = Decimal(str(user_inputs.get('cost_per_shot', 0)))
            reserved_barman_shots = int(user_inputs.get('reserved_barman_shots', 0))

            if quantity_of_shots_added <= 0:
                raise ValueError("Quantity of shots must be greater than 0")
            if cost_per_shot <= 0:
                raise ValueError("Cost per shot must be greater than 0")
            if reserved_barman_shots < 0:
                raise ValueError("Reserved shots cannot be negative")
            if reserved_barman_shots >= quantity_of_shots_added:
                raise ValueError("Reserved shots cannot exceed or equal total quantity")

            sellable_shots = quantity_of_shots_added - reserved_barman_shots
            total_cost = cost_per_shot * Decimal(quantity_of_shots_added)
            equivalent_bottles = quantity_of_shots_added / SpiritsStockInAdapter.SHOTS_PER_BOTTLE

            return {
                'quantity_units_added': sellable_shots,
                'unit_cost': cost_per_shot,
                'total_cost': quantize_2dp(total_cost),
                'reserved_shots': reserved_barman_shots,
                'notes': user_inputs.get('notes', ''),
                'metadata': {
                    'category': 'spirits',
                    'mode': 'shot_first',
                    'total_shots_added': quantity_of_shots_added,
                    'reserved_shots': reserved_barman_shots,
                    'sellable_shots': sellable_shots,
                    'equivalent_bottles': float(equivalent_bottles),
                }
            }


class WhiskyStockInAdapter(SpiritsStockInAdapter):
    """
    Adapter for Whisky stock-in (same as Spirits - sold by shot).
    Inherits all logic from SpiritsStockInAdapter.
    """
    
    @staticmethod
    def adapt(user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        result = SpiritsStockInAdapter.adapt(user_inputs)
        result['metadata']['category'] = 'whisky'
        return result


def get_adapter_for_category(category: str) -> StockInAdapter:
    """
    Factory function to get the appropriate adapter for a category.
    
    Args:
        category: Product category (beer, cider, wine, spirits, whisky)
    
    Returns:
        Appropriate StockInAdapter subclass
    
    Raises:
        ValueError: If category is not supported
    """
    category_lower = category.lower().strip()
    
    adapters = {
        'beer': BeerStockInAdapter,
        'cider': CiderStockInAdapter,
        'wine': WineStockInAdapter,
        'spirits': SpiritsStockInAdapter,
        'whisky': WhiskyStockInAdapter,
    }
    
    adapter = adapters.get(category_lower)
    if not adapter:
        raise ValueError(f"Unsupported category: {category}")
    
    return adapter


def save_stock_in_transaction(product, adapted_data: Dict[str, Any], user, business=None, location=None, date_received=None) -> None:
    """
    Unified stock-in transaction save function.
    
    Args:
        product: MerchProduct instance
        adapted_data: Output from adapter.adapt() containing:
            - quantity_units_added
            - unit_cost
            - total_cost
            - notes
            - metadata
            - date_received (optional) - business date when stock was received
        user: User performing the transaction
        business: Business instance (optional, will use product.business)
        location: Location instance (optional)
        date_received: Date when stock was received (optional, defaults to today)
    """
    with transaction.atomic():
        # Lock the product row and read the current stock inside the
        # transaction, so two simultaneous stock-ins cannot overwrite each
        # other (previously a stale in-memory quantity was saved back).
        from inventory.models import MerchProduct

        locked = MerchProduct.objects.select_for_update().get(pk=product.pk)
        product.quantity_in_stock = (locked.quantity_in_stock or 0) + adapted_data['quantity_units_added']

        metadata = adapted_data.get('metadata', {})

        # Wine: unit_cost is cost_per_glass; save wine-specific fields
        if metadata.get('category') == 'wine' and 'cost_per_bottle' in metadata:
            product.cost_per_bottle = Decimal(str(metadata['cost_per_bottle']))
            product.cost_per_glass = adapted_data['unit_cost']
            product.has_glasses = True
            if metadata.get('glasses_per_bottle'):
                product.glasses_per_bottle = int(metadata['glasses_per_bottle'])
            if metadata.get('selling_price_per_glass'):
                product.price_per_glass = Decimal(str(metadata['selling_price_per_glass']))
            if metadata.get('selling_price_per_bottle'):
                product.price_per_bottle = Decimal(str(metadata['selling_price_per_bottle']))
            product.save(update_fields=[
                'quantity_in_stock', 'cost_per_bottle', 'cost_per_glass',
                'has_glasses', 'glasses_per_bottle', 'price_per_glass', 'price_per_bottle',
            ])
        elif metadata.get('category') in ('spirits', 'whisky'):
            # Spirits/whisky stock is held in SHOTS and unit_cost is the cost
            # per shot. Previously this per-shot cost was written into
            # cost_per_bottle and cost_per_shot was never set, so shot sales
            # recorded a stale/zero cost and bottle sales ~1/24 of the cost.
            cost_per_shot = adapted_data['unit_cost']
            product.cost_per_shot = cost_per_shot
            shots_per_bottle = metadata.get('shots_per_bottle') or product.shots_per_bottle
            if metadata.get('cost_per_bottle'):
                product.cost_per_bottle = Decimal(str(metadata['cost_per_bottle']))
            elif shots_per_bottle:
                product.cost_per_bottle = quantize_2dp(cost_per_shot * Decimal(int(shots_per_bottle)))
            fields = ['quantity_in_stock', 'cost_per_shot', 'cost_per_bottle']
            if metadata.get('shots_per_bottle'):
                product.shots_per_bottle = int(metadata['shots_per_bottle'])
                product.has_shots = True
                fields += ['shots_per_bottle', 'has_shots']
            if metadata.get('price_per_shot'):
                product.price_per_shot = Decimal(str(metadata['price_per_shot']))
                fields.append('price_per_shot')
            product.save(update_fields=fields)
        else:
            # Beer / cider / bottle-only wine: unit_cost is cost per bottle
            product.cost_per_bottle = adapted_data['unit_cost']
            product.save(update_fields=['quantity_in_stock', 'cost_per_bottle'])
        
        # Create stock-in transaction log for COGS tracking (Liquor COGS card is inventory purchases cost when sales COGS is unavailable)
        from inventory.models_verticals import LiquorStockInTransaction
        from inventory.business_kinds import BusinessKind
        
        if product.kind == BusinessKind.LIQUOR:
            txn_data = {
                'business': business or product.business,
                'location': location,
                'product': product,
                'quantity_added': adapted_data['quantity_units_added'],
                'unit_cost': adapted_data['unit_cost'],
                'total_cost': adapted_data['total_cost'],
                'notes': adapted_data.get('notes', ''),
                'created_by': user,
            }
            
            # Use date_received from adapted_data if present, then from parameter, otherwise default to today
            if 'date_received' in adapted_data and adapted_data['date_received']:
                txn_data['date_received'] = adapted_data['date_received']
            elif date_received:
                txn_data['date_received'] = date_received
            
            LiquorStockInTransaction.objects.create(**txn_data)

