from odoo import api, fields, models
from odoo.exceptions import ValidationError


class WcsRoute(models.Model):
    _name = 'wcs.route'
    _description = 'Approved WCS route'
    _check_company_auto = True

    name = fields.Char('Route name', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    picking_type_id = fields.Many2one('stock.picking.type', 'Operation type', required=True, check_company=True)
    source_id = fields.Many2one('stock.location', 'Stock source', required=True, check_company=True)
    destination_id = fields.Many2one('stock.location', 'Stock destination', required=True, check_company=True)
    equipment_id = fields.Many2one('wcs.equipment', 'First-leg device', required=True, check_company=True)
    second_equipment_id = fields.Many2one('wcs.equipment', 'Second-leg device', check_company=True)
    mode = fields.Selection([('single', 'Single-leg transport'), ('relay', 'Two-leg relay for the same goods'), ('double_in', 'Drop off and retrieve empty carrier'), ('double_out', 'Empty carrier supply and goods transport')], required=True, default='single')
    source_point = fields.Char('Source station code', required=True)
    destination_point = fields.Char('Destination station code', required=True)
    intermediate_point = fields.Char('Handoff / empty carrier station code')
    dependency_event = fields.Selection([('end', 'Previous leg completed'), ('take', 'Picked up'), ('point', 'Arrive at specified point')], required=True, default='end')
    dependency_point = fields.Char('Point code releasing the next leg')
    sequence = fields.Integer(default=10)

    @api.constrains('mode', 'second_equipment_id', 'intermediate_point', 'dependency_event', 'dependency_point', 'source_id', 'destination_id')
    def _check_route(self):
        for route in self:
            if route.source_id == route.destination_id:
                raise ValidationError(self.env._('Source and destination must differ.'))
            if route.mode != 'single' and (not route.second_equipment_id or not route.intermediate_point):
                raise ValidationError(self.env._('Two-task routes need a second device and intermediate point.'))
            if route.mode == 'relay' and route.dependency_event != 'end':
                raise ValidationError(self.env._('Same-goods relay requires the first leg to complete.'))
            if route.dependency_event != 'end' and not route.dependency_point:
                raise ValidationError(self.env._('Early release needs an explicitly approved event point.'))
            if route.mode == 'double_in' and route.picking_type_id.code == 'outgoing':
                raise ValidationError(self.env._('Inbound paired tasks cannot use an outbound operation type.'))
            if route.mode == 'double_out' and route.picking_type_id.code == 'incoming':
                raise ValidationError(self.env._('Outbound paired tasks cannot use an inbound operation type.'))
