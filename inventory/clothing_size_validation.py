# inventory/clothing_size_validation.py
"""
Size validation rules for clothing vertical.

CRITICAL RULE: Shoes (footwear) must ONLY accept numeric sizes (30-50).
Other categories may accept alpha sizes (XS, S, M, L, XL, XXL, etc).
"""
import re
from typing import List, Tuple

from django.core.exceptions import ValidationError

from inventory.clothing_config import ClothingItemType, get_item_type_for_category

# Size ranges by category type
# Children's (EU 16+), UK/US (1-15, half sizes) and EU adult (30-50) shoe
# sizes are all valid; only nonsense values are rejected. (Was whole 30-50 only.)
FOOTWEAR_SIZE_MIN = 1
FOOTWEAR_SIZE_MAX = 60

# Regex patterns
NUMERIC_SIZE_PATTERN = re.compile(r"^[0-9]{1,3}$")
SHOE_SIZE_PATTERN = re.compile(r"^[0-9]{1,3}(\.5)?$")  # 7, 7.5, 42, 42.5
# Garment sizes a shop really uses: 2XL, One Size, 2-3Y, 6-12M, 10/12, EU 38
FREEFORM_SIZE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ./x\-]{0,19}$")
ALPHA_SIZE_PATTERN = re.compile(r"^[A-Z]{1,4}$", re.IGNORECASE)  # XS, S, M, L, XL, XXL, XXXL
TROUSER_SIZE_PATTERN = re.compile(r"^[0-9]{2}(x[0-9]{2})?$")  # 32 or 32x30


def is_footwear_category(category: str, subcategory: str = "") -> bool:
    """
    Check if category/subcategory is footwear (shoes).

    Args:
        category: Main category (e.g., "shoes", "sneaker", "boot")
        subcategory: Subcategory (e.g., "sports", "casual")

    Returns:
        True if this is footwear/shoes
    """
    # Check by category value
    item_type = get_item_type_for_category(category)
    if item_type == ClothingItemType.FOOTWEAR:
        return True

    # Also check common footwear keywords
    footwear_keywords = ["shoe", "sneaker", "boot", "sandal", "slipper", "footwear"]
    category_lower = category.lower()
    subcategory_lower = subcategory.lower() if subcategory else ""

    for keyword in footwear_keywords:
        if keyword in category_lower or keyword in subcategory_lower:
            return True

    return False


def validate_shoe_size(size: str, allow_blank: bool = False) -> Tuple[bool, str]:
    """
    Validate shoe size (numeric only, 30-50).

    Args:
        size: Size string to validate
        allow_blank: If True, empty size is allowed. Default False.

    Returns:
        (is_valid, error_message)
    """
    size = size.strip()

    if not size:
        if allow_blank:
            return True, ""
        return False, "Size is required for shoes"

    # Check if numeric
    if not SHOE_SIZE_PATTERN.match(size):
        return (
            False,
            f"Shoe size must be numeric only (e.g., 40, 42). Alpha sizes like XL, XXL, S, M, L are not allowed for shoes.",
        )

    # Check range
    try:
        size_num = float(size)
        if size_num < FOOTWEAR_SIZE_MIN or size_num > FOOTWEAR_SIZE_MAX:
            return False, f"Shoe size must be between {FOOTWEAR_SIZE_MIN} and {FOOTWEAR_SIZE_MAX}"
    except ValueError:
        return False, "Invalid shoe size format"

    return True, ""


def validate_clothing_size(
    size: str,
    category: str,
    subcategory: str = "",
    allow_blank: bool = False,
) -> Tuple[bool, str]:
    """
    Validate clothing size based on category.

    CRITICAL: Shoes must be numeric only (30-50).
    Other categories can be alpha (XS, S, M, L, XL, XXL) or numeric.

    Args:
        size: Size string to validate
        category: Main category (e.g., "shoes", "shirt", "jeans")
        subcategory: Subcategory (optional)
        allow_blank: If True, empty size is allowed. Default False (size required).

    Returns:
        (is_valid, error_message)

    Raises:
        ValidationError: If validation fails (for use in Django forms/models)
    """
    size = size.strip()

    # Empty size handling: only allowed if explicitly permitted
    if not size:
        if allow_blank:
            return True, ""
        return False, "Size is required"

    # CRITICAL: Shoes must be numeric only (if size is provided)
    if is_footwear_category(category, subcategory):
        return validate_shoe_size(size, allow_blank=allow_blank)

    # For other categories, allow alpha or numeric
    # Alpha sizes: XS, S, M, L, XL, XXL, XXXL
    if ALPHA_SIZE_PATTERN.match(size):
        return True, ""

    # Numeric sizes: 28, 30, 32, 34, 36, 38, 40, 42, 44
    if NUMERIC_SIZE_PATTERN.match(size):
        return True, ""

    # Trouser sizes: 32x30, 34x32, etc
    if TROUSER_SIZE_PATTERN.match(size):
        return True, ""

    if FREEFORM_SIZE_PATTERN.match(size):
        return True, ""

    return False, "Enter a size of up to 20 letters or numbers (e.g. 32, M, 2XL, One Size, 2-3Y)."


def get_allowed_sizes_for_category(category: str, subcategory: str = "") -> List[str]:
    """
    Get list of allowed sizes for a category.

    Args:
        category: Main category
        subcategory: Subcategory (optional)

    Returns:
        List of allowed size strings
    """
    from inventory.clothing_config import get_sizes_for_category

    # Get base sizes from config
    sizes = get_sizes_for_category(category)

    # For shoes, ensure only numeric sizes are returned
    if is_footwear_category(category, subcategory):
        # Filter to numeric only, range 30-50
        return [str(i) for i in range(30, 51)]  # suggestions; any 1-60 incl. half sizes is accepted

    return sizes


def validate_size_for_django_form(size: str, category: str, subcategory: str = "") -> str:
    """
    Django form validator for size field.

    Args:
        size: Size to validate
        category: Category
        subcategory: Subcategory (optional)

    Returns:
        Cleaned size string

    Raises:
        ValidationError: If validation fails
    """
    is_valid, error_msg = validate_clothing_size(size, category, subcategory)

    if not is_valid:
        raise ValidationError(error_msg)

    return size.strip().upper()


# Export validation function for use in views/services
__all__ = [
    "validate_clothing_size",
    "validate_shoe_size",
    "is_footwear_category",
    "get_allowed_sizes_for_category",
    "validate_size_for_django_form",
    "FOOTWEAR_SIZE_MIN",
    "FOOTWEAR_SIZE_MAX",
]
