from odoo import api, fields, models
from odoo.exceptions import ValidationError


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    blue_wcs_enabled = fields.Boolean('Enable WCS', default=False)
    wcs_type = fields.Selection([('in', 'Inbound'), ('out', 'Outbound')], string='WCS inbound type')
    wcs_generate_condition = fields.Selection([('partial_picked', 'Partially picked'), ('all_picked', 'Fully picked')],
                                             default='partial_picked', string='WCS creation conditions')
    equipment_category_id = fields.Many2one('wcs.equipment.category', 'Device categories', check_company=True)
    equipment_id = fields.Many2one('wcs.equipment', 'Devices', check_company=True, domain="[('category_id','=',equipment_category_id)]")
    task_type = fields.Char('Task type')
    auto_create_wcs_request_execute = fields.Boolean('Automatically create and execute WCS operations')
    is_auto_validate = fields.Boolean('Validate automatically after WCS completion')
    is_wcs_required_for_validate = fields.Boolean('WCS operations required before validation', default=False)
    wcs_request_mode = fields.Selection([('single', 'Single operation'), ('double_in', 'Dual inbound operations'),
                                        ('double_out', 'Dual outbound operations'), ('relay', 'Two-leg relay for the same goods')], default='single', string='WCS operation mode')
    is_create_wcs_by_container = fields.Boolean('Create WCS tasks by container')
    wcs_secondary_equipment_id = fields.Many2one('wcs.equipment', 'Relay device', check_company=True)
    wcs_secondary_task_type = fields.Char('Additional device task type', help='A manually authorized task type for the additional device. AI cannot replace it.')
    wcs_intermediate_location_id = fields.Many2one('stock.location', 'Relay handoff location', check_company=True)
    blue_wcs_auto_create = fields.Boolean(related='auto_create_wcs_request_execute', readonly=False)
    blue_wcs_auto_validate = fields.Boolean(related='is_auto_validate', readonly=False)
    blue_wcs_profile_id = fields.Many2one('blue.config.profile', 'AI creation configuration', check_company=True, domain="[('hook_code','=','wcs_creation'),('company_id','=',company_id)]")
    blue_wcs_ready_mode = fields.Selection([('confirmed', 'Actual confirmed quantity'), ('reserved', 'Valid reserved quantity before completion')], default='confirmed', string='Creation quantity basis')

    @api.onchange('equipment_category_id')
    def _onchange_equipment_category_id(self):
        if self.equipment_id and self.equipment_id.category_id != self.equipment_category_id:
            self.equipment_id = False

    @api.constrains('blue_wcs_profile_id', 'equipment_id', 'equipment_category_id')
    def _check_wcs_policy(self):
        for operation in self:
            if operation.blue_wcs_profile_id and operation.blue_wcs_profile_id.hook_code != 'wcs_creation':
                raise ValidationError(self.env._('Select a WCS AI creation configuration.'))
            if operation.equipment_category_id and operation.equipment_id.category_id != operation.equipment_category_id and operation.equipment_id:
                raise ValidationError(self.env._('The device must belong to the selected device category.'))
