{
    'name': 'BlueWMS 条码作业',
    'version': '20.0.1.3.3',
    'author': '宁波宝蓝物流科技有限公司',
    'license': 'AGPL-3',
    'depends': ['stock', 'web', 'barcodes', 'barcodes_gs1_nomenclature', 'blue_stock_rules'],
    'data': ['security/ir.access.csv', 'views/barcode_views.xml', 'views/stock_location_views.xml'],
    'icon': '/blue_barcode_base/static/description/barcode-app-icon.png',
    'assets': {
        'web.assets_backend': ['blue_barcode_base/static/src/**/*'],
        'web.assets_unit_tests': ['blue_barcode_base/static/tests/**/*'],
    },
    'application': True,
    'installable': True,
}
