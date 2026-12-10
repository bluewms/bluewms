from odoo import models
from odoo.exceptions import UserError


class BlueBarcodeSession(models.Model):
    _inherit = 'blue.barcode.session'

    def _actions(self):
        actions = super()._actions()
        if self.kind in ('picking', 'batch') and all(p.picking_type_id.blue_wcs_enabled for p in self.picking_ids):
            actions.append('wcs')
        return actions

    def _operation_status(self, rows):
        status = super()._operation_status(rows)
        if 'wcs' in self._actions():
            completed = True
            started = {row['picking_id'] for row in rows if row['counted'] and row['quantity'] > 0}
            for picking in self.picking_ids:
                if self.kind == 'batch' and picking.id not in started:
                    continue
                live = picking.wcs_request_ids.filtered(lambda task: task.state != 'cancelled')
                completed = completed and bool(live) and all(task.state == 'completed' for task in live)
                if ((picking.picking_type_id.is_wcs_required_for_validate and not live)
                        or any(task.state != 'completed' for task in live)):
                    status.update(validate=False, validate_reason=self.env._('Create and complete WCS operations before validating stock.'))
            status['primary'] = 'validate' if started and completed else 'wcs'
        return status

    def action_execute(self, client_key, revision, action, group_key=''):
        if action != 'wcs':
            return super().action_execute(client_key, revision, action, group_key)
        self._lock()
        self._check_client(client_key)
        self._check_target()
        if (type(revision) is not int or revision != self.revision
                or self.fingerprint != self._fingerprint() or action not in self._actions()):
            raise UserError(self.env._('Review and save the current quantities, and confirm that WCS is enabled for the operation.'))
        self._check_operation('wcs', group_key)
        for picking in self.picking_ids.filtered(lambda p: any(
                line.picked and line.uom_id.compare(line.quantity, 0) > 0 for line in p.move_line_ids)):
            picking.action_create_wcs_request_from_button()
        self._internal().write({'revision': self.revision + 1, 'fingerprint': self._fingerprint()})
        return {'action': False, 'view': self._view(), 'message': self.env._('The request was processed through the WCS business entry point. Check the task status.')}
