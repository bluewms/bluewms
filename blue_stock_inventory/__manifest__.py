{
    'name': 'BlueWMS Inventory Counts',
    'summary': 'Standalone inventory counts, count lines, differences and native inventory adjustment traceability',
    'version': '20.0.1.0.1',
    'author': '宁波宝蓝物流科技有限公司, ForgeFlow',
    'license': 'LGPL-3',
    'depends': ['stock', 'mail'],
    'data': ['security/ir.access.csv', 'data/stock_inventory_data.xml', 'views/stock_inventory_views.xml', 'views/res_config_settings_views.xml'],
    'installable': True,
    'application': False,
}
