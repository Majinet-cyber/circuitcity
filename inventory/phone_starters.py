"""Legacy phone seed lists. Only the phone management commands use the sample prices."""

# Default phone products to seed (brand, model, ram_gb, rom_gb, cost_price, sale_price)
# Format: (brand, model_name, ram_gb, rom_gb, default_cost_price, default_selling_price)
DEFAULT_PRODUCTS = [
    # Tecno
    ("TECNO", "Spark Go 1", 1, 16, 25000, 32000),
    ("TECNO", "Pop 10c", 2, 32, 30000, 38000),
    ("TECNO", "A80", 3, 64, 42000, 52000),
    ("TECNO", "Spark 40", 4, 128, 68000, 85000),
    ("TECNO", "Camon 20", 8, 128, 95000, 120000),
    ("TECNO", "Phantom X2", 12, 256, 280000, 350000),
    ("TECNO", "Pop 10", 2, 64, 32000, 40000),
    ("TECNO", "Pop 10", 3, 64, 35000, 44000),
    ("TECNO", "Camon 40", 8, 256, 120000, 155000),
    # Itel
    ("ITEL", "A18", 1, 16, 22000, 28000),
    ("ITEL", "P38", 2, 32, 28000, 35000),
    ("ITEL", "S18", 3, 64, 38000, 48000),
    ("ITEL", "P55", 6, 128, 55000, 70000),
    ("ITEL", "A50", 2, 64, 30000, 38000),
    ("ITEL", "A80", 3, 128, 45000, 58000),
    ("ITEL", "A90", 3, 128, 48000, 62000),
    ("ITEL", "S25", 4, 128, 52000, 68000),
    ("ITEL", "City 100", 4, 128, 58000, 75000),
    # Samsung
    ("SAMSUNG", "A03", 3, 32, 48000, 62000),
    ("SAMSUNG", "A13", 4, 64, 72000, 92000),
    ("SAMSUNG", "A14", 4, 128, 95000, 122000),
    ("SAMSUNG", "A54", 8, 256, 185000, 235000),
    ("SAMSUNG", "S23", 8, 256, 420000, 530000),
    ("SAMSUNG", "Galaxy A05s", 4, 64, 65000, 85000),
    ("SAMSUNG", "Galaxy A05s", 4, 128, 75000, 95000),
    ("SAMSUNG", "Galaxy A15", 4, 128, 85000, 110000),
    ("SAMSUNG", "Galaxy A15", 6, 128, 95000, 125000),
    ("SAMSUNG", "Galaxy A25", 6, 128, 125000, 160000),
    ("SAMSUNG", "Galaxy A25", 8, 256, 155000, 195000),
]


STARTER_MODELS = [
    # Tecno
    {"brand": "Tecno", "model": "Spark Go 1", "variant": "", "cost": 95000, "price": 115000},
    {"brand": "Tecno", "model": "Spark 40", "variant": "(4+128)", "cost": 120000, "price": 145000},
    {"brand": "Tecno", "model": "Pop 10c", "variant": "", "cost": 75000, "price": 95000},
    {"brand": "Tecno", "model": "Camon 20", "variant": "", "cost": 180000, "price": 220000},
    {"brand": "Tecno", "model": "Pova 5", "variant": "", "cost": 165000, "price": 200000},
    # Itel
    {"brand": "Itel", "model": "A80", "variant": "", "cost": 65000, "price": 85000},
    {"brand": "Itel", "model": "P40", "variant": "", "cost": 78000, "price": 98000},
    {"brand": "Itel", "model": "S23", "variant": "", "cost": 110000, "price": 135000},
    {"brand": "Itel", "model": "P55", "variant": "", "cost": 88000, "price": 108000},
    # Infinix
    {"brand": "Infinix", "model": "Hot 40", "variant": "", "cost": 125000, "price": 155000},
    {"brand": "Infinix", "model": "Smart 8", "variant": "", "cost": 85000, "price": 105000},
    {"brand": "Infinix", "model": "Note 30", "variant": "", "cost": 170000, "price": 210000},
    # Samsung
    {"brand": "Samsung", "model": "Galaxy A15", "variant": "", "cost": 150000, "price": 185000},
    {"brand": "Samsung", "model": "Galaxy A25", "variant": "", "cost": 220000, "price": 270000},
    {"brand": "Samsung", "model": "Galaxy M14", "variant": "", "cost": 140000, "price": 175000},
    {"brand": "Samsung", "model": "Galaxy A05", "variant": "", "cost": 110000, "price": 140000},
    # Oppo
    {"brand": "Oppo", "model": "A18", "variant": "", "cost": 135000, "price": 165000},
    {"brand": "Oppo", "model": "A78", "variant": "", "cost": 195000, "price": 240000},
    # Vivo
    {"brand": "Vivo", "model": "Y16", "variant": "", "cost": 115000, "price": 145000},
    {"brand": "Vivo", "model": "Y36", "variant": "", "cost": 185000, "price": 230000},
    # Huawei
    {"brand": "Huawei", "model": "Y6", "variant": "", "cost": 105000, "price": 130000},
    {"brand": "Huawei", "model": "Nova Y61", "variant": "", "cost": 145000, "price": 180000},
    # Xiaomi (Mi/Redmi)
    {"brand": "Xiaomi", "model": "Redmi 13C", "variant": "", "cost": 130000, "price": 160000},
    {"brand": "Xiaomi", "model": "Redmi Note 13", "variant": "", "cost": 200000, "price": 250000},
    # iPhone (Apple)
    {"brand": "Apple", "model": "iPhone 11", "variant": "(64GB)", "cost": 450000, "price": 550000},
    {"brand": "Apple", "model": "iPhone 12", "variant": "(128GB)", "cost": 600000, "price": 750000},
    {"brand": "Apple", "model": "iPhone SE 2022", "variant": "", "cost": 380000, "price": 480000},
]
