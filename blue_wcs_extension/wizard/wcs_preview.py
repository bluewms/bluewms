import json

from odoo import fields, models
from odoo.exceptions import AccessError, ValidationError


class WcsPreview(models.TransientModel):
    _name = 'wcs.preview'
    _description = 'Read-only WCS operation trial'

    profile_id = fields.Many2one('blue.config.profile', 'AI creation configuration')
    picking_id = fields.Many2one('stock.picking', 'Inventory operations', required=True)
    result = fields.Text('Test result', readonly=True)
    technical_result = fields.Text('Technical data', readonly=True)

    def action_preview(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('stock.group_stock_manager'):
            raise AccessError(self.env._('Only managers can preview draft strategies.'))
        if self.profile_id:
            self.profile_id._check_manager()
        if self.profile_id and self.profile_id.company_id != self.picking_id.company_id:
            raise ValidationError(self.env._('Choose a picking in the strategy company.'))
        trials = self.picking_id._wcs_preview(self.profile_id)
        lines = []
        for trial in trials:
            for decision in trial.get('line_decisions', []):
                stock_line = self.env['stock.move.line'].browse(decision['line_id'])
                lines.append(self.env._('Line %s (%s): %s; Quantity: %s; Reason: %s') % (stock_line.id, stock_line.product_id.display_name,
                    {'create': self.env._('Create'), 'wait': self.env._('Wait'), 'exclude': self.env._('No WCS required')}[decision['action']], decision['quantity'], decision['reason']))
            if trial.get('waiting'):
                lines.append((self.env._('No WCS required: ') if trial.get('excluded') else self.env._('Waiting: ')) + trial['waiting'])
                continue
            lines.append(self.env._('%s WCS operations will be created') % len(trial['tasks']))
            for line in self.picking_id.move_line_ids:
                quantity = trial['quantities'].get(line.id, 0)
                if line.uom_id.compare(quantity, 0) > 0:
                    lines.append(self.env._('Goods: %s; Quantity: %s %s; Package: %s') % (
                        line.product_id.display_name, quantity, line.uom_id.name,
                        (line.result_package_id if self.picking_id.picking_type_id.code == 'incoming' else line.package_id).name))
            for index, task in enumerate(trial['tasks'], start=1):
                device = self.env['wcs.equipment'].browse(task['equipment_id'])
                source = self.env['stock.location'].browse(task['location_res_id'])
                destination = self.env['stock.location'].browse(task['location_dest_id'])
                event = dict(self.env['wcs.request']._fields['dependency_event']._description_selection(self.env))[task['dependency_event']]
                lines.append(self.env._('%s. %s: %s (%s) → %s (%s); Device: %s; Predecessor: %s; Condition: %s') % (
                    index, dict(self.env['wcs.request']._fields['role']._description_selection(self.env))[task['role']],
                    source.complete_name, task['source_point'], destination.complete_name, task['destination_point'],
                    device.name, task['dependency_step'] or self.env._('None'), event))
        self.result = '\n'.join(lines) or self.env._('There are no WCS lines to create.')
        self.technical_result = json.dumps(trials, ensure_ascii=False, indent=2)
        return {'type': 'ir.actions.act_window', 'name': self.env._('WCS live-operation test'), 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}
