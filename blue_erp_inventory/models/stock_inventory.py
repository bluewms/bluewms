from odoo import fields, models


class StockInventory(models.Model):
    _inherit = 'stock.inventory'

    erp_event_ids = fields.One2many('blue.erp.event', 'inventory_id', 'ERP difference synchronization records')
