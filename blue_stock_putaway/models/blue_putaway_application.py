from odoo import api, fields, models
from odoo.exceptions import AccessError

from .policy_guard import check_internal


class BluePutawayApplication(models.Model):
    _name = 'blue.putaway.application'
    _description = 'Immutable Blue putaway allocation audit'
    _order = 'id desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True)
    picking_id = fields.Many2one('stock.picking', required=True, check_company=True, ondelete='restrict', index=True)
    move_line_id = fields.Many2one('stock.move.line', check_company=True, ondelete='set null', index=True)
    release_id = fields.Many2one('blue.config.release', required=True, check_company=True, ondelete='restrict')
    location_id = fields.Many2one('stock.location', required=True, check_company=True, ondelete='restrict')
    quantity = fields.Float('Assigned quantity', required=True)
    unit = fields.Selection([('loose', 'Loose goods (product units)'), ('package', 'Full packages / pallets (units)')], default='loose', required=True)
    package_id = fields.Many2one('stock.package', 'Package / pallet', check_company=True, ondelete='restrict')
    binding_ids = fields.Many2many('blue.putaway.binding', 'blue_putaway_application_binding_rel', 'application_id', 'binding_id', string='Native rules and versions')
    reason = fields.Char('Selection reason')
    input_json = fields.Text('Input snapshot', required=True)
    output_json = fields.Text('Output snapshot', required=True)

    @api.model_create_multi
    def create(self, vals_list):
        check_internal(self)
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(self.env._('Allocation audit is immutable.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_audit(self):
        raise AccessError(self.env._('Allocation audit must be retained.'))
