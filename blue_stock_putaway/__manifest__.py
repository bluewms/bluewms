{
    'name': 'BlueWMS Editable Putaway Policies',
    'summary': 'Preserves native rules, full-pallet capacity, cross-product lot restrictions and version rollback',
    'version': '20.0.1.4.1',
    'author': '宁波宝蓝物流科技有限公司',
    'website': 'https://www.bluewms.com',
    'license': 'AGPL-3',
    'depends': ['blue_config_asset', 'blue_stock_rules'],
    'data': ['security/ir.access.csv',
             'data/blue_scene_template_data.xml', 'data/blue_scene_template_capability_data.xml', 'views/blue_config_profile_views.xml',
             'views/stock_putaway_rule_views.xml', 'views/stock_picking_views.xml', 'wizard/blue_putaway_preview_views.xml'],
    'installable': True,
}
