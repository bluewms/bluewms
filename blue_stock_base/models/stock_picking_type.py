from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    default_package_type = fields.Many2one('stock.package.type', string='Default package type')
    not_all_package = fields.Boolean('Warn when a move is not a full package (API)')
    is_auto_lot = fields.Boolean('Generate lot numbers automatically (API)')
