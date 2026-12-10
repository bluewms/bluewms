from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .guard import trusted


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    to_do = fields.Boolean('Count tasks', default=False, copy=False)
    current_inventory_id = fields.Many2one('stock.inventory', 'Current inventory count', copy=False, check_company=True, ondelete='restrict')
    stock_inventory_ids = fields.Many2many('stock.inventory', 'blue_inventory_quant_rel', 'quant_id', 'inventory_id', string='Count history')

    @api.model_create_multi
    def create(self, vals_list):
        protected = {'to_do', 'current_inventory_id', 'stock_inventory_ids'}
        if not trusted(self) and (any(protected.intersection(v) for v in vals_list)
                or any(self.env.context.get('default_' + key) for key in protected)):
            raise AccessError(self.env._('Inventory count links can only be maintained by the count document.'))
        return super().create(vals_list)

    def write(self, vals):
        if not trusted(self):
            if {'to_do', 'current_inventory_id', 'stock_inventory_ids'}.intersection(vals):
                raise AccessError(self.env._('Inventory count links can only be maintained by the count document.'))
            if {'inventory_quantity', 'inventory_quantity_auto_apply', 'inventory_diff_quantity'}.intersection(vals) and self.filtered('current_inventory_id'):
                raise UserError(self.env._('This stock is being counted. Enter the count on the inventory count line.'))
        return super().write(vals)

    def _apply_inventory(self, date=None):
        inventory_id = self.env.context.get('blue_stock_inventory_id') if trusted(self) else False
        for quant in self:
            # Scope admission protects new/merged quants, not just existing UI markers.
            active = self.env['stock.inventory'].search([('state', '=', 'in_progress'), ('company_id', '=', quant.company_id.id)])
            blocking = active.filtered(lambda i: i.id != inventory_id and self.search_count(i._quant_domain() & fields.Domain('id', '=', quant.id)))
            if (quant.current_inventory_id and quant.current_inventory_id.id != inventory_id) or blocking:
                raise UserError(self.env._('This stock belongs to an active count. Apply it through the corresponding inventory count.'))
        return super()._apply_inventory(date=date)

    def _get_inventory_move_values(self, qty, location_id, location_dest_id, package_id=False, package_dest_id=False):
        values = super()._get_inventory_move_values(qty, location_id, location_dest_id, package_id, package_dest_id)
        if trusted(self) and self.env.context.get('blue_stock_inventory_id'):
            inventory_id = self.env.context['blue_stock_inventory_id']
            line_id = self.env.context.get('blue_stock_inventory_line_by_quant', {}).get(str(self.id))
            line = self.env['stock.inventory.line'].browse(line_id).exists() if line_id else self.env['stock.inventory.line']
            if not line or line.inventory_id.id != inventory_id or self not in line._quants():
                raise UserError(self.env._('Count transaction link validation failed.'))
            values['inventory_adjustment_id'] = inventory_id
            for command in values.get('move_line_ids', []):
                if command[0] == 0:
                    command[2]['inventory_adjustment_id'] = inventory_id
                    command[2]['inventory_line_id'] = line.id
        return values
