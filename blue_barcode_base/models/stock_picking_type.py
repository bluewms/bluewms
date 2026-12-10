from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    blue_barcode_grouping = fields.Selection([
        ('location', 'Source and destination locations'), ('source_package', 'Source package'),
        ('destination_package', 'Destination package')], string='Barcode page grouping', default='location', required=True)
    blue_barcode_allow_overquantity = fields.Boolean('Allow barcode overprocessing', default=False)
    blue_barcode_allow_new_lot = fields.Boolean('Allow lot / serial creation by scanning', default=False)
    blue_barcode_allow_pack = fields.Boolean('Allow barcode packing', default=False)
